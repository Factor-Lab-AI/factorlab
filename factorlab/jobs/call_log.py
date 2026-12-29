"""SQLite-backed model call ledger for FL Studio 2.1.

Each row records one model attempt. ``run`` carries the job detail (``config``,
``handoff`` and an integer ``revision``). The revision passed by the caller is
an independent per-run call sequence number: ``0`` for the first call in the
run, increasing by one for every later call in that run (it is not the job
revision). For a single handoff every new attempt, including an explicit
retry, must use a strictly larger ``revision`` than the latest attempt of that
handoff, so the same revision can never be retried twice. An explicit retry
must present the latest attempt's ``id`` as ``previous_id``; it is accepted only
when that latest attempt is ``failed`` or ``interrupted`` and no call for the
handoff is running. ``list_calls`` returns rows in creation order with their
``id``.

All attempts, including failed and interrupted ones, count against the shared
``design.max_calls`` and optional per-role ``design.role_limits``; legacy
configs without ``design`` are unlimited. Errors are stored as safe codes only
(other text degrades to ``MODEL_ERROR``). ``recover`` settles calls left
running at service start, marking rows whose ``committed(call_id)`` returns
``True`` as ``success`` and all others as ``interrupted``.
"""

from __future__ import annotations

import contextlib
import fcntl
import re
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from factorlab.jobs import call_log_rules as rules

