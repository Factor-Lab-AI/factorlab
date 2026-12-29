"""Persistent, app-agnostic FL Studio job engine backed by a local SQLite file.

Single-writer state store: runs, trials, command receipts and structured handoffs.
``Jobs.command`` handles ``start``/``pause``/``resume``/``stop``/``reply`` with
idempotent receipts; ``Jobs.step`` is driven by an external background thread and
runs at most one candidate per call without holding the database lock while the
evaluator executes.
"""

from __future__ import annotations

import contextlib
import copy
import fcntl
import hashlib
import json
import math
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from factorlab.jobs.stage_roles import (
    merge_stage_proposal,
    reviewer_rejected,
    stage_roles,
)
from factorlab.jobs.studio_rules import (
    DuplicateCandidate,
    StudioRuleError,
    validate_config,
)

_ACTIONS = frozenset({"start", "pause", "resume", "stop", "reply"})
_ACTIVE_STATES = frozenset({"queued", "running", "waiting"})
_TERMINAL_STATES = frozenset({"stopped", "completed", "failed"})
_PAUSEABLE_STATES = frozenset({"queued", "running", "waiting"})

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS runs (
        run_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        layer TEXT NOT NULL,
        dataset TEXT NOT NULL,
        state TEXT NOT NULL,
        revision INTEGER NOT NULL,
        config_json TEXT NOT NULL,
        next_generation INTEGER NOT NULL,
        next_iteration INTEGER NOT NULL,
        next_candidate INTEGER NOT NULL,
        completed INTEGER NOT NULL,
        best_score REAL,
        reason TEXT NOT NULL,
        gen_best REAL,
        gen_stalled INTEGER NOT NULL,
        iter_best REAL,
        early_stops INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS trials (
        run_id TEXT NOT NULL,
        idx INTEGER NOT NULL,
        generation INTEGER NOT NULL,
        iteration INTEGER NOT NULL,
        candidate INTEGER NOT NULL,
        score REAL,
        label TEXT NOT NULL,
        metrics_json TEXT NOT NULL,
        artifact TEXT NOT NULL,
        error TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (run_id, idx)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS receipts (
        command_id TEXT PRIMARY KEY,
        action TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        response_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS handoffs (
        handoff_id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        idx INTEGER NOT NULL,
        generation INTEGER NOT NULL,
        iteration INTEGER NOT NULL,
        candidate INTEGER NOT NULL,
        context_json TEXT NOT NULL,
        status TEXT NOT NULL,
        proposal_json TEXT,
        created_at TEXT NOT NULL,
        replied_at TEXT
    )
    """,
)

_REGISTRY_LOCK = threading.Lock()
_MUTEXES: dict[str, threading.RLock] = {}
_INFLIGHT: dict[str, str] = {}


def _mutex_for(key: str) -> threading.RLock:
    with _REGISTRY_LOCK:
        lock = _MUTEXES.get(key)
        if lock is None:
            lock = threading.RLock()
            _MUTEXES[key] = lock
        return lock


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _canonical(value: object) -> str | None:
    try:
        return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, OverflowError, RecursionError):
        return None


def _error(code: str) -> dict:
    return {"ok": False, "error": code}


def _ok(run_id: str, state: str, revision: int) -> dict:
    return {"ok": True, "run_id": run_id, "state": state, "revision": revision}


def _valid_artifact(value: object) -> bool:
    if not isinstance(value, str):
        return False
    if value == "":
        return True
    if "\x00" in value or "\\" in value or value.startswith("/"):
        return False
    if len(value) >= 2 and value[1] == ":":
        return False
    return ".." not in value.split("/")


def _valid_score(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        score = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(score):
        return None
    return score


def _is_v2(config: dict) -> bool:
    return isinstance(config.get("design"), dict)


def _params_digest(params: dict) -> str:
    raw = json.dumps(
        params, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _v2_metrics(config: dict, params: dict) -> dict:
    design = config.get("design")
    if not isinstance(design, dict):
        design = {}
    stored = json.loads(json.dumps(params, sort_keys=True, allow_nan=False))
    parent = design.get("parent")
    return {
        "params": stored,
        "hypothesis": design.get("hypothesis", ""),
        "parent": copy.deepcopy(parent),
        "digest": _params_digest(params),
    }


def _valid_plan(value: object) -> dict | None:
    if not isinstance(value, dict):
        return None
    try:
        encoded = json.dumps(value, sort_keys=True, allow_nan=False)
        decoded = json.loads(encoded)
    except (TypeError, ValueError, OverflowError, RecursionError):
        return None
    return decoded if isinstance(decoded, dict) else None


def _with_v2_metrics(outcome: dict, config: dict, params: dict) -> dict:
    metrics = _v2_metrics(config, params)
    if outcome.get("kind") == "success":
        existing = json.loads(outcome["metrics_json"])
        existing.update(metrics)
        encoded = _canonical(existing)
        if encoded is None:
            return {"kind": "fatal", "error": "INVALID_RESULT"}
        return {**outcome, "metrics_json": encoded}
    return {**outcome, "metrics_json": _canonical(metrics)}


def _trial_dict(trial: sqlite3.Row) -> dict:
    return {
        "generation": trial["generation"],
        "iteration": trial["iteration"],
        "candidate": trial["candidate"],
        "score": trial["score"],
        "label": trial["label"],
        "metrics": json.loads(trial["metrics_json"]),
        "artifact": trial["artifact"],
        "error": trial["error"],
    }


def _stage_entry(handoff: sqlite3.Row) -> dict:
    frozen = json.loads(handoff["context_json"])
    raw_reply = (
        json.loads(handoff["proposal_json"]) if handoff["proposal_json"] else {}
    )
    return {
        "index": handoff["idx"],
        "role": frozen.get("role", ""),
        "profile_id": frozen.get("profile_id", ""),
        "proposal": raw_reply,
    }


def _binding_planned(handoff: sqlite3.Row) -> dict | None:
    frozen = json.loads(handoff["context_json"])
    binding = frozen.get("binding")
    if not isinstance(binding, dict):
        return None
    planned = binding.get("planned")
    if isinstance(planned, dict) and planned:
        return planned
    return None


class Jobs:
    """Single-writer persistent job engine for FL Studio experiments."""

    def __init__(self, state: Path, evaluator: Callable[[dict, dict], dict]):
        original = Path(state)
        if original.exists() and original.is_dir():
            db_path = original / "studio_jobs.sqlite"
        else:
            db_path = original
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db_path = db_path
        self._lock_path = db_path.with_name(db_path.name + ".lock")
        self._state_key = str(db_path.resolve())
        self._mutex = _mutex_for(self._state_key)
        self._evaluator = evaluator
        self.handoff_binding: Callable | None = None
        self.plan_candidate: Callable | None = None
        self.before_claim: Callable[[], None] | None = None
        self._init_db()

    # --- storage plumbing -------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextlib.contextmanager
    def _flock(self) -> Iterator[None]:
        with open(self._lock_path, "a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _init_db(self) -> None:
        with self._mutex, self._flock():
            conn = self._connect()
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
            finally:
                conn.close()

        def create(conn: sqlite3.Connection) -> None:
            for statement in _SCHEMA:
                conn.execute(statement)

        self._write(create)

    def _write(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        with self._mutex, self._flock():
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    result = fn(conn)
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
                conn.execute("COMMIT")
                return result
            finally:
                conn.close()

    def _read(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        conn = self._connect()
        try:
            return fn(conn)
        finally:
            conn.close()

    # --- commands ---------------------------------------------------------

    def receipt(self, command_id: str) -> dict | None:
        """Look up a committed command for journal reconciliation."""
        row = self._read(
            lambda conn: conn.execute(
                "SELECT response_json FROM receipts WHERE command_id=?", (command_id,)
            ).fetchone()
        )
        return json.loads(row[0]) if row else None

    def command(self, action: str, payload: dict, command_id: str) -> dict:
        """Apply one idempotent control command and return its receipt."""
        if (
            not isinstance(command_id, str)
            or not command_id.strip()
            or len(command_id) > 200
        ):
            return _error("INVALID_COMMAND_ID")
        if not isinstance(action, str) or action not in _ACTIONS:
            return _error("UNKNOWN_ACTION")
        if not isinstance(payload, dict):
            return _error("INVALID_PAYLOAD")
        payload_json = _canonical(payload)
        if payload_json is None:
            return _error("INVALID_PAYLOAD")
        return self._write(
            lambda conn: self._command_tx(
                conn, action, payload, payload_json, command_id
            )
        )

    def _command_tx(
        self,
        conn: sqlite3.Connection,
        action: str,
        payload: dict,
        payload_json: str,
        command_id: str,
    ) -> dict:
        existing = conn.execute(
            "SELECT action, payload_json, response_json FROM receipts WHERE command_id = ?",
            (command_id,),
        ).fetchone()
        if existing is not None:
            if (
                existing["action"] == action
                and existing["payload_json"] == payload_json
            ):
                return json.loads(existing["response_json"])
            return _error("COMMAND_ID_CONFLICT")

        handler = {
            "start": self._cmd_start,
            "pause": self._cmd_pause,
            "resume": self._cmd_resume,
            "stop": self._cmd_stop,
            "reply": self._cmd_reply,
        }[action]
        response = handler(conn, payload)
        now = _now()
        conn.execute(
            "INSERT INTO receipts (command_id, action, payload_json, response_json, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                command_id,
                action,
                payload_json,
                json.dumps(response, sort_keys=True),
                now,
            ),
        )
        return response

    def _cmd_start(self, conn: sqlite3.Connection, payload: dict) -> dict:
        try:
            config = validate_config(payload)
        except StudioRuleError:
            return _error("INVALID_CONFIG")
        run_id = uuid.uuid4().hex
        now = _now()
        config_json = json.dumps(config, sort_keys=True, allow_nan=False)
        conn.execute(
            "INSERT INTO runs (run_id, name, layer, dataset, state, revision, config_json,"
            " next_generation, next_iteration, next_candidate, completed, best_score, reason,"
            " gen_best, gen_stalled, iter_best, early_stops, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'queued', 1, ?, 1, 1, 1, 0, NULL, '', NULL, 0, NULL, 0, ?, ?)",
            (
                run_id,
                config["name"],
                config["layer"],
                config["dataset"],
                config_json,
                now,
                now,
            ),
        )
        return _ok(run_id, "queued", 1)

    @staticmethod
    def _run_control(payload: dict) -> tuple[str, int] | None:
        if set(payload) != {"run_id", "expected_revision"}:
            return None
        run_id = payload["run_id"]
        expected = payload["expected_revision"]
        if not isinstance(run_id, str) or not run_id:
            return None
        if isinstance(expected, bool) or not isinstance(expected, int):
            return None
        return run_id, expected

    @staticmethod
    def _get_run(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()

    def _cmd_pause(self, conn: sqlite3.Connection, payload: dict) -> dict:
        control = self._run_control(payload)
        if control is None:
            return _error("INVALID_PAYLOAD")
        run_id, expected = control
        row = self._get_run(conn, run_id)
        if row is None:
            return _error("NOT_FOUND")
        if row["revision"] != expected:
            return _error("STALE_REVISION")
        if row["state"] not in _PAUSEABLE_STATES:
            return _error("INVALID_STATE")
        revision = row["revision"] + 1
        conn.execute(
            "UPDATE runs SET state = 'paused', revision = ?, updated_at = ? WHERE run_id = ?",
            (revision, _now(), run_id),
        )
        return _ok(run_id, "paused", revision)

    def _cmd_resume(self, conn: sqlite3.Connection, payload: dict) -> dict:
        control = self._run_control(payload)
        if control is None:
            return _error("INVALID_PAYLOAD")
        run_id, expected = control
        row = self._get_run(conn, run_id)
        if row is None:
            return _error("NOT_FOUND")
        if row["revision"] != expected:
            return _error("STALE_REVISION")
        if row["state"] != "paused":
            return _error("INVALID_STATE")
        pending = conn.execute(
            "SELECT 1 FROM handoffs WHERE run_id = ? AND idx = ? AND status = 'pending' LIMIT 1",
            (run_id, row["completed"]),
        ).fetchone()
        next_state = "waiting" if pending is not None else "queued"
        revision = row["revision"] + 1
        conn.execute(
            "UPDATE runs SET state = ?, revision = ?, updated_at = ? WHERE run_id = ?",
            (next_state, revision, _now(), run_id),
        )
        return _ok(run_id, next_state, revision)

    def _cmd_stop(self, conn: sqlite3.Connection, payload: dict) -> dict:
        control = self._run_control(payload)
        if control is None:
            return _error("INVALID_PAYLOAD")
        run_id, expected = control
        row = self._get_run(conn, run_id)
        if row is None:
            return _error("NOT_FOUND")
        if row["revision"] != expected:
            return _error("STALE_REVISION")
        if row["state"] not in _PAUSEABLE_STATES and row["state"] != "paused":
            return _error("INVALID_STATE")
        revision = row["revision"] + 1
        now = _now()
        conn.execute(
            "UPDATE runs SET state = 'stopped', reason = 'STOPPED', revision = ?, updated_at = ?"
            " WHERE run_id = ?",
            (revision, now, run_id),
        )
        conn.execute(
            "UPDATE handoffs SET status = 'cancelled' WHERE run_id = ? AND status = 'pending'",
            (run_id,),
        )
        return _ok(run_id, "stopped", revision)

    def _cmd_reply(self, conn: sqlite3.Connection, payload: dict) -> dict:
        if set(payload) != {"run_id", "handoff_id", "proposal"}:
            return _error("INVALID_PAYLOAD")
        run_id = payload["run_id"]
        handoff_id = payload["handoff_id"]
        proposal = payload["proposal"]
        if not isinstance(run_id, str) or not run_id:
            return _error("INVALID_PAYLOAD")
        if not isinstance(handoff_id, str) or not handoff_id:
            return _error("INVALID_PAYLOAD")
        if not isinstance(proposal, dict):
            return _error("INVALID_PAYLOAD")
        proposal_json = _canonical(proposal)
        if proposal_json is None:
            return _error("INVALID_PAYLOAD")

        row = self._get_run(conn, run_id)
        if row is None:
            return _error("NOT_FOUND")
        handoff = conn.execute(
            "SELECT * FROM handoffs WHERE handoff_id = ? AND run_id = ?",
            (handoff_id, run_id),
        ).fetchone()
        if handoff is None:
            return _error("HANDOFF_NOT_FOUND")
        if handoff["status"] == "cancelled":
            return _error("HANDOFF_CLOSED")
        if handoff["status"] != "pending":
            return _error("HANDOFF_ALREADY_REPLIED")
        if row["state"] not in ("waiting", "paused"):
            return _error("INVALID_STATE")
        now = _now()
        conn.execute(
            "UPDATE handoffs SET status = 'replied', proposal_json = ?, replied_at = ?"
            " WHERE handoff_id = ?",
            (proposal_json, now, handoff_id),
        )
        next_state = "queued" if row["state"] == "waiting" else "paused"
        revision = row["revision"] + 1
        conn.execute(
            "UPDATE runs SET state = ?, revision = ?, updated_at = ? WHERE run_id = ?",
            (next_state, revision, now, run_id),
        )
        return _ok(run_id, next_state, revision)

    # --- background stepping ---------------------------------------------

    @contextlib.contextmanager
    def admission(self) -> Iterator[None]:
        """Gate new claims until the dependency of an enqueued job is durable."""
        with self._mutex:
            yield

    def step(self) -> dict:
        """Execute one candidate or enter a handoff wait; never holds the DB lock.

        One candidate is claimed at a time per state file (in-process guard for
        all Jobs instances sharing the path). A candidate is committed only when
        its trial row is written together with the progress pointer; if the
        process dies mid-evaluation that candidate is replayed on the next step.
        """
        with self._mutex:
            if self.before_claim:
                self.before_claim()
            inflight = _INFLIGHT.get(self._state_key)
            if inflight is not None:
                row = self._read(
                    lambda conn: conn.execute(
                        "SELECT run_id, state, revision FROM runs WHERE run_id = ?",
                        (inflight,),
                    ).fetchone()
                )
                if row is None:
                    return {
                        "ok": True,
                        "action": "busy",
                        "run_id": inflight,
                        "state": None,
                        "revision": None,
                    }
                return {
                    "ok": True,
                    "action": "busy",
                    "run_id": row["run_id"],
                    "state": row["state"],
                    "revision": row["revision"],
                }
            prepared = self._write(self._prepare_tx)
            if prepared["kind"] != "candidate":
                return prepared["result"]
            _INFLIGHT[self._state_key] = prepared["run_id"]
        try:
            config = prepared["config"]
            if _is_v2(config):
                return self._step_v2_candidate(prepared)
            outcome = self._run_evaluator(config, prepared["context"])
            return self._write(lambda conn: self._finish_tx(conn, prepared, outcome))
        finally:
            with self._mutex:
                _INFLIGHT.pop(self._state_key, None)

    def _trials_for(self, run_id: str) -> list[dict]:
        return self._read(
            lambda conn: [
                _trial_dict(trial)
                for trial in conn.execute(
                    "SELECT * FROM trials WHERE run_id = ? ORDER BY idx ASC",
                    (run_id,),
                ).fetchall()
            ]
        )

    def _step_v2_candidate(self, prepared: dict) -> dict:
        config = prepared["config"]
        context = prepared["context"]
        planned = copy.deepcopy(context["proposal"])
        planner = self.plan_candidate
        if planner is not None:
            prior_trials = self._trials_for(prepared["run_id"])
            try:
                raw = planner(config, copy.deepcopy(context), prior_trials)
            except ValueError as exc:
                message = str(exc).strip()
                if message == "SPACE_EXHAUSTED":
                    return self._write(
                        lambda conn: self._finish_space(conn, prepared)
                    )
                outcome = {
                    "kind": "candidate_error",
                    "error": message[:200] or "PLAN_FAILED",
                }
                params = exc.params if isinstance(exc, DuplicateCandidate) else context["proposal"]
                outcome = _with_v2_metrics(outcome, config, params)
                return self._write(
                    lambda conn: self._finish_tx(conn, prepared, outcome)
                )
            except Exception:
                outcome = {"kind": "fatal", "error": "PLANNER_ERROR"}
                outcome = _with_v2_metrics(outcome, config, context["proposal"])
                return self._write(
                    lambda conn: self._finish_tx(conn, prepared, outcome)
                )
            validated = _valid_plan(raw)
            if validated is None:
                outcome = {"kind": "fatal", "error": "INVALID_PLAN"}
                outcome = _with_v2_metrics(outcome, config, context["proposal"])
                return self._write(
                    lambda conn: self._finish_tx(conn, prepared, outcome)
                )
            planned = validated
        eval_context = {**context, "proposal": copy.deepcopy(planned)}
        outcome = self._run_evaluator(config, eval_context)
        outcome = _with_v2_metrics(outcome, config, planned)
        return self._write(lambda conn: self._finish_tx(conn, prepared, outcome))

    def _finish_space(self, conn: sqlite3.Connection, prepared: dict) -> dict:
        row = self._get_run(conn, prepared["run_id"])
        if row is None:
            return _error("NOT_FOUND")
        if row["state"] in ("paused", "stopped"):
            state, reason = row["state"], row["reason"]
        else:
            state, reason = "completed", "SPACE_EXHAUSTED"
        revision = row["revision"] + 1
        conn.execute(
            "UPDATE runs SET state = ?, reason = ?, revision = ?, updated_at = ?"
            " WHERE run_id = ?",
            (state, reason, revision, _now(), prepared["run_id"]),
        )
        return {
            "ok": True,
            "action": "completed" if state == "completed" else "candidate",
            "run_id": prepared["run_id"],
            "state": state,
            "revision": revision,
        }

    def _prepare_tx(self, conn: sqlite3.Connection) -> dict:
        rows = conn.execute(
            "SELECT * FROM runs WHERE state IN ('queued', 'running', 'waiting')"
            " ORDER BY created_at ASC, rowid ASC"
        ).fetchall()
        blocked: list[tuple[sqlite3.Row, sqlite3.Row]] = []
        for row in rows:
            pending = conn.execute(
                "SELECT * FROM handoffs WHERE run_id = ? AND idx = ? AND status = 'pending'"
                " ORDER BY rowid DESC LIMIT 1",
                (row["run_id"], row["completed"]),
            ).fetchone()
            if pending is not None:
                if row["state"] == "waiting":
                    blocked.append((row, pending))
                    continue
                revision = row["revision"] + 1
                conn.execute(
                    "UPDATE runs SET state = 'waiting', revision = ?, updated_at = ? WHERE run_id = ?",
                    (revision, _now(), row["run_id"]),
                )
                context = json.loads(pending["context_json"])
                return self._result(
                    {
                        "ok": True,
                        "action": "waiting",
                        "run_id": row["run_id"],
                        "state": "waiting",
                        "revision": revision,
                        "handoff": {
                            "handoff_id": pending["handoff_id"],
                            "context": context,
                        },
                    }
                )
            config = json.loads(row["config_json"])
            return self._prepare_run(conn, row, config)
        if blocked:
            row, pending = blocked[0]
            return self._result(
                {
                    "ok": True,
                    "action": "waiting",
                    "run_id": row["run_id"],
                    "state": row["state"],
                    "revision": row["revision"],
                    "handoff": {
                        "handoff_id": pending["handoff_id"],
                        "context": json.loads(pending["context_json"]),
                    },
                }
            )
        return self._result(
            {
                "ok": True,
                "action": "idle",
                "run_id": None,
                "state": None,
                "revision": None,
            }
        )

    @staticmethod
    def _result(value: dict) -> dict:
        return {"kind": "result", "result": value}

    def _finalize(
        self, conn: sqlite3.Connection, row: sqlite3.Row, state: str, reason: str
    ) -> dict:
        revision = row["revision"] + 1
        conn.execute(
            "UPDATE runs SET state = ?, reason = ?, revision = ?, updated_at = ? WHERE run_id = ?",
            (state, reason, revision, _now(), row["run_id"]),
        )
        return self._result(
            {
                "ok": True,
                "action": "completed" if state == "completed" else "failed",
                "run_id": row["run_id"],
                "state": state,
                "revision": revision,
            }
        )

    def _prepare_run(
        self, conn: sqlite3.Connection, row: sqlite3.Row, config: dict
    ) -> dict:
        run_id = row["run_id"]
        idx = row["completed"]
        if row["next_generation"] > config["generations"]:
            reason = "EARLY_STOP" if row["early_stops"] > 0 else "COMPLETED"
            return self._finalize(conn, row, "completed", reason)
        if row["completed"] >= config["budget"]:
            return self._finalize(conn, row, "completed", "BUDGET_EXHAUSTED")
        if _is_v2(config):
            return self._prepare_v2_run(conn, row, config)

        proposal: dict = {}
        if config["profile_id"]:
            handoff = conn.execute(
                "SELECT * FROM handoffs WHERE run_id = ? AND idx = ? ORDER BY rowid DESC LIMIT 1",
                (run_id, idx),
            ).fetchone()
            if handoff is not None and handoff["status"] == "replied":
                if self.handoff_binding:
                    frozen = json.loads(handoff["context_json"])
                    try:
                        expected = self.handoff_binding(
                            config, frozen, handoff["handoff_id"]
                        )
                    except ValueError:
                        return self._finalize(
                            conn, row, "failed", "HANDOFF_UNAVAILABLE"
                        )
                    if frozen.get("binding") != expected:
                        return self._finalize(conn, row, "failed", "HANDOFF_MISMATCH")
                proposal = json.loads(handoff["proposal_json"])
            else:
                context = {
                    "run_id": run_id,
                    "generation": row["next_generation"],
                    "iteration": row["next_iteration"],
                    "candidate": row["next_candidate"],
                    "index": idx,
                    "proposal": {},
                }
                handoff_id = uuid.uuid4().hex
                if self.handoff_binding:
                    try:
                        context["binding"] = self.handoff_binding(
                            config, context, handoff_id
                        )
                    except ValueError:
                        return self._finalize(
                            conn, row, "failed", "HANDOFF_UNAVAILABLE"
                        )
                now = _now()
                conn.execute(
                    "INSERT INTO handoffs (handoff_id, run_id, idx, generation, iteration, candidate,"
                    " context_json, status, proposal_json, created_at, replied_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, NULL)",
                    (
                        handoff_id,
                        run_id,
                        idx,
                        row["next_generation"],
                        row["next_iteration"],
                        row["next_candidate"],
                        json.dumps(context, sort_keys=True, allow_nan=False),
                        now,
                    ),
                )
                revision = row["revision"] + 1
                conn.execute(
                    "UPDATE runs SET state = 'waiting', revision = ?, updated_at = ? WHERE run_id = ?",
                    (revision, now, run_id),
                )
                return self._result(
                    {
                        "ok": True,
                        "action": "handoff",
                        "run_id": run_id,
                        "state": "waiting",
                        "revision": revision,
                        "handoff": {"handoff_id": handoff_id, "context": context},
                    }
                )

        context = {
            "run_id": run_id,
            "generation": row["next_generation"],
            "iteration": row["next_iteration"],
            "candidate": row["next_candidate"],
            "index": idx,
            "proposal": proposal,
        }
        if row["state"] != "running":
            revision = row["revision"] + 1
            conn.execute(
                "UPDATE runs SET state = 'running', revision = ?, updated_at = ? WHERE run_id = ?",
                (revision, _now(), run_id),
            )
        return {
            "kind": "candidate",
            "run_id": run_id,
            "config": config,
            "context": context,
            "index": idx,
            "generation": row["next_generation"],
            "iteration": row["next_iteration"],
            "candidate": row["next_candidate"],
        }

    def _prepare_v2_run(
        self, conn: sqlite3.Connection, row: sqlite3.Row, config: dict
    ) -> dict:
        run_id = row["run_id"]
        idx = row["completed"]
        roles = stage_roles(config, idx)
        replied = conn.execute(
            "SELECT * FROM handoffs WHERE run_id = ? AND idx = ? AND status = 'replied'"
            " ORDER BY rowid ASC",
            (run_id, idx),
        ).fetchall()
        stages: list[dict] = []
        proposal: dict = {}

        def stage_context(position: int) -> dict:
            return {
                "run_id": run_id,
                "generation": row["next_generation"],
                "iteration": row["next_iteration"],
                "candidate": row["next_candidate"],
                "index": idx,
                "proposal": proposal,
                **roles[position],
                "stages": stages,
            }

        # Never pass an unverified prior stage to a subsequent model. Derive
        # the expected role, position and accumulated proposal from the run.
        for position, handoff in enumerate(replied):
            if self.handoff_binding:
                if position >= len(roles):
                    return self._finalize(conn, row, "failed", "HANDOFF_MISMATCH")
                frozen = json.loads(handoff["context_json"])
                expected = {**stage_context(position), "binding": frozen.get("binding")}
                if frozen != expected:
                    return self._finalize(conn, row, "failed", "HANDOFF_MISMATCH")
                try:
                    binding = self.handoff_binding(config, frozen, handoff["handoff_id"])
                except ValueError:
                    return self._finalize(conn, row, "failed", "HANDOFF_UNAVAILABLE")
                if frozen["binding"] != binding:
                    return self._finalize(conn, row, "failed", "HANDOFF_MISMATCH")
            entry = _stage_entry(handoff)
            stages.append(entry)
            proposal = merge_stage_proposal(
                proposal, entry["role"], entry["proposal"], project=config.get("dataset") == "project"
            )

        if len(stages) < len(roles):
            handoff_id = uuid.uuid4().hex
            context = stage_context(len(stages))
            if self.handoff_binding:
                try:
                    context["binding"] = self.handoff_binding(
                        config, context, handoff_id
                    )
                except ValueError:
                    return self._finalize(
                        conn, row, "failed", "HANDOFF_UNAVAILABLE"
                    )
            now = _now()
            conn.execute(
                "INSERT INTO handoffs (handoff_id, run_id, idx, generation, iteration, candidate,"
                " context_json, status, proposal_json, created_at, replied_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, NULL)",
                (
                    handoff_id,
                    run_id,
                    idx,
                    row["next_generation"],
                    row["next_iteration"],
                    row["next_candidate"],
                    json.dumps(context, sort_keys=True, allow_nan=False),
                    now,
                ),
            )
            revision = row["revision"] + 1
            conn.execute(
                "UPDATE runs SET state = 'waiting', revision = ?, updated_at = ? WHERE run_id = ?",
                (revision, now, run_id),
            )
            return self._result(
                {
                    "ok": True,
                    "action": "handoff",
                    "run_id": run_id,
                    "state": "waiting",
                    "revision": revision,
                    "handoff": {"handoff_id": handoff_id, "context": context},
                }
            )

        for position, entry in enumerate(stages):
            if reviewer_rejected(entry["role"], entry["proposal"]):
                planned = (
                    _binding_planned(replied[position])
                    if position < len(replied)
                    else None
                )
                params = planned if planned is not None else proposal
                prepared = {
                    "run_id": run_id,
                    "config": config,
                    "index": idx,
                    "generation": row["next_generation"],
                    "iteration": row["next_iteration"],
                    "candidate": row["next_candidate"],
                }
                outcome = {"kind": "candidate_error", "error": "REVIEW_REJECTED"}
                outcome = _with_v2_metrics(outcome, config, params)
                return self._result(
                    self._finish_tx(conn, prepared, outcome)
                )

        context = {
            "run_id": run_id,
            "generation": row["next_generation"],
            "iteration": row["next_iteration"],
            "candidate": row["next_candidate"],
            "index": idx,
            "proposal": proposal,
            "stages": stages,
        }
        if row["state"] != "running":
            revision = row["revision"] + 1
            conn.execute(
                "UPDATE runs SET state = 'running', revision = ?, updated_at = ? WHERE run_id = ?",
                (revision, _now(), run_id),
            )
        return {
            "kind": "candidate",
            "run_id": run_id,
            "config": config,
            "context": context,
            "index": idx,
            "generation": row["next_generation"],
            "iteration": row["next_iteration"],
            "candidate": row["next_candidate"],
        }

    def _run_evaluator(self, config: dict, context: dict) -> dict:
        try:
            raw = self._evaluator(config, context)
        except ValueError as exc:
            code = str(exc).strip()[:200] or "EVALUATOR_FAILED"
            return {"kind": "candidate_error", "error": code}
        except Exception:
            return {"kind": "fatal", "error": "EVALUATOR_ERROR"}
        if not isinstance(raw, dict):
            return {"kind": "fatal", "error": "INVALID_RESULT"}
        if not {"score", "metrics", "label", "artifact"} <= set(raw):
            return {"kind": "fatal", "error": "INVALID_RESULT"}
        score = _valid_score(raw["score"])
        if score is None:
            return {"kind": "fatal", "error": "INVALID_RESULT"}
        metrics = raw["metrics"]
        label = raw["label"]
        artifact = raw["artifact"]
        if (
            not isinstance(metrics, dict)
            or not isinstance(label, str)
            or not _valid_artifact(artifact)
        ):
            return {"kind": "fatal", "error": "INVALID_RESULT"}
        metrics_json = _canonical(metrics)
        if metrics_json is None:
            return {"kind": "fatal", "error": "INVALID_RESULT"}
        return {
            "kind": "success",
            "score": score,
            "label": label,
            "metrics_json": metrics_json,
            "artifact": artifact,
        }

    def _finish_tx(
        self, conn: sqlite3.Connection, prepared: dict, outcome: dict
    ) -> dict:
        row = self._get_run(conn, prepared["run_id"])
        if row is None:
            return _error("NOT_FOUND")
        config = prepared["config"]
        now = _now()
        success = outcome["kind"] == "success"
        if success:
            score: float | None = outcome["score"]
            label = outcome["label"]
            metrics_json = outcome["metrics_json"]
            artifact = outcome["artifact"]
            error: str | None = None
        else:
            score = None
            label = ""
            metrics_json = outcome.get("metrics_json", "{}")
            artifact = ""
            error = outcome["error"]
        conn.execute(
            "INSERT INTO trials (run_id, idx, generation, iteration, candidate, score, label,"
            " metrics_json, artifact, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                prepared["run_id"],
                prepared["index"],
                prepared["generation"],
                prepared["iteration"],
                prepared["candidate"],
                score,
                label,
                metrics_json,
                artifact,
                error,
                now,
            ),
        )
        completed = prepared["index"] + 1
        best_score = row["best_score"]
        if success and (best_score is None or score > best_score):
            best_score = score

        gen_best = row["gen_best"]
        stalled = row["gen_stalled"]
        iter_best = row["iter_best"]
        early_stops = row["early_stops"]
        if success:
            iter_best = score if iter_best is None else max(iter_best, score)
        next_gen = prepared["generation"]
        next_it = prepared["iteration"]
        next_cand = prepared["candidate"]
        if next_cand < config["candidates"]:
            next_cand += 1
        else:
            if iter_best is not None:
                if gen_best is None or iter_best - gen_best > config["min_delta"]:
                    gen_best = (
                        iter_best if gen_best is None else max(gen_best, iter_best)
                    )
                    stalled = 0
                else:
                    stalled += 1
            else:
                stalled += 1
            early_here = (
                config["patience"] > 0
                and stalled >= config["patience"]
                and next_it < config["iterations"]
            )
            if early_here:
                early_stops += 1
                next_gen += 1
                next_it = 1
                next_cand = 1
                gen_best = None
                stalled = 0
                iter_best = None
            elif next_it < config["iterations"]:
                next_it += 1
                next_cand = 1
                iter_best = None
            else:
                next_gen += 1
                next_it = 1
                next_cand = 1
                gen_best = None
                stalled = 0
                iter_best = None

        state = row["state"]
        reason = row["reason"]
        if outcome["kind"] == "fatal":
            if state != "stopped":
                state = "failed"
                reason = outcome["error"]
        elif state in ("paused", "stopped"):
            pass
        elif next_gen > config["generations"]:
            state = "completed"
            reason = "EARLY_STOP" if early_stops > 0 else "COMPLETED"
        elif completed >= config["budget"]:
            state = "completed"
            reason = "BUDGET_EXHAUSTED"
        else:
            state = "running"
            reason = ""
        revision = row["revision"] + 1
        conn.execute(
            "UPDATE runs SET state = ?, revision = ?, next_generation = ?, next_iteration = ?,"
            " next_candidate = ?, completed = ?, best_score = ?, reason = ?, gen_best = ?,"
            " gen_stalled = ?, iter_best = ?, early_stops = ?, updated_at = ? WHERE run_id = ?",
            (
                state,
                revision,
                next_gen,
                next_it,
                next_cand,
                completed,
                best_score,
                reason,
                gen_best,
                stalled,
                iter_best,
                early_stops,
                now,
                prepared["run_id"],
            ),
        )
        return {
            "ok": True,
            "action": "candidate",
            "run_id": prepared["run_id"],
            "state": state,
            "revision": revision,
        }

    # --- read API ---------------------------------------------------------

    @staticmethod
    def _summary(row: sqlite3.Row) -> dict:
        return {
            "run_id": row["run_id"],
            "name": row["name"],
            "layer": row["layer"],
            "state": row["state"],
            "revision": row["revision"],
            "config": json.loads(row["config_json"]),
            "completed": row["completed"],
            "best_score": row["best_score"],
            "reason": row["reason"],
            "created_at": row["created_at"],
        }

    def configuration(self, run_id: str) -> dict:
        """Read only the original settings, independent of trials and pending work."""
        row = self._read(lambda conn: self._get_run(conn, run_id))
        if row is None:
            raise KeyError(run_id)
        return json.loads(row["config_json"])

    def list(self) -> list[dict]:
        """Return run summaries, newest first."""
        return self._read(
            lambda conn: [
                self._summary(row)
                for row in conn.execute(
                    "SELECT * FROM runs ORDER BY rowid DESC"
                ).fetchall()
            ]
        )

    def detail(self, run_id: str) -> dict:
        """Return one run summary plus its trials and current pending handoff."""

        def build(conn: sqlite3.Connection) -> dict:
            row = self._get_run(conn, run_id)
            if row is None:
                raise KeyError(run_id)
            data = self._summary(row)
            data["trials"] = [
                _trial_dict(trial)
                for trial in conn.execute(
                    "SELECT * FROM trials WHERE run_id = ? ORDER BY idx ASC", (run_id,)
                ).fetchall()
            ]
            handoff = conn.execute(
                "SELECT * FROM handoffs WHERE run_id = ? AND status = 'pending'"
                " ORDER BY rowid DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            data["handoff"] = (
                None
                if handoff is None
                else {
                    "handoff_id": handoff["handoff_id"],
                    "context": json.loads(handoff["context_json"]),
                }
            )
            if _is_v2(data["config"]):
                data["stages"] = self._stage_history(
                    conn, run_id, include_handoff=data["config"]["dataset"] == "project"
                )
            return data

        return self._read(build)

    @staticmethod
    def _stage_history(
        conn: sqlite3.Connection, run_id: str, *, include_handoff: bool
    ) -> list[dict]:
        rows = conn.execute(
            "SELECT * FROM handoffs WHERE run_id = ? AND status = 'replied'"
            " ORDER BY idx ASC, rowid ASC",
            (run_id,),
        ).fetchall()
        # Only the history view needs a join key. Do not change the immutable
        # stage entries used to bind the next handoff or evaluate the candidate.
        if include_handoff:
            return [dict(_stage_entry(h), handoff_id=h["handoff_id"]) for h in rows]
        return [_stage_entry(handoff) for handoff in rows]
