"""Multi-account paper books built on existing simulation accounts and Controller."""

from __future__ import annotations

import fcntl
import json
import math
import os
import sqlite3
import threading
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from factorlab.simulation import SimulationAccount, ledger as simulation_ledger
from factorlab.simulation.errors import SimulationError
from factorlab.simulation.model import canonical_json
from factorlab.six.books_daily import daily_day
from factorlab.six.control import Controller as _BaseController

ACTIONS = frozenset({"start", "pause", "resume", "stop"})
MODES = frozenset({"replay", "daily"})
_INTERNAL_COMMAND_PREFIX = "books-internal:end:"
_DAILY_FAULT_CODES = (
    "DAILY_LEDGER_UNREADABLE",
    "DAILY_LEDGER_REGRESSION",
    "DAILY_PENDING_DIVERGED",
)


class Controller(_BaseController):
    """Keep internal auto-stop command ids outside the caller command-id namespace."""

    def _internal_stop_key(self, ledger: str) -> str:
        base = _INTERNAL_COMMAND_PREFIX + ledger
        existing: set[str] = set()
        path = self.state / ledger
        if path.exists():
            try:
                with closing(simulation_ledger.connect(path, readonly=True)) as db:
                    existing = {
                        row[0] for row in db.execute("SELECT command_id FROM command")
                    }
            except sqlite3.Error:
                existing = set()
        key = base
        suffix = 0
        while key in existing:
            suffix += 1
            key = f"{base}:{suffix}"
        return key

    def tick(self) -> None:
        with self._transaction() as db:
            task, account = self._active(db)
            if not account:
                return
            status = account.status()
            if status["state"] != "running":
                return
            n = status["seq"]
            events = task["events"]
            if n < len(events):
                for target in task["targets"]:
                    if (not n or events[n - 1]["at"] <= target["at"]) and target[
                        "at"
                    ] < events[n]["at"]:
                        reply = account.submit_target(target)
                        if reply and reply.get("ok") is False:
                            raise ValueError(reply["error"])
                reply = account.process_event(events[n])
                if reply and reply.get("ok") is False:
                    raise ValueError(reply["error"])
            if n + 1 >= len(events):
                reply = account.command(
                    "stop", {}, self._internal_stop_key(task["ledger"])
                )
                if reply and reply.get("ok") is False:
                    raise ValueError(reply["error"])