_DB_NAME = "studio_call_log.sqlite"

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS calls (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        call_id TEXT NOT NULL UNIQUE,
        run_id TEXT NOT NULL,
        handoff_id TEXT NOT NULL,
        role TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        effort TEXT NOT NULL,
        mode TEXT NOT NULL,
        state TEXT NOT NULL,
        error TEXT NOT NULL DEFAULT '',
        started_at TEXT NOT NULL,
        elapsed_ms INTEGER,
        cost_usd REAL,
        revision INTEGER NOT NULL,
        previous_id TEXT NOT NULL DEFAULT '',
        command_id TEXT NOT NULL DEFAULT '',
        actor TEXT NOT NULL,
        service_pin TEXT NOT NULL DEFAULT ''
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS calls_claim_once
    ON calls(run_id, handoff_id) WHERE command_id = ''
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS calls_revision_unique
    ON calls(run_id, handoff_id, revision)
    """,
    """
    CREATE INDEX IF NOT EXISTS calls_run
    ON calls(run_id, seq)
    """,
)

_REGISTRY_LOCK = threading.Lock()
_MUTEXES: dict[str, threading.RLock] = {}


def _mutex_for(key: str) -> threading.RLock:
    with _REGISTRY_LOCK:
        lock = _MUTEXES.get(key)
        if lock is None:
            lock = threading.RLock()
            _MUTEXES[key] = lock
        return lock


def _state_path(state: object) -> Path:
    try:
        root = Path(state)  # type: ignore[arg-type]
    except TypeError:
        raise ValueError("INVALID_STATE") from None
    if root.exists() and not root.is_dir():
        raise ValueError("INVALID_STATE")
    parent = root.parent
    while parent != parent.parent:
        if parent.exists() and not parent.is_dir():
            raise ValueError("INVALID_STATE")
        parent = parent.parent
    return root


def _db_path(root: Path) -> Path:
    return root / _DB_NAME


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _connect(db: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db, timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextlib.contextmanager
def _flock(db: Path) -> Iterator[None]:
    lock_path = db.with_name(db.name + ".lock")
    with open(lock_path, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _init_db(db: Path) -> None:
    key = str(db.resolve())
    try:
        with _mutex_for(key), _flock(db):
            conn = _connect(db)
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute("BEGIN IMMEDIATE")
                for statement in _SCHEMA:
                    conn.execute(statement)
                conn.execute("COMMIT")
            finally:
                conn.close()
    except sqlite3.Error:
        raise ValueError("CALL_LOG_INVALID") from None
    except OSError:
        raise ValueError("INVALID_STATE") from None


def _read(db: Path, fn: Callable[[sqlite3.Connection], Any]) -> Any:
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect(db)
        conn.execute("PRAGMA query_only=ON")
        return fn(conn)
    except sqlite3.Error:
        raise ValueError("CALL_LOG_INVALID") from None
    finally:
        if conn is not None:
            conn.close()


def _write(db: Path, fn: Callable[[sqlite3.Connection], Any]) -> Any:
    key = str(db.resolve())
    try:
        with _mutex_for(key), _flock(db):
            conn = _connect(db)
            try:
                conn.execute("BEGIN IMMEDIATE")
                result = fn(conn)
                conn.execute("COMMIT")
                return result
            finally:
                conn.close()
    except sqlite3.Error:
        raise ValueError("CALL_LOG_INVALID") from None
    except OSError:
        raise ValueError("INVALID_STATE") from None


def _public(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["call_id"],
        "run_id": row["run_id"],
        "handoff_id": row["handoff_id"],
        "role": row["role"],
        "profile_id": row["profile_id"],
        "provider": row["provider"],
        "model": row["model"],
        "effort": row["effort"],
        "mode": row["mode"],
        "state": row["state"],
        "error": row["error"],
        "started_at": row["started_at"],
        "elapsed_ms": row["elapsed_ms"],
        "cost_usd": row["cost_usd"],
    }


def _check_budget(
    conn: sqlite3.Connection, parsed_run: dict[str, Any], run_id: str
) -> None:
    shared_limit = parsed_run["shared_limit"]
    role_limits = parsed_run["role_limits"]
    role = parsed_run["role"]
    if shared_limit is None and role not in role_limits:
        return
    total = conn.execute(
        "SELECT COUNT(*) FROM calls WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    if shared_limit is not None and total >= shared_limit:
        raise ValueError("CALL_LIMIT")
    if role in role_limits:
        role_total = conn.execute(
            "SELECT COUNT(*) FROM calls WHERE run_id = ? AND role = ?",
            (run_id, role),
        ).fetchone()[0]
        if role_total >= role_limits[role]:
            raise ValueError("CALL_LIMIT")


def list_calls(state: Path, run_id: str) -> list[dict[str, Any]]:
    """Return the recorded calls for one run in creation order."""
    root = _state_path(state)
    run_value = rules.parse_run_id(run_id)
    db = _db_path(root)
    if not db.is_file():
        return []

    def query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM calls WHERE run_id = ? ORDER BY seq ASC", (run_value,)
        ).fetchall()
        return [_public(row) for row in rows]

    return _read(db, query)


def begin(
    state: Path,
    run: dict[str, Any],
    profile: dict[str, Any],
    *,
    command_id: str = "",
    actor: str = "system",
    previous_id: str = "",
    service_pin: str = "",
) -> dict[str, Any] | None:
    """Record the first automatic claim or an explicit retry for a handoff."""
    if not isinstance(service_pin, str) or (service_pin and not re.fullmatch("[a-f0-9]{64}", service_pin)):
        raise ValueError("CALL_LOG_INVALID")
    root = _state_path(state)
    parsed_run = rules.parse_run(run)
    parsed_profile = rules.parse_profile(profile)
    command = rules.parse_command_id(command_id)
    actor_value = rules.parse_actor(actor)
    run_id = parsed_run["run_id"]
    handoff_id = parsed_run["handoff_id"]
    previous = rules.parse_previous_id(previous_id) if command != "" else ""
    db = _db_path(root)
    if command != "" and not db.is_file():
        raise ValueError("PREVIOUS_NOT_FOUND")

    if command == "" and db.is_file():

        def claimed(conn: sqlite3.Connection) -> bool:
            return (
                conn.execute(
                    "SELECT 1 FROM calls WHERE run_id = ? AND handoff_id = ? LIMIT 1",
                    (run_id, handoff_id),
                ).fetchone()
                is not None
            )

        try:
            with _mutex_for(str(db.resolve())), _flock(db):
                already_claimed = _read(db, claimed)
        except OSError:
            raise ValueError("INVALID_STATE") from None
        if already_claimed:
            return None

    if command == "" and not db.is_file():
        if (
            parsed_run["shared_limit"] == 0
            or parsed_run["role_limits"].get(parsed_run["role"]) == 0
        ):
            raise ValueError("CALL_LIMIT")

    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise ValueError("INVALID_STATE") from None
    if not db.is_file():
        _init_db(db)

    def tx(conn: sqlite3.Connection) -> dict[str, Any] | None:
        if command == "":
            existing = conn.execute(
                "SELECT 1 FROM calls WHERE run_id = ? AND handoff_id = ? LIMIT 1",
                (run_id, handoff_id),
            ).fetchone()
            if existing is not None:
                return None
        else:
            latest = conn.execute(
                "SELECT * FROM calls WHERE run_id = ? AND handoff_id = ?"
                " ORDER BY seq DESC LIMIT 1",
                (run_id, handoff_id),
            ).fetchone()
            if latest is None:
                raise ValueError("PREVIOUS_NOT_FOUND")
            if latest["call_id"] != previous:
                raise ValueError("PREVIOUS_MISMATCH")
            if latest["state"] not in ("failed", "interrupted"):
                raise ValueError("RETRY_NOT_ALLOWED")
            running = conn.execute(
                "SELECT 1 FROM calls WHERE run_id = ? AND handoff_id = ?"
                " AND state = 'running' LIMIT 1",
                (run_id, handoff_id),
            ).fetchone()
            if running is not None:
                raise ValueError("RETRY_NOT_ALLOWED")
            if parsed_run["revision"] <= latest["revision"]:
                raise ValueError("REVISION_CONFLICT")
            duplicate = conn.execute(
                "SELECT 1 FROM calls WHERE run_id = ? AND handoff_id = ?"
                " AND revision = ? LIMIT 1",
                (run_id, handoff_id, parsed_run["revision"]),
            ).fetchone()
            if duplicate is not None:
                raise ValueError("REVISION_CONFLICT")
        _check_budget(conn, parsed_run, run_id)
        # Upgrade a pre-pin ledger only on a new, valid reservation. An old
        # attempt has no evidence of its target beyond the job snapshot.
        if "service_pin" not in {r["name"] for r in conn.execute("PRAGMA table_info(calls)")}:
            conn.execute("ALTER TABLE calls ADD COLUMN service_pin TEXT NOT NULL DEFAULT ''")
        call_id = uuid.uuid4().hex
        started_at = _utcnow().isoformat(timespec="milliseconds")
        conn.execute(
            """
            INSERT INTO calls (
                call_id, run_id, handoff_id, role, profile_id, provider,
                model, effort, mode, state, error, started_at, elapsed_ms,
                cost_usd, revision, previous_id, command_id, actor, service_pin
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', '', ?, NULL, NULL,
                      ?, ?, ?, ?, ?)
            """,
            (
                call_id,
                run_id,
                handoff_id,
                parsed_run["role"],
                parsed_profile["profile_id"],
                parsed_profile["provider"],
                parsed_profile["model"],
                parsed_profile["effort"],
                parsed_profile["mode"],
                started_at,
                parsed_run["revision"],
                previous,
                command,
                actor_value,
                service_pin,
            ),
        )
        row = conn.execute(
            "SELECT * FROM calls WHERE call_id = ?", (call_id,)
        ).fetchone()
        return _public(row)

    return _write(db, tx)


def _lookup_row(db: Path, call_id: str) -> sqlite3.Row:
    def query(conn: sqlite3.Connection) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM calls WHERE call_id = ?", (call_id,)
        ).fetchone()
        if row is None:
            raise ValueError("CALL_NOT_FOUND")
        return row

    return _read(db, query)


def service_pin(state: Path, call_id: str) -> str:
    """Read a previous attempt's private version without exposing it in list_calls."""
    row = _lookup_row(_db_path(_state_path(state)), rules.parse_call_id(call_id))
    return row["service_pin"] if "service_pin" in row.keys() else ""


def record_cost(state: Path, call_id: str, cost_usd: float) -> None:
    """Keep a reported charge even if the proposal is rejected or interrupted."""
    db = _db_path(_state_path(state))
    key = rules.parse_call_id(call_id)
    cost = rules.valid_cost(cost_usd)

    def tx(conn: sqlite3.Connection) -> None:
        conn.execute(
            "UPDATE calls SET cost_usd=? WHERE call_id=? AND state='running' AND cost_usd IS NULL",
            (cost, key),
        )

    _write(db, tx)


def finish(
    state: Path,
    call_id: str,
    *,
    error: str = "",
    cost_usd: float | None = None,
) -> None:
    """Record the terminal outcome of one running call."""
    root = _state_path(state)
    call_value = rules.parse_call_id(call_id)
    cost = rules.valid_cost(cost_usd)
    stored_error = rules.sanitize_error(error)
    new_state = "success" if stored_error == "" else "failed"
    db = _db_path(root)
    if not db.is_file():
        raise ValueError("CALL_NOT_FOUND")
    current = _lookup_row(db, call_value)
    if current["state"] != "running":
        return None
    completed_at = _utcnow()
    elapsed = rules.elapsed_ms(current["started_at"], completed_at)

    def tx(conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT * FROM calls WHERE call_id = ?", (call_value,)
        ).fetchone()
        if row is None:
            raise ValueError("CALL_NOT_FOUND")
        if row["state"] != "running":
            return None
        conn.execute(
            """
            UPDATE calls
            SET state = ?, error = ?, elapsed_ms = ?, cost_usd = COALESCE(cost_usd, ?)
            WHERE call_id = ? AND state = 'running'
            """,
            (new_state, stored_error, elapsed, cost, call_value),
        )
        return None

    _write(db, tx)
    return None


def recover(
    state: Path,
    *,
    committed: Callable[[str], bool] | None = None,
) -> None:
    """Settle calls left running by a previous service instance."""
    root = _state_path(state)
    if committed is not None and not callable(committed):
        raise ValueError("INVALID_COMMITTED")
    db = _db_path(root)
    if not db.is_file():
        return None

    def running_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
        return conn.execute(
            "SELECT call_id, started_at FROM calls"
            " WHERE state = 'running' ORDER BY seq ASC"
        ).fetchall()

    pending = _read(db, running_rows)
    if not pending:
        return None
    now = _utcnow()

    def resolved(row: sqlite3.Row) -> tuple[str, str, str, int]:
        elapsed = rules.elapsed_ms(row["started_at"], now)
        success = False
        if committed is not None:
            try:
                success = committed(row["call_id"]) is True
            except Exception:
                success = False
        if success:
            return (row["call_id"], "success", "", elapsed)
        return (row["call_id"], "interrupted", "INTERRUPTED", elapsed)

    updates = [resolved(row) for row in pending]

    def tx(conn: sqlite3.Connection) -> None:
        for call_id, new_state, stored_error, elapsed in updates:
            conn.execute(
                """
                UPDATE calls
                SET state = ?, error = ?, elapsed_ms = ?
                WHERE call_id = ? AND state = 'running'
                """,
                (new_state, stored_error, elapsed, call_id),
            )
        remaining = conn.execute(
            "SELECT call_id, started_at FROM calls WHERE state = 'running'"
        ).fetchall()
        for row in remaining:
            call_id, new_state, stored_error, elapsed = resolved(row)
            conn.execute(
                """
                UPDATE calls
                SET state = ?, error = ?, elapsed_ms = ?
                WHERE call_id = ? AND state = 'running'
                """,
                (new_state, stored_error, elapsed, call_id),
            )
        return None

    _write(db, tx)
    return None
