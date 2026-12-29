"""QA round 2 blocker: persisted daily ledger fault must be visible through detail too."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from factorlab.io.artifacts import Table, describe, publish
from factorlab.six.books import Books

SUMMARY_KEYS = {
    "account_id",
    "name",
    "state",
    "revision",
    "mode",
    "seq",
    "event_count",
    "initial_cash",
    "cash",
    "nav",
    "total_return",
    "strategy",
    "strategy_sha",
    "last_event_at",
    "config",
}
EVENTS = [
    {"at": "2025-01-06T14:30:00.000000Z", "prices": {"X": 100.0}, "benchmark": 100.0},
    {"at": "2025-01-07T14:30:00.000000Z", "prices": {"X": 110.0}, "benchmark": 110.0},
]
TARGETS = [
    {"at": "2025-01-06T14:00:00.000000Z", "target_id": "t1", "weights": {"X": 0.5}}
]
NOW = datetime(2025, 1, 6, 21, 0, tzinfo=timezone.utc)


def _setup(tmp_path: Path):
    root = tmp_path / "published"
    root.mkdir(parents=True)
    strategy = publish(
        root,
        kind="strategy",
        name="oracle",
        version="v1",
        tables={"example": Table({"id": "text"}, ["id"], [{"id": "S"}])},
    )
    pin = describe(strategy)["release_sha256"]
    key = "strategy/oracle/v1"
    plan = dict(
        initial_cash=1000.0,
        fee_bps=20.0,
        slippage_bps=100.0,
        benchmark="X",
        events=EVENTS,
        targets=TARGETS,
        refs={},
    )
    plans = {key: (pin, plan)}
    state = tmp_path / "private"
    books = Books(root, state, plans, clock=lambda: NOW)
    return books, root, state, plans, key, pin


def _payload(key: str, pin: str, **overrides):
    base = dict(
        name="book",
        mode="daily",
        strategy=key,
        strategy_sha=pin,
        initial_cash=1000,
        symbols=["X"],
        start="2025-01-01",
        end_excl="2025-01-08",
        frequency="1d",
        benchmark="X",
        fee_bps=20,
        slippage_bps=100,
    )
    base.update(overrides)
    return base


def test_unreadable_daily_ledger_detail_reports_fault(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    healthy = books.command(
        "start", _payload(key, pin, name="healthy", mode="replay"), "open-healthy"
    )
    daily = books.command("start", _payload(key, pin, name="daily"), "open-daily")
    account_id = daily["account_id"]
    with sqlite3.connect(state / "books.sqlite") as db:
        ledger = db.execute(
            "SELECT ledger FROM accounts WHERE account_id = ?", (account_id,)
        ).fetchone()[0]
        db.execute(
            "INSERT INTO daily_pending VALUES (?, ?, ?)", (account_id, 0, "2025-01-06")
        )
    (state / "accounts" / account_id / ledger).unlink()

    books.tick()
    summaries = {row["account_id"]: row for row in books.list()}
    assert summaries[account_id]["state"] == "error"
    assert summaries[account_id]["fault"]["code"] == "DAILY_LEDGER_UNREADABLE"
    assert summaries[healthy["account_id"]]["seq"] == 1

    detail = books.detail(account_id)
    assert SUMMARY_KEYS <= set(detail)
    assert detail["state"] == "error"
    assert detail["fault"]["code"] == "DAILY_LEDGER_UNREADABLE"
    assert detail["positions"] == {}
    assert detail["nav_history"] == []
    assert detail["orders"] == []
    assert detail["fills"] == []
    with sqlite3.connect(state / "books.sqlite") as db:
        rows = db.execute(
            "SELECT account_id, seq, local_day FROM daily_pending"
        ).fetchall()
    assert rows == [(account_id, 0, "2025-01-06")]

    books.tick()
    after = {row["account_id"]: row for row in books.list()}
    assert after[account_id]["seq"] == 0
    assert after[account_id]["state"] == "error"
    assert after[healthy["account_id"]]["seq"] == 2
    assert books.detail(healthy["account_id"])["state"] == "stopped"

    reopened = Books(root, state, plans, clock=lambda: NOW)
    reopened_summary = {row["account_id"]: row for row in reopened.list()}
    assert reopened_summary[account_id]["fault"]["code"] == "DAILY_LEDGER_UNREADABLE"
    reopened_detail = reopened.detail(account_id)
    assert reopened_detail["state"] == "error"
    assert reopened_detail["fault"]["code"] == "DAILY_LEDGER_UNREADABLE"
    with sqlite3.connect(state / "books.sqlite") as db:
        assert db.execute(
            "SELECT account_id, seq, local_day FROM daily_pending"
        ).fetchall() == [(account_id, 0, "2025-01-06")]
    reopened.tick()
    assert {row["account_id"]: row for row in reopened.list()}[account_id]["seq"] == 0