_START_KEYS = frozenset(
    {
        "name",
        "mode",
        "strategy",
        "strategy_sha",
        "symbols",
        "start",
        "end_excl",
        "frequency",
        "benchmark",
        "initial_cash",
        "fee_bps",
        "slippage_bps",
        "timezone",
    }
)
_CONTROL_KEYS = frozenset({"account_id", "expected_revision"})
_CLONE_EXCLUDED = frozenset({"name", "mode"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    mode TEXT NOT NULL,
    strategy TEXT NOT NULL,
    strategy_sha TEXT NOT NULL,
    config_json TEXT NOT NULL,
    ledger TEXT NOT NULL,
    event_count INTEGER NOT NULL,
    timezone TEXT NOT NULL,
    daily_last_day TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS commands (
    command_id TEXT PRIMARY KEY,
    request TEXT NOT NULL,
    action TEXT NOT NULL,
    reply TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pending_commands (
    command_id TEXT PRIMARY KEY,
    request TEXT NOT NULL,
    action TEXT NOT NULL,
    account_id TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_pending (
    account_id TEXT PRIMARY KEY,
    seq INTEGER NOT NULL,
    local_day TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tick_retry(account_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS account_faults (
    account_id TEXT NOT NULL,
    code TEXT NOT NULL,
    detail TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (account_id, code)
);
"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _nonnegative_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _error_code(exc: Exception) -> str:
    if isinstance(exc, SimulationError):
        return exc.code
    text = str(exc)
    code = text.split(":", 1)[0]
    if code and code.isidentifier() and code.upper() == code:
        return code
    return "ACCOUNT_ERROR"


def _read_task(account_dir: Path) -> dict | None:
    path = account_dir / "tasks.sqlite"
    if not path.exists():
        return None
    with closing(sqlite3.connect(path, timeout=5.0)) as db:
        row = db.execute("SELECT task FROM active WHERE id=1").fetchone()
    if not row:
        return None
    task = json.loads(row[0])
    return task if isinstance(task, dict) else None


class Books:
    """Persist and advance multiple independent paper accounts under one state directory.

    Single-writer rule: every public operation takes an exclusive advisory file lock
    ``state/books.lock``. Concurrent writers on the same state fail with ``STATE_LOCKED``.
    """

    def __init__(
        self,
        root: Path,
        state: Path,
        plans: dict,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.state = Path(state)
        self.state.mkdir(parents=True, exist_ok=True)
        self._plans = plans
        self._clock = clock or _utc_now
        self._lock = threading.RLock()
        self._db_path = self.state / "books.sqlite"
        self._accounts_dir = self.state / "accounts"
        self._accounts_dir.mkdir(parents=True, exist_ok=True)
        self._state_lock_path = self.state / "books.lock"
        self._controllers: dict[str, Controller] = {}
        self._tasks: dict[str, dict] = {}
        with self._lock, self._state_lock():
            with closing(sqlite3.connect(self._db_path, timeout=5.0)) as db:
                db.executescript(_SCHEMA)
                self._migrate_fault_table(db)
            self._recover()

    def _migration_checkpoint(self, stage: str) -> None:
        """Fault injection point for process termination during a schema upgrade."""

    def _migrate_fault_table(self, db: sqlite3.Connection) -> None:
        """Atomically retain both current and previously stranded fault records."""
        # _SCHEMA creates account_faults if an interrupted old upgrade left only legacy.
        # BEGIN must precede DDL. The connection context rolls back on error.
        with db:
            db.execute("BEGIN IMMEDIATE")
            legacy = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='account_faults_legacy'"
            ).fetchone()
            columns = {
                r[1] for r in db.execute("PRAGMA table_info(account_faults)") if r[5]
            }
            if not legacy and columns == {"account_id", "code"}:
                return
            db.execute("ALTER TABLE account_faults RENAME TO account_faults_prior")
            self._migration_checkpoint("after_rename")
            db.execute(
                "CREATE TABLE account_faults (account_id TEXT NOT NULL, code TEXT NOT NULL, "
                "detail TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (account_id, code))"
            )
            self._migration_checkpoint("after_create")
            self._migration_checkpoint("before_copy")
            db.execute(
                "INSERT INTO account_faults SELECT account_id, code, detail, at FROM account_faults_prior"
            )
            if legacy:
                db.execute(
                    "INSERT INTO account_faults SELECT account_id, code, detail, at "
                    "FROM account_faults_legacy WHERE 1 ON CONFLICT(account_id,code) DO NOTHING"
                )
            self._migration_checkpoint("after_copy")
            db.execute("DROP TABLE account_faults_prior")
            if legacy:
                db.execute("DROP TABLE account_faults_legacy")
        self._migration_checkpoint("after_commit")

    @contextmanager
    def _state_lock(self):
        fd = os.open(self._state_lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise SimulationError(
                    "STATE_LOCKED", "another writer holds the state lock"
                ) from exc
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(fd)

    @contextmanager
    def _tx(self):
        with closing(
            sqlite3.connect(self._db_path, timeout=5.0, isolation_level=None)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            else:
                db.execute("COMMIT")

    def _read_rows(self) -> list[dict]:
        with closing(sqlite3.connect(self._db_path, timeout=5.0)) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row) for row in db.execute("SELECT * FROM accounts ORDER BY rowid")
            ]

    def _meta(self, account_id: str) -> dict | None:
        with closing(sqlite3.connect(self._db_path, timeout=5.0)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM accounts WHERE account_id = ?", (account_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    def _ledger_path(self, meta: dict) -> Path:
        return self._accounts_dir / meta["account_id"] / meta["ledger"]

    def _controller(self, meta: dict) -> Controller:
        account_id = meta["account_id"]
        cached = self._controllers.get(account_id)
        if cached is not None:
            return cached
        account_dir = self._accounts_dir / account_id
        account_dir.mkdir(parents=True, exist_ok=True)

        def factory(path):
            return SimulationAccount.open(path)

        controller = Controller(self.root, account_dir, factory, self._plans)
        self._controllers[account_id] = controller
        return controller

    def _task(self, meta: dict) -> dict:
        account_id = meta["account_id"]
        task = self._tasks.get(account_id)
        if task is None:
            task = _read_task(self._accounts_dir / account_id)
            if task is None:
                raise ValueError("TASK_MISSING")
            self._tasks[account_id] = task
        return task

    def _new_account_id(self, db: sqlite3.Connection) -> str:
        while True:
            account_id = "acct-" + uuid.uuid4().hex[:12]
            exists = db.execute(
                "SELECT 1 FROM accounts WHERE account_id = ?", (account_id,)
            ).fetchone()
            pending = db.execute(
                "SELECT 1 FROM pending_commands WHERE account_id = ?", (account_id,)
            ).fetchone()
            if (
                exists is None
                and pending is None
                and not (self._accounts_dir / account_id).exists()
            ):
                return account_id

    def _summary(
        self,
        meta: dict,
        status: dict,
        fault: dict | None = None,
        faults: list[dict] | None = None,
    ) -> dict:
        summary = {
            "account_id": meta["account_id"],
            "name": meta["name"],
            "state": status.get("state"),
            "revision": status.get("revision"),
            "mode": meta["mode"],
            "seq": status.get("seq", 0),
            "event_count": meta["event_count"],
            "initial_cash": status.get("initial_cash"),
            "cash": status.get("cash"),
            "nav": status.get("nav"),
            "total_return": status.get("total_return"),
            "strategy": meta["strategy"],
            "strategy_sha": meta["strategy_sha"],
            "last_event_at": status.get("last_event_at"),
            "config": json.loads(meta["config_json"]),
        }
        if fault is not None:
            summary["state"] = "error"
            summary["fault"] = {"code": fault["code"], "detail": fault["detail"]}
            if faults and len(faults) > 1:
                summary["faults"] = [
                    {"code": item["code"], "detail": item["detail"]} for item in faults
                ]
        with closing(sqlite3.connect(self._db_path, timeout=5)) as db:
            if db.execute(
                "SELECT 1 FROM tick_retry WHERE account_id=?", (meta["account_id"],)
            ).fetchone():
                summary["tick_error"] = "RETRY_PENDING"
            if fault is None:
                db.row_factory = sqlite3.Row
                pending = db.execute(
                    "SELECT * FROM pending_commands "
                    "WHERE account_id=? AND action!='start' ORDER BY rowid LIMIT 1",
                    (meta["account_id"],),
                ).fetchone()
                if pending:
                    payload = self._checked_control(dict(pending))
                    if payload is None:
                        summary["state"] = "error"
                        summary["fault"] = {"code": "CONTROL_RECEIPT_MISMATCH"}
                    else:
                        summary["pending_control"] = {
                            "command_id": pending["command_id"],
                            "action": pending["action"],
                            "expected_revision": payload["expected_revision"],
                        }
        return summary

    def _fallback_summary(
        self, meta: dict, fault: dict | None = None, faults: list[dict] | None = None
    ) -> dict:
        summary = {
            "account_id": meta["account_id"],
            "name": meta["name"],
            "state": "error",
            "revision": 0,
            "mode": meta["mode"],
            "seq": 0,
            "event_count": meta["event_count"],
            "initial_cash": None,
            "cash": None,
            "nav": None,
            "total_return": None,
            "strategy": meta["strategy"],
            "strategy_sha": meta["strategy_sha"],
            "last_event_at": None,
            "config": json.loads(meta["config_json"]),
        }
        if fault is not None:
            summary["fault"] = {"code": fault["code"], "detail": fault["detail"]}
            if faults and len(faults) > 1:
                summary["faults"] = [
                    {"code": item["code"], "detail": item["detail"]} for item in faults
                ]
        # An unreadable ledger already has state=error. Retry flags apply to readable books only.
        return summary

    def _faults_for(self, account_id: str) -> list[dict]:
        with closing(sqlite3.connect(self._db_path, timeout=5.0)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT * FROM account_faults WHERE account_id = ? ORDER BY code",
                (account_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def _fault(self, account_id: str) -> dict | None:
        faults = self._faults_for(account_id)
        return faults[0] if faults else None

    def _fault_codes(self, account_id: str) -> set[str]:
        return {row["code"] for row in self._faults_for(account_id)}

    def _fault_ids(self) -> set[str]:
        with closing(sqlite3.connect(self._db_path, timeout=5.0)) as db:
            return {
                row[0] for row in db.execute("SELECT account_id FROM account_faults")
            }

    def _record_fault(self, account_id: str, code: str, detail: str) -> None:
        with self._tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO account_faults(account_id, code, detail, at) "
                "VALUES (?, ?, ?, ?)",
                (
                    account_id,
                    code,
                    detail,
                    _utc_now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                ),
            )

    def _store_command(
        self,
        db: sqlite3.Connection,
        command_id: str,
        request: str,
        action: str,
        receipt: dict,
    ) -> None:
        db.execute(
            "INSERT OR IGNORE INTO commands(command_id, request, action, reply) VALUES (?, ?, ?, ?)",
            (command_id, request, action, canonical_json(receipt)),
        )

    def _start_timezone(self, payload: dict, spec: object) -> object:
        tz_name = payload.get("timezone")
        if tz_name is None and isinstance(spec, dict):
            tz_name = spec.get("timezone")
        if tz_name is None:
            tz_name = "UTC"
        return tz_name

    def _validate_start(self, payload: dict) -> str | None:
        if set(payload) - _START_KEYS:
            return "INVALID_PAYLOAD"
        for fee_key in ("fee_bps", "slippage_bps"):
            if fee_key in payload and not _nonnegative_number(payload[fee_key]):
                return "INVALID_PAYLOAD"
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip():
            return "INVALID_PLAN"
        mode = payload.get("mode")
        if mode not in MODES:
            return "INVALID_PLAN"
        key = payload.get("strategy")
        if not isinstance(key, str) or key not in self._plans:
            return "INVALID_PLAN"
        pin, spec = self._plans[key]
        sha = payload.get("strategy_sha")
        if not isinstance(sha, str) or not sha or sha != pin:
            return "VERSION_CONFLICT"
        tz_name = self._start_timezone(payload, spec)
        if not isinstance(tz_name, str):
            return "INVALID_PLAN"
        try:
            ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            return "INVALID_PLAN"
        return None

    def _meta_from_start(self, account_id: str, payload: dict, task: dict) -> dict:
        _pin, spec = self._plans[task["strategy"]]
        tz_name = self._start_timezone(payload, spec)
        config = {k: v for k, v in payload.items() if k not in _CLONE_EXCLUDED}
        config["strategy"] = task["strategy"]
        config["strategy_sha"] = task["strategy_sha"]
        config["start"] = task["start"]
        config["end_excl"] = task["end_excl"]
        config["timezone"] = tz_name
        if "fee_bps" not in config:
            config["fee_bps"] = task["fee_bps"]
        if "slippage_bps" not in config:
            config["slippage_bps"] = task["slippage_bps"]
        return {
            "account_id": account_id,
            "name": payload["name"],
            "mode": payload["mode"],
            "strategy": task["strategy"],
            "strategy_sha": task["strategy_sha"],
            "config_json": canonical_json(config),
            "ledger": task["ledger"],
            "event_count": len(task.get("events", [])),
            "timezone": tz_name,
            "created_at": _utc_now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        }

    def _insert_account(self, db: sqlite3.Connection, meta: dict) -> None:
        db.execute(
            "INSERT OR IGNORE INTO accounts(account_id, name, mode, strategy, strategy_sha, "
            "config_json, ledger, event_count, timezone, daily_last_day, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                meta["account_id"],
                meta["name"],
                meta["mode"],
                meta["strategy"],
                meta["strategy_sha"],
                meta["config_json"],
                meta["ledger"],
                meta["event_count"],
                meta["timezone"],
                None,
                meta["created_at"],
            ),
        )

    def _completed_start(
        self, account_id: str, payload: dict
    ) -> tuple[dict, dict] | None:
        account_dir = self._accounts_dir / account_id
        if not account_dir.is_dir():
            return None
        try:
            task = _read_task(account_dir)
        except Exception:
            return None
        if not isinstance(task, dict):
            return None
        ledger = task.get("ledger")
        if not isinstance(ledger, str) or not ledger or Path(ledger).name != ledger:
            return None
        if task.get("strategy") != payload.get("strategy"):
            return None
        if task.get("strategy_sha") != payload.get("strategy_sha"):
            return None
        ledger_path = account_dir / ledger
        if not ledger_path.exists():
            return None
        try:
            status = SimulationAccount(str(ledger_path)).status()
        except Exception:
            return None
        if status.get("account_id") != account_id:
            return None
        if status.get("state") not in ("running", "paused", "stopped"):
            return None
        return task, status

    def _ensure_started(
        self, account_id: str, payload: dict, command_id: str
    ) -> tuple[dict | None, dict | None, str | None]:
        completed = self._completed_start(account_id, payload)
        if completed is not None:
            task, status = completed
            receipt = {
                "ok": True,
                "account_id": account_id,
                "state": status["state"],
                "revision": status["revision"],
            }
            return task, receipt, None
        account_dir = self._accounts_dir / account_id
        if account_dir.exists():
            self._quarantine(account_dir)
        account_dir.mkdir(parents=True, exist_ok=False)

        def factory(path, _account_id=account_id):
            return SimulationAccount.create(path, account_id=_account_id)

        try:
            controller = Controller(self.root, account_dir, factory, self._plans)
            result = controller.command("start", payload, command_id)
            if not result.get("ok"):
                self._quarantine(account_dir)
                return None, None, result.get("error", "INVALID_PLAN")
            task = _read_task(account_dir)
            if task is None or not isinstance(task.get("ledger"), str):
                self._quarantine(account_dir)
                return None, None, "ACCOUNT_ERROR"
            receipt = {
                "ok": True,
                "account_id": account_id,
                "state": result["state"],
                "revision": result["revision"],
            }
            return task, receipt, None
        except Exception as exc:
            self._quarantine(account_dir)
            return None, None, _error_code(exc)

    def _finalize_start(
        self,
        command_id: str,
        request: str,
        account_id: str,
        payload: dict,
        task: dict,
        receipt: dict,
    ) -> dict:
        meta = self._meta_from_start(account_id, payload, task)
        with self._tx() as db:
            self._insert_account(db, meta)
            self._store_command(db, command_id, request, "start", receipt)
            db.execute(
                "DELETE FROM pending_commands WHERE command_id = ?", (command_id,)
            )
        self._controllers.pop(account_id, None)
        self._tasks[account_id] = task
        return receipt

    def _command_start(self, payload: dict, command_id: str, request: str) -> dict:
        with self._tx() as db:
            previous = db.execute(
                "SELECT request, reply FROM commands WHERE command_id = ?",
                (command_id,),
            ).fetchone()
            if previous is not None:
                if previous["request"] == request:
                    return json.loads(previous["reply"])
                return {"ok": False, "error": "IDEMPOTENCY_CONFLICT"}
            pending = db.execute(
                "SELECT * FROM pending_commands WHERE command_id = ?", (command_id,)
            ).fetchone()
            if pending is not None:
                if pending["request"] != request:
                    return {"ok": False, "error": "IDEMPOTENCY_CONFLICT"}
                account_id = pending["account_id"]
            else:
                if command_id.startswith(_INTERNAL_COMMAND_PREFIX):
                    return {"ok": False, "error": "INVALID_COMMAND"}
                error = self._validate_start(payload)
                if error is not None:
                    receipt = {"ok": False, "error": error}
                    self._store_command(db, command_id, request, "start", receipt)
                    return receipt
                account_id = self._new_account_id(db)
                db.execute(
                    "INSERT INTO pending_commands(command_id, request, action, account_id, "
                    "payload_json) VALUES (?, ?, ?, ?, ?)",
                    (command_id, request, "start", account_id, canonical_json(payload)),
                )
        task, receipt, error = self._ensure_started(account_id, payload, command_id)
        if error is not None or task is None or receipt is None:
            failure = {"ok": False, "error": error or "ACCOUNT_ERROR"}
            with self._tx() as db:
                previous = db.execute(
                    "SELECT request, reply FROM commands WHERE command_id = ?",
                    (command_id,),
                ).fetchone()
                if previous is not None and previous["request"] == request:
                    return json.loads(previous["reply"])
                self._store_command(db, command_id, request, "start", failure)
                db.execute(
                    "DELETE FROM pending_commands WHERE command_id = ?", (command_id,)
                )
            return failure
        return self._finalize_start(
            command_id, request, account_id, payload, task, receipt
        )

    def _stored_control_receipt(
        self, meta: dict, command_id: str, action: str, payload: dict
    ) -> dict | None:
        return self._read_control_result(meta, command_id, action, payload)

    def _control_mismatch(self, account_id: str, detail: str) -> None:
        self._record_fault(account_id, "CONTROL_RECEIPT_MISMATCH", detail)
        raise SimulationError("RECEIPT_MISMATCH", detail)

    def _ledger_control_row(
        self, meta: dict, command_id: str
    ) -> tuple[str, dict | None]:
        path = self._ledger_path(meta)
        if not path.exists():
            return "unreadable", None
        try:
            with closing(simulation_ledger.connect(path, readonly=True)) as db:
                row = db.execute(
                    "SELECT action, payload_json, receipt_json FROM command "
                    "WHERE account_id = ? AND command_id = ?",
                    (meta["account_id"], command_id),
                ).fetchone()
        except sqlite3.Error:
            return "unreadable", None
        if row is None:
            return "missing", None
        try:
            action = row["action"]
            payload = json.loads(row["payload_json"])
            receipt = json.loads(row["receipt_json"])
        except (TypeError, ValueError):
            return "invalid", None
        if (
            not isinstance(action, str)
            or not isinstance(payload, dict)
            or not isinstance(receipt, dict)
        ):
            return "invalid", None
        return "ok", {"action": action, "payload": payload, "receipt": receipt}

    def _tasks_control_row(
        self, meta: dict, command_id: str, action: str, payload: dict
    ) -> dict | None:
        path = self._accounts_dir / meta["account_id"] / "tasks.sqlite"
        if not path.exists():
            return None
        try:
            with closing(sqlite3.connect(path, timeout=5.0)) as db:
                db.row_factory = sqlite3.Row
                row = db.execute(
                    "SELECT request, reply FROM commands WHERE id = ?", (command_id,)
                ).fetchone()
        except sqlite3.Error:
            return None
        if row is None:
            return None
        try:
            stored = json.loads(row["request"])
            reply = json.loads(row["reply"])
        except (TypeError, ValueError):
            self._control_mismatch(
                meta["account_id"], "stored control receipt is not valid JSON"
            )
        if (
            not isinstance(stored, list)
            or len(stored) != 2
            or stored[0] != action
            or stored[1] != payload
            or not isinstance(reply, dict)
        ):
            self._control_mismatch(
                meta["account_id"], "stored control receipt request mismatch"
            )
        return reply

    def _read_control_result(
        self, meta: dict, command_id: str, action: str, payload: dict
    ) -> dict | None:
        account_id = meta["account_id"]
        reply = self._tasks_control_row(meta, command_id, action, payload)
        if reply is not None:
            if reply.get("ok") is True:
                state = reply.get("state")
                revision = reply.get("revision")
                if (
                    not isinstance(state, str)
                    or isinstance(revision, bool)
                    or not isinstance(revision, int)
                ):
                    self._control_mismatch(
                        account_id, "stored success receipt has invalid state/revision"
                    )
                kind, ledger_row = self._ledger_control_row(meta, command_id)
                if kind == "unreadable":
                    self._control_mismatch(
                        account_id, "ledger unreadable for stored control receipt"
                    )
                if kind != "ok":
                    self._control_mismatch(
                        account_id,
                        "stored success receipt has no matching ledger command",
                    )
                receipt = ledger_row["receipt"]
                if (
                    ledger_row["action"] != action
                    or ledger_row["payload"] != payload
                    or receipt.get("ok") is not True
                    or receipt.get("state") != state
                    or receipt.get("revision") != revision
                ):
                    self._control_mismatch(
                        account_id, "stored success receipt differs from ledger command"
                    )
                return {
                    "ok": True,
                    "account_id": account_id,
                    "state": state,
                    "revision": revision,
                }
            state = reply.get("state")
            revision = reply.get("revision")
            if (
                not isinstance(state, str)
                or isinstance(revision, bool)
                or not isinstance(revision, int)
                or revision < 0
            ):
                self._control_mismatch(
                    account_id, "stored failure receipt has invalid state/revision"
                )
            kind, ledger_row = self._ledger_control_row(meta, command_id)
            if kind == "unreadable":
                self._control_mismatch(
                    account_id, "ledger unreadable for stored control receipt"
                )
            if kind in ("ok", "invalid"):
                self._control_mismatch(
                    account_id, "stored failure receipt conflicts with ledger command"
                )
            try:
                status = SimulationAccount(str(self._ledger_path(meta))).status()
            except Exception:
                self._control_mismatch(
                    account_id, "ledger unreadable for stored control receipt"
                )
            current_revision = status.get("revision")
            if (
                not isinstance(current_revision, int)
                or isinstance(current_revision, bool)
                or revision > current_revision
                or (revision == current_revision and state != status.get("state"))
            ):
                self._control_mismatch(
                    account_id, "stored failure receipt state/revision is inconsistent"
                )
            error = reply.get("error")
            return {
                "ok": False,
                "error": error if isinstance(error, str) and error else "ACCOUNT_ERROR",
            }

        kind, ledger_row = self._ledger_control_row(meta, command_id)
        if kind == "ok":
            if ledger_row["action"] != action or ledger_row["payload"] != payload:
                self._control_mismatch(
                    account_id, "ledger command mismatch for pending control"
                )
            receipt = ledger_row["receipt"]
            state = receipt.get("state")
            revision = receipt.get("revision")
            if (
                receipt.get("ok") is not True
                or not isinstance(state, str)
                or isinstance(revision, bool)
                or not isinstance(revision, int)
            ):
                self._control_mismatch(account_id, "ledger command receipt is invalid")
            return {
                "ok": True,
                "account_id": account_id,
                "state": state,
                "revision": revision,
            }
        if kind == "invalid":
            self._control_mismatch(account_id, "ledger command row is invalid")
        if kind == "unreadable":
            self._control_mismatch(
                account_id, "ledger unreadable for stored control receipt"
            )
        return None

    @staticmethod
    def _checked_control(row: dict) -> dict | None:
        """Accept only the exact original control, including its revision and account."""
        try:
            payload = json.loads(row["payload_json"])
            if (
                isinstance(payload, dict)
                and set(payload) == _CONTROL_KEYS
                and payload["account_id"] == row["account_id"]
                and type(payload["expected_revision"]) is int
                and payload["expected_revision"] >= 0
                and row["action"] in {"pause", "resume", "stop"}
                and canonical_json([row["action"], payload]) == row["request"]
            ):
                return payload
        except (TypeError, ValueError, RecursionError):
            pass
        return None

    def _converge_control(self, row: dict) -> dict | None:
        command_id = row["command_id"]
        request = row["request"]
        action = row["action"]
        account_id = row["account_id"]
        meta = self._meta(account_id)
        if meta is None:
            with self._tx() as db:
                db.execute(
                    "DELETE FROM pending_commands WHERE command_id = ?", (command_id,)
                )
            return None
        payload = self._checked_control(row)
        if payload is None:
            self._record_fault(
                account_id,
                "CONTROL_RECEIPT_MISMATCH",
                "pending control payload is invalid",
            )
            return None
        try:
            receipt = self._read_control_result(meta, command_id, action, payload)
        except SimulationError as exc:
            if exc.code == "RECEIPT_MISMATCH":
                return None
            raise
        if receipt is None:
            return None
        with self._tx() as db:
            existing = db.execute(
                "SELECT request, reply FROM commands WHERE command_id = ?",
                (command_id,),
            ).fetchone()
            if existing is not None:
                if existing["request"] != request:
                    return None
                receipt = json.loads(existing["reply"])
            else:
                self._store_command(db, command_id, request, action, receipt)
            db.execute(
                "DELETE FROM pending_commands WHERE command_id = ?", (command_id,)
            )
            db.execute(
                "DELETE FROM account_faults WHERE account_id = ? AND code = 'CONTROL_RECEIPT_MISMATCH'",
                (account_id,),
            )
        return receipt

    def _resolve_pending_controls(self, account_id: str | None = None) -> None:
        with self._tx() as db:
            if account_id is None:
                rows = [
                    dict(r)
                    for r in db.execute(
                        "SELECT * FROM pending_commands WHERE action != 'start' ORDER BY rowid"
                    )
                ]
            else:
                rows = [
                    dict(r)
                    for r in db.execute(
                        "SELECT * FROM pending_commands WHERE action != 'start' AND account_id = ? "
                        "ORDER BY rowid",
                        (account_id,),
                    )
                ]
        for row in rows:
            self._converge_control(row)

    def _pending_control_accounts(self) -> set[str]:
        with closing(sqlite3.connect(self._db_path, timeout=5.0)) as db:
            return {
                row[0]
                for row in db.execute(
                    "SELECT DISTINCT account_id FROM pending_commands WHERE action != 'start'"
                )
            }

    def _finalize_control(
        self,
        command_id: str,
        request: str,
        action: str,
        account_id: str,
        receipt: dict,
    ) -> dict:
        with self._tx() as db:
            self._store_command(db, command_id, request, action, receipt)
            db.execute(
                "DELETE FROM pending_commands WHERE command_id = ?", (command_id,)
            )
        return receipt

    def _run_control(
        self,
        action: str,
        payload: dict,
        command_id: str,
        request: str,
        account_id: str,
    ) -> dict:
        meta = self._meta(account_id)
        if meta is None:
            return self._finalize_control(
                command_id,
                request,
                action,
                account_id,
                {"ok": False, "error": "NO_ACCOUNT"},
            )
        try:
            result = self._controller(meta).command(action, payload, command_id)
        except Exception as exc:
            return {"ok": False, "error": _error_code(exc)}
        if result.get("ok") is True:
            receipt = {
                "ok": True,
                "account_id": account_id,
                "state": result["state"],
                "revision": result["revision"],
            }
        else:
            receipt = {"ok": False, "error": result.get("error", "ACCOUNT_ERROR")}
        return self._finalize_control(command_id, request, action, account_id, receipt)

    def _command_control(
        self, action: str, payload: dict, command_id: str, request: str
    ) -> dict:
        pending_row = None
        with self._tx() as db:
            previous = db.execute(
                "SELECT request, reply FROM commands WHERE command_id = ?",
                (command_id,),
            ).fetchone()
            if previous is not None:
                if previous["request"] == request:
                    return json.loads(previous["reply"])
                return {"ok": False, "error": "IDEMPOTENCY_CONFLICT"}
            pending = db.execute(
                "SELECT * FROM pending_commands WHERE command_id = ?", (command_id,)
            ).fetchone()
            if pending is not None:
                if pending["request"] != request:
                    return {"ok": False, "error": "IDEMPOTENCY_CONFLICT"}
                pending_row = dict(pending)
                account_id = pending_row["account_id"]
            else:
                if command_id.startswith(_INTERNAL_COMMAND_PREFIX):
                    return {"ok": False, "error": "INVALID_COMMAND"}
                if set(payload) - _CONTROL_KEYS:
                    failure = {"ok": False, "error": "INVALID_PAYLOAD"}
                    self._store_command(db, command_id, request, action, failure)
                    return failure
                account_id = payload.get("account_id")
                expected = payload.get("expected_revision")
                if (
                    not isinstance(account_id, str)
                    or not account_id
                    or isinstance(expected, bool)
                    or not isinstance(expected, int)
                    or expected < 0
                ):
                    failure = {"ok": False, "error": "INVALID_PAYLOAD"}
                    self._store_command(db, command_id, request, action, failure)
                    return failure
                row = db.execute(
                    "SELECT * FROM accounts WHERE account_id = ?", (account_id,)
                ).fetchone()
                if row is None:
                    failure = {"ok": False, "error": "NO_ACCOUNT"}
                    self._store_command(db, command_id, request, action, failure)
                    return failure

        if pending_row is not None:
            self._resolve_pending_controls(account_id)
            self._resolve_daily_pending(account_id)
            with closing(sqlite3.connect(self._db_path, timeout=5.0)) as db:
                db.row_factory = sqlite3.Row
                existing = db.execute(
                    "SELECT request, reply FROM commands WHERE command_id = ?",
                    (command_id,),
                ).fetchone()
            if existing is not None:
                if existing["request"] == request:
                    return json.loads(existing["reply"])
                return {"ok": False, "error": "IDEMPOTENCY_CONFLICT"}
            codes = self._fault_codes(account_id)
            if "CONTROL_RECEIPT_MISMATCH" in codes:
                return {"ok": False, "error": "RECEIPT_MISMATCH"}
            if codes:
                return {"ok": False, "error": "ACCOUNT_FAULT"}
            return self._run_control(action, payload, command_id, request, account_id)

        self._resolve_pending_controls(account_id)
        self._resolve_daily_pending(account_id)
        if self._fault(account_id) is not None:
            return {"ok": False, "error": "ACCOUNT_FAULT"}
        if account_id in self._pending_control_accounts():
            return {"ok": False, "error": "ACCOUNT_FROZEN"}
        with self._tx() as db:
            db.execute(
                "INSERT INTO pending_commands(command_id, request, action, account_id, "
                "payload_json) VALUES (?, ?, ?, ?, ?)",
                (command_id, request, action, account_id, canonical_json(payload)),
            )
        return self._run_control(action, payload, command_id, request, account_id)

    def receipt(self, command_id: str) -> dict | None:
        """Look up a committed operation without replaying it."""
        with closing(sqlite3.connect(self._db_path, timeout=5)) as db:
            row = db.execute(
                "SELECT reply FROM commands WHERE command_id=?", (command_id,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def _quarantine(self, account_dir: Path) -> None:
        """Keep interrupted starts and unreferenced ledgers for offline inspection."""
        if account_dir.parent != self._accounts_dir or account_dir.name in {
            "",
            ".",
            "..",
        }:
            raise ValueError("INVALID_ACCOUNT_PATH")
        if not account_dir.exists() and not account_dir.is_symlink():
            return
        archive = self.state / "quarantine"
        archive.mkdir(mode=0o700, exist_ok=True)
        if archive.is_symlink():
            raise ValueError("INVALID_ACCOUNT_PATH")
        account_dir.rename(archive / uuid.uuid4().hex)

    def _recover(self) -> None:
        with self._tx() as db:
            pending = [
                dict(r)
                for r in db.execute("SELECT * FROM pending_commands ORDER BY rowid")
            ]
        for row in pending:
            if row["action"] == "start":
                self._recover_start(row)
        self._resolve_pending_controls()
        self._resolve_daily_pending()
        with self._tx() as db:
            known = {r[0] for r in db.execute("SELECT account_id FROM accounts")}
            pending_starts = {
                r[0]
                for r in db.execute(
                    "SELECT account_id FROM pending_commands WHERE action = 'start'"
                )
            }
        for path in list(self._accounts_dir.iterdir()):
            if (
                path.is_dir()
                and path.name not in known
                and path.name not in pending_starts
            ):
                self._quarantine(path)

    def _recover_start(self, row: dict) -> None:
        account_id = row["account_id"]
        payload = None
        try:
            payload = json.loads(row["payload_json"])
        except (TypeError, ValueError):
            payload = None
        task = None
        receipt = None
        meta = None
        if isinstance(payload, dict):
            try:
                completed = self._completed_start(account_id, payload)
                if completed is not None:
                    task, status = completed
                    meta = self._meta_from_start(account_id, payload, task)
                    receipt = {
                        "ok": True,
                        "account_id": account_id,
                        "state": status["state"],
                        "revision": status["revision"],
                    }
            except Exception:
                task = None
                meta = None
                receipt = None
        if task is not None and receipt is not None and meta is not None:
            with self._tx() as db:
                self._insert_account(db, meta)
                self._store_command(
                    db, row["command_id"], row["request"], "start", receipt
                )
                db.execute(
                    "DELETE FROM pending_commands WHERE command_id = ?",
                    (row["command_id"],),
                )
            self._tasks[account_id] = task
            return
        account_dir = self._accounts_dir / account_id
        if account_dir.exists():
            self._quarantine(account_dir)
        with self._tx() as db:
            db.execute(
                "DELETE FROM pending_commands WHERE command_id = ?",
                (row["command_id"],),
            )

    def _resolve_daily_pending(self, account_id: str | None = None) -> None:
        with self._tx() as db:
            if account_id is None:
                rows = db.execute(
                    "SELECT * FROM daily_pending ORDER BY rowid"
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM daily_pending WHERE account_id = ? ORDER BY rowid",
                    (account_id,),
                ).fetchall()
            daily = [dict(r) for r in rows]
        for row in daily:
            self._recover_daily(row)

    def _clear_faults(
        self, db: sqlite3.Connection, account_id: str, codes: tuple[str, ...]
    ) -> None:
        for code in codes:
            db.execute(
                "DELETE FROM account_faults WHERE account_id = ? AND code = ?",
                (account_id, code),
            )

    def _recover_daily(self, row: dict) -> None:
        account_id = row["account_id"]
        meta = self._meta(account_id)
        if meta is None:
            with self._tx() as db:
                db.execute(
                    "DELETE FROM daily_pending WHERE account_id = ?", (account_id,)
                )
                self._clear_faults(db, account_id, _DAILY_FAULT_CODES)
            return
        try:
            status = SimulationAccount(str(self._ledger_path(meta))).status()
        except Exception:
            self._record_fault(
                account_id,
                "DAILY_LEDGER_UNREADABLE",
                "cannot read ledger for pending daily advance",
            )
            return
        seq = status.get("seq", 0)
        pending_seq = row["seq"]
        if seq < pending_seq:
            self._record_fault(
                account_id,
                "DAILY_LEDGER_REGRESSION",
                f"daily_pending seq {pending_seq} ahead of ledger seq {seq}",
            )
            return
        if seq == pending_seq:
            with self._tx() as db:
                db.execute(
                    "DELETE FROM daily_pending WHERE account_id = ?", (account_id,)
                )
                self._clear_faults(db, account_id, _DAILY_FAULT_CODES)
            return
        if seq == pending_seq + 1:
            self._finalize_daily_advance(account_id, row["local_day"])
            return
        self._record_fault(
            account_id,
            "DAILY_PENDING_DIVERGED",
            f"daily_pending seq {pending_seq} expects ledger seq {pending_seq + 1}, found {seq}",
        )

    def command(self, action: str, payload: dict, command_id: str) -> dict:
        """Apply one idempotent account command and return a compact receipt."""
        if not isinstance(command_id, str) or not command_id or action not in ACTIONS:
            return {"ok": False, "error": "INVALID_COMMAND"}
        if not isinstance(payload, dict):
            return {"ok": False, "error": "INVALID_PAYLOAD"}
        try:
            request = canonical_json([action, payload])
        except (TypeError, ValueError):
            return {"ok": False, "error": "INVALID_PAYLOAD"}
        with self._lock:
            try:
                with self._state_lock():
                    if action == "start":
                        return self._command_start(payload, command_id, request)
                    return self._command_control(action, payload, command_id, request)
            except SimulationError as exc:
                if exc.code == "STATE_LOCKED":
                    return {"ok": False, "error": "STATE_LOCKED"}
                raise

    def list(self) -> list[dict]:
        """Return lightweight per-account summaries without reading fills/orders/nav detail."""
        with self._lock, self._state_lock():
            rows = self._read_rows()
            faults_by_account: dict[str, list[dict]] = {}
            for row in sorted(
                self._all_faults(), key=lambda item: (item["account_id"], item["code"])
            ):
                faults_by_account.setdefault(row["account_id"], []).append(row)
            summaries = []
            for meta in rows:
                fault_list = faults_by_account.get(meta["account_id"])
                fault = fault_list[0] if fault_list else None
                try:
                    status = SimulationAccount(str(self._ledger_path(meta))).status()
                except Exception:
                    summaries.append(self._fallback_summary(meta, fault, fault_list))
                else:
                    summaries.append(self._summary(meta, status, fault, fault_list))
            return summaries

    def _all_faults(self) -> list[dict]:
        with closing(sqlite3.connect(self._db_path, timeout=5.0)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM account_faults")]

    def configuration(self, account_id: str) -> dict:
        """Copy initial parameters without opening a ledger or advancing the book."""
        meta = self._meta(account_id)
        if meta is None:
            raise KeyError(account_id)
        return dict(json.loads(meta["config_json"]), name=meta["name"], mode=meta["mode"])

    def validate_window(self, config: dict) -> None:
        """Check the plan binding and nonempty UTC window without allocating an account."""
        if self._validate_start(config) or not any(
            config["start"] <= event["at"][:10] < config["end_excl"]
            for event in self._plans[config["strategy"]][1]["events"]
        ):
            raise ValueError("INVALID_PLAN")

    def detail(self, account_id: str) -> dict:
        """Return one account summary plus positions, nav history, orders and traced fills."""
        with self._lock, self._state_lock():
            meta = self._meta(account_id)
            if meta is None:
                raise ValueError("NO_ACCOUNT")
            fault_list = self._faults_for(account_id)
            fault = fault_list[0] if fault_list else None
            if fault is not None:
                try:
                    SimulationAccount(str(self._ledger_path(meta))).status()
                    status = self._controller(meta).status()
                except Exception:
                    return {
                        **self._fallback_summary(meta, fault, fault_list),
                        "positions": {},
                        "nav_history": [],
                        "orders": [],
                        "fills": [],
                    }
            else:
                status = self._controller(meta).status()
            summary = self._summary(meta, status, fault, fault_list)
            return {
                **summary,
                "positions": status.get("positions", {}),
                "nav_history": status.get("nav_history", []),
                "orders": status.get("orders", []),
                "fills": status.get("fills", []),
            }

    def tick(self) -> None:
        """Advance every running account independently by one eligible market event."""
        with self._lock, self._state_lock():
            self._resolve_pending_controls()
            self._resolve_daily_pending()
            blocked = self._fault_ids() | self._pending_control_accounts()
            for meta in self._read_rows():
                if meta["account_id"] in blocked:
                    continue
                try:
                    self._tick_one(meta)
                except Exception:
                    with self._tx() as db:
                        db.execute(
                            "INSERT OR IGNORE INTO tick_retry VALUES(?)",
                            (meta["account_id"],),
                        )
                else:
                    with self._tx() as db:
                        db.execute(
                            "DELETE FROM tick_retry WHERE account_id=?",
                            (meta["account_id"],),
                        )

    def _begin_daily_advance(self, account_id: str, seq: int, day: str) -> None:
        with self._tx() as db:
            db.execute(
                "INSERT INTO daily_pending(account_id, seq, local_day) VALUES (?, ?, ?)",
                (account_id, seq, day),
            )

    def _apply_watermark(
        self, db: sqlite3.Connection, account_id: str, day: str
    ) -> None:
        db.execute(
            "UPDATE accounts SET daily_last_day = CASE "
            "WHEN daily_last_day IS NULL OR daily_last_day < ? THEN ? "
            "ELSE daily_last_day END WHERE account_id = ?",
            (day, day, account_id),
        )

    def _finalize_daily_advance(self, account_id: str, day: str) -> None:
        with self._tx() as db:
            self._apply_watermark(db, account_id, day)
            db.execute("DELETE FROM daily_pending WHERE account_id = ?", (account_id,))
            self._clear_faults(db, account_id, _DAILY_FAULT_CODES)

    def _tick_one(self, meta: dict) -> None:
        account_id = meta["account_id"]
        if self._fault(account_id) is not None:
            return
        if meta["mode"] == "replay":
            self._controller(meta).tick()
            return
        status = SimulationAccount(str(self._ledger_path(meta))).status()
        if status.get("state") != "running":
            return
        seq = status.get("seq", 0)
        events = self._task(meta).get("events", [])
        if seq >= len(events):
            self._controller(meta).tick()
            return
        now = self._clock()
        if not isinstance(now, datetime):
            raise ValueError("INVALID_CLOCK")
        if now.tzinfo is None or now.utcoffset() is None:
            now = now.replace(tzinfo=timezone.utc)
        day = daily_day(
            events[seq]["at"],
            now,
            meta.get("daily_last_day"),
            meta.get("timezone") or "UTC",
            calendar_name=self._task(meta).get("calendar", "XNYS"),
        )
        if day is None:
            return
        self._begin_daily_advance(account_id, seq, day)
        self._controller(meta).tick()
        self._recover_daily({"account_id": account_id, "seq": seq, "local_day": day})
