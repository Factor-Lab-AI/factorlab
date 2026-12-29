"""Connect a local command port to an independently persisted simulation account."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from factorlab.io.artifacts import describe


def _dump(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _utc(value: str) -> str:
    stamp = datetime.fromisoformat(value)
    if len(value) == 10:
        stamp = stamp.replace(tzinfo=timezone.utc)
    if stamp.tzinfo is None:
        raise ValueError("TIMEZONE_REQUIRED")
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _check(reply):
    if reply and reply.get("ok") is False:
        raise ValueError(reply["error"])


class Controller:
    """Run one foreground paper account. UI requests never drive its event clock."""

    def __init__(self, root: Path, state: Path, factory: Callable, plans: dict):
        self.root = Path(root).resolve()
        self.state = Path(state)
        self.state.mkdir(exist_ok=True, parents=True)
        self._factory = factory
        self._plans = plans
        self._lock = threading.RLock()
        with self._transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS commands(id TEXT PRIMARY KEY, request TEXT, reply TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS active(id INTEGER PRIMARY KEY CHECK(id=1), task TEXT)"
            )

    @contextmanager
    def _transaction(self):
        with self._lock, closing(sqlite3.connect(self.state / "tasks.sqlite")) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _active(self, db):
        row = db.execute("SELECT task FROM active").fetchone()
        if not row:
            return None, None
        task = json.loads(row[0])
        return task, self._factory(self.state / task["ledger"])

    def _plan(self, params, command_id):
        key = params["strategy"]
        pin, spec = self._plans[key]
        path = (self.root / key).resolve()
        if (
            not path.is_relative_to(self.root)
            or describe(path, expected_sha=pin)["kind"] != "strategy"
        ):
            raise ValueError("INVALID_STRATEGY")
        if params.get("strategy_sha", pin) != pin:
            raise ValueError("VERSION_CONFLICT")
        cash = float(params["initial_cash"])
        if not math.isfinite(cash) or cash <= 0:
            raise ValueError("INVALID_CASH")
        if params["frequency"] not in ("1d", "daily"):
            raise ValueError("FREQUENCY_UNSUPPORTED")
        if params.get("benchmark") != spec["benchmark"]:
            raise ValueError("BENCHMARK_UNSUPPORTED")
        universe = {s for e in spec["events"] for s in e["prices"]}
        selected = set(params["symbols"]) or universe
        if not selected or not selected <= universe:
            raise ValueError("UNKNOWN_SYMBOL")
        start, end = _utc(params["start"]), _utc(params["end_excl"])

        def in_range(item):
            return start <= item["at"] < end

        events = [
            {**e, "prices": {s: p for s, p in e["prices"].items() if s in selected}}
            for e in spec["events"]
            if in_range(e)
        ]
        if not events:
            raise ValueError("EMPTY_WINDOW")
        targets = [
            {**t, "weights": {s: w for s, w in t["weights"].items() if s in selected}}
            for t in spec["targets"]
            if in_range(t)
        ]
        return dict(
            start=start,
            end_excl=end,
            fee_bps=spec.get("fee_bps", 0),
            slippage_bps=spec.get("slippage_bps", 0),
            ledger=hashlib.sha256(command_id.encode()).hexdigest() + ".sqlite",
            strategy=key,
            strategy_sha=pin,
            events=events,
            targets=targets,
            refs=spec.get("refs", {}),
            project=spec.get("project"),
            calendar=spec.get("calendar", "XNYS"),
        )

    def command(self, action: str, payload: dict, command_id: str) -> dict:
        if not command_id or action not in {"start", "pause", "resume", "stop"}:
            return {"ok": False, "error": "INVALID_COMMAND"}
        request = _dump([action, payload])
        with self._transaction() as db:
            previous = db.execute(
                "SELECT request,reply FROM commands WHERE id=?", (command_id,)
            ).fetchone()
            if previous:
                if previous[0] == request:
                    return json.loads(previous[1])
                return {"ok": False, "error": "IDEMPOTENCY_CONFLICT"}
            task, account = self._active(db)
            if action == "start":
                if account and account.status()["state"] in {"running", "paused"}:
                    return {"ok": False, "error": "ALREADY_RUNNING"}
                try:
                    task = self._plan(payload, command_id)
                except (KeyError, TypeError, ValueError):
                    return {"ok": False, "error": "INVALID_PLAN"}
                payload = {
                    "fee_bps": task["fee_bps"],
                    "slippage_bps": task["slippage_bps"],
                    **payload,
                    "symbols": payload["symbols"] or None,
                    "start": task["start"],
                    "end_excl": task["end_excl"],
                }
                account = self._factory(self.state / task["ledger"])
            if not account:
                return {"ok": False, "error": "NO_ACCOUNT"}
            requested = payload.get("account", payload.get("account_id"))
            if requested is not None and requested != account.status().get("account_id"):
                return {"ok": False, "error": "STALE_ACCOUNT"}
            result = account.command(
                action, payload, command_id, expected_revision=payload.get("expected_revision")
            )
            if result["ok"] and action == "start":
                db.execute("INSERT OR REPLACE INTO active VALUES (1,?)", (_dump(task),))
            db.execute("INSERT INTO commands VALUES (?,?,?)", (command_id, request, _dump(result)))
            return result

    def status(self) -> dict:
        with self._transaction() as db:
            task, account = self._active(db)
            if not task:
                return {"state": "idle", "revision": 0, "seq": 0}
            from .trace import enrich

            snapshot = {
                **account.status(),
                "strategy_sha": task["strategy_sha"],
                "refs": task["refs"],
                "fills": account.fills(),
                "nav_history": account.nav(),
                "orders": account.orders(),
            }
        snapshot["fills"] = enrich(self.root, task, snapshot)
        return snapshot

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
                    if (not n or events[n - 1]["at"] <= target["at"]) and target["at"] < events[n][
                        "at"
                    ]:
                        _check(account.submit_target(target))
                _check(account.process_event(events[n]))
            if n + 1 >= len(events):
                _check(account.command("stop", {}, "end-" + task["ledger"]))
