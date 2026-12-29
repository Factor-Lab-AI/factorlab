"""Synthetic unit tests for the multi-account Books service (TDD)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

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
    {
        "at": "2025-01-02T14:30:00.000000Z",
        "prices": {"A": 100.0, "B": 50.0},
        "benchmark": 100.0,
    },
    {
        "at": "2025-01-03T14:30:00.000000Z",
        "prices": {"A": 110.0, "B": 50.0},
        "benchmark": 102.0,
    },
    {
        "at": "2025-01-06T14:30:00.000000Z",
        "prices": {"A": 105.0, "B": 52.0},
        "benchmark": 101.0,
    },
    {
        "at": "2025-01-07T14:30:00.000000Z",
        "prices": {"A": 107.0, "B": 53.0},
        "benchmark": 103.0,
    },
]
TARGETS = [
    {
        "at": "2025-01-01T21:00:00.000000Z",
        "target_id": "t1",
        "weights": {"A": 0.4, "B": 0.4},
    },
    {
        "at": "2025-01-05T21:00:00.000000Z",
        "target_id": "t2",
        "weights": {"A": 1.0},
    },
]


def _setup(tmp_path: Path, *, clock=None):
    root = tmp_path / "published"
    root.mkdir()
    strategy = publish(
        root,
        kind="strategy",
        name="alpha",
        version="v1",
        tables={"example": Table({"id": "text"}, ["id"], [{"id": "S"}])},
    )
    pin = describe(strategy)["release_sha256"]
    key = "strategy/alpha/v1"
    plan = dict(
        initial_cash=100000.0,
        fee_bps=3.0,
        slippage_bps=2.0,
        benchmark="index",
        events=EVENTS,
        targets=TARGETS,
        refs={},
    )
    plans = {key: (pin, plan)}
    state = tmp_path / "private"
    books = (
        Books(root, state, plans)
        if clock is None
        else Books(root, state, plans, clock=clock)
    )
    return books, state, plans, key, pin


def _payload(key: str, pin: str, **overrides):
    base = dict(
        name="book-one",
        mode="replay",
        strategy=key,
        strategy_sha=pin,
        initial_cash=100000,
        symbols=["A", "B"],
        start="2025-01-01",
        end_excl="2025-01-08",
        frequency="1d",
        benchmark="index",
        fee_bps=30,
        slippage_bps=5,
    )
    base.update(overrides)
    return base


def _start(books, key, pin, command_id="start-1", **overrides):
    return books.command("start", _payload(key, pin, **overrides), command_id)


def test_start_list_detail_tick_clone_and_restart(tmp_path):
    books, state, plans, key, pin = _setup(tmp_path)
    assert books.list() == []

    receipt = _start(books, key, pin, "start-1")
    assert receipt["ok"] is True
    assert set(receipt) == {"ok", "account_id", "state", "revision"}
    assert receipt["state"] == "running" and receipt["revision"] == 1
    account_id = receipt["account_id"]
    assert books.command("start", _payload(key, pin), "start-1") == receipt
    assert books.command("start", _payload(key, pin, initial_cash=1), "start-1") == {
        "ok": False,
        "error": "IDEMPOTENCY_CONFLICT",
    }

    summaries = books.list()
    assert len(summaries) == 1
    summary = summaries[0]
    assert set(summary) == SUMMARY_KEYS
    assert summary["account_id"] == account_id
    assert summary["name"] == "book-one" and summary["mode"] == "replay"
    assert summary["state"] == "running" and summary["revision"] == 1
    assert summary["seq"] == 0 and summary["event_count"] == len(EVENTS)
    assert summary["initial_cash"] == 100000.0
    assert summary["cash"] == 100000.0 and summary["nav"] == 100000.0
    assert summary["total_return"] == 0.0
    assert summary["strategy"] == key and summary["strategy_sha"] == pin
    assert summary["last_event_at"] is None
    config = summary["config"]
    assert "name" not in config and "mode" not in config
    assert config["strategy"] == key and config["strategy_sha"] == pin
    assert config["fee_bps"] == 30 and config["slippage_bps"] == 5

    # The stored config clones a fresh account with a new name/mode.
    clone = books.command(
        "start", {**config, "name": "copy", "mode": "replay"}, "start-clone"
    )
    assert clone["ok"] is True and clone["account_id"] != account_id
    assert {row["name"] for row in books.list()} == {"book-one", "copy"}

    detail = books.detail(account_id)
    assert SUMMARY_KEYS <= set(detail)
    assert (
        detail["positions"] == {} and detail["orders"] == [] and detail["fills"] == []
    )
    assert detail["nav_history"] == []

    books.tick()
    summaries = {row["account_id"]: row for row in books.list()}
    for account in summaries.values():
        assert account["seq"] == 1
        assert account["last_event_at"] == EVENTS[0]["at"]
        assert account["cash"] == pytest.approx(100000 - 2 * (40020.0 + 120.06))
        assert account["nav"] == pytest.approx(100000 - 2 * (40020.0 + 120.06) + 80000)
        assert account["total_return"] == pytest.approx(
            (100000 - 2 * (40020.0 + 120.06) + 80000) / 100000 - 1
        )

    detail = books.detail(account_id)
    assert set(detail["positions"]) == {"A", "B"}
    assert detail["positions"]["A"]["quantity"] == 400
    assert detail["positions"]["B"]["quantity"] == 800
    assert len(detail["fills"]) == 2
    for fill in detail["fills"]:
        assert fill["fee"] == pytest.approx(fill["notional"] * 30 / 10000)
        assert fill["fill_price"] == pytest.approx(fill["price"] * (1 + 5 / 10000))
        assert "row_trace" in fill and isinstance(fill["row_trace"], dict)
    assert detail["orders"] and len(detail["orders"]) == 2
    assert detail["nav_history"][0]["at"] == EVENTS[0]["at"]
    assert detail["nav_history"][0]["benchmark"] == 100.0
    assert detail["nav_history"][0]["nav"] == pytest.approx(detail["nav"])

    for _ in range(3):
        books.tick()
    books.tick()  # exhausted replay accounts stay stopped
    final = books.detail(account_id)
    assert final["state"] == "stopped" and final["seq"] == len(EVENTS)
    assert final["nav_history"][-1]["benchmark"] == 103.0
    assert len(final["nav_history"]) == len(EVENTS)

    # Restart restores accounts, command idempotency and detail.
    restarted = Books(state.parent / "published", state, plans)
    assert {row["account_id"] for row in restarted.list()} == set(summaries)
    assert restarted.command("start", _payload(key, pin), "start-1") == receipt
    assert restarted.detail(account_id)["state"] == "stopped"
    assert restarted.detail(account_id)["nav_history"] == final["nav_history"]


def test_pause_resume_stop_stale_revision_and_errors(tmp_path):
    books, state, _plans, key, pin = _setup(tmp_path)
    receipt = _start(books, key, pin, "open")
    account_id = receipt["account_id"]
    books.tick()
    current = books.detail(account_id)
    stale = current["revision"] - 1

    def control(action, command_id, **overrides):
        payload = {"account_id": account_id, "expected_revision": current["revision"]}
        payload.update(overrides)
        return books.command(action, payload, command_id)

    bad = control("pause", "pause-stale", expected_revision=stale)
    assert bad == {"ok": False, "error": "STALE_REVISION"}
    assert (
        books.command(
            "pause",
            {"account_id": account_id, "expected_revision": stale},
            "pause-stale",
        )
        == bad
    )
    assert books.list()[0]["state"] == "running"

    paused = control("pause", "pause-1")
    assert paused["ok"] is True and paused["state"] == "paused"
    assert paused["revision"] == current["revision"] + 1
    books.tick()
    assert books.detail(account_id)["seq"] == current["seq"]

    current = books.detail(account_id)
    resumed = control("resume", "resume-1")
    assert resumed["ok"] is True and resumed["state"] == "running"
    books.tick()
    assert books.detail(account_id)["seq"] == current["seq"] + 1

    current = books.detail(account_id)
    assert control("stop", "stop-1")["state"] == "stopped"
    seq = books.detail(account_id)["seq"]
    books.tick()
    assert books.detail(account_id)["seq"] == seq

    assert books.command("start", _payload(key, pin), "bad-command")["ok"] is True
    assert books.command(
        "live", {"account_id": account_id, "expected_revision": 0}, "x"
    ) == {
        "ok": False,
        "error": "INVALID_COMMAND",
    }
    assert control("pause", "missing-field", account_id="") == {
        "ok": False,
        "error": "INVALID_PAYLOAD",
    }
    assert books.command(
        "pause", {"account_id": "missing", "expected_revision": 0}, "unknown-account"
    ) == {"ok": False, "error": "NO_ACCOUNT"}
    with pytest.raises(ValueError):
        books.detail("missing")


def test_version_rejection_plan_validation_and_symbol_filtering(tmp_path):
    books, state, _plans, key, pin = _setup(tmp_path)
    assert _start(books, key, pin, "wrong-sha", strategy_sha="0" * 64) == {
        "ok": False,
        "error": "VERSION_CONFLICT",
    }
    missing_sha = _payload(key, pin)
    missing_sha.pop("strategy_sha")
    assert books.command("start", missing_sha, "missing-sha") == {
        "ok": False,
        "error": "VERSION_CONFLICT",
    }
    for cid, overrides in [
        ("unknown-strategy", {"strategy": "strategy/alpha/v2"}),
        ("bad-mode", {"mode": "live"}),
        ("bad-cash", {"initial_cash": -5}),
        ("bad-symbols", {"symbols": ["ZZZ"]}),
        ("bad-frequency", {"frequency": "1m"}),
        ("bad-benchmark", {"benchmark": "OTHER"}),
        ("empty-window", {"start": "2030-01-01", "end_excl": "2030-01-02"}),
        ("missing-name", {"name": ""}),
    ]:
        assert _start(books, key, pin, cid, **overrides)["ok"] is False, cid
    assert books.list() == []
    account_dirs = list((state / "accounts").glob("*"))
    assert account_dirs == []

    receipt = _start(
        books,
        key,
        pin,
        "filtered",
        name="only-a",
        symbols=["A"],
        initial_cash=10000,
        fee_bps=50,
    )
    assert receipt["ok"] is True
    account_id = receipt["account_id"]
    config = books.list()[0]["config"]
    assert config["symbols"] == ["A"]
    assert config["fee_bps"] == 50 and config["slippage_bps"] == 5
    books.tick()
    detail = books.detail(account_id)
    assert list(detail["positions"]) == ["A"]
    assert detail["positions"]["A"]["quantity"] == 40
    assert {o["sid"] for o in detail["orders"]} == {"A"}
    assert {f["sid"] for f in detail["fills"]} == {"A"}
    fill = detail["fills"][0]
    assert fill["fee"] == pytest.approx(fill["notional"] * 50 / 10000)
    expected_cash = 10000 - 40 * 100 * 1.0005 - 40 * 100 * 1.0005 * 0.005
    assert detail["cash"] == pytest.approx(expected_cash)
    assert detail["nav"] == pytest.approx(expected_cash + 40 * 100)
    assert detail["nav_history"][0]["benchmark"] == 100.0


def test_daily_mode_uses_real_utc_time_and_one_sample_per_local_day(tmp_path):
    now = [datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)]
    books, state, plans, key, pin = _setup(tmp_path, clock=lambda: now[0])
    receipt = _start(books, key, pin, "daily-start", name="daily-book", mode="daily")
    assert receipt["ok"] is True
    account_id = receipt["account_id"]
    summary = books.list()[0]
    assert summary["mode"] == "daily" and summary["seq"] == 0
    assert "mode" not in summary["config"] and "name" not in summary["config"]

    # Jan 2 14:30 is due, but only one sample is advanced on local Jan 2.
    books.tick()
    assert books.list()[0]["seq"] == 1
    books.tick()
    assert books.list()[0]["seq"] == 1

    # Jan 3 sample becomes due on Jan 3, still one sample that local day.
    now[0] = datetime(2025, 1, 3, 15, 0, tzinfo=timezone.utc)
    books.tick()
    assert books.list()[0]["seq"] == 2
    books.tick()
    assert books.list()[0]["seq"] == 2

    # Jan 4 is not a due event day (next event is Jan 6), so nothing advances.
    now[0] = datetime(2025, 1, 4, 15, 0, tzinfo=timezone.utc)
    books.tick()
    assert books.list()[0]["seq"] == 2

    # Jan 6 before 14:30 UTC is not due; after 14:30 it is.
    now[0] = datetime(2025, 1, 6, 13, 0, tzinfo=timezone.utc)
    books.tick()
    assert books.list()[0]["seq"] == 2
    now[0] = datetime(2025, 1, 6, 15, 0, tzinfo=timezone.utc)
    books.tick()
    assert books.list()[0]["seq"] == 3

    # Restart preserves the daily pacing marker for the same local day.
    restarted = Books(state.parent / "published", state, plans, clock=lambda: now[0])
    restarted.tick()
    assert restarted.list()[0]["seq"] == 3
    now[0] = datetime(2025, 1, 7, 15, 0, tzinfo=timezone.utc)
    restarted.tick()
    final = restarted.list()[0]
    assert final["seq"] == 4 and final["state"] == "stopped"
    assert restarted.detail(account_id)["state"] == "stopped"
    assert len(restarted.detail(account_id)["nav_history"]) == 4


def test_multi_account_independent_ledgers_and_fault_isolation(tmp_path):
    books, state, _plans, key, pin = _setup(tmp_path)
    first = _start(
        books, key, pin, "a1", name="first", symbols=["A"], initial_cash=10000
    )
    second = _start(
        books, key, pin, "a2", name="second", symbols=["B"], initial_cash=20000
    )
    assert first["ok"] and second["ok"]
    assert first["account_id"] != second["account_id"]
    books.tick()
    d1 = books.detail(first["account_id"])
    d2 = books.detail(second["account_id"])
    assert list(d1["positions"]) == ["A"] and list(d2["positions"]) == ["B"]
    assert d1["cash"] != d2["cash"]
    ledgers = {
        p.parent.name: p
        for p in (state / "accounts").glob("*/*.sqlite")
        if p.name != "tasks.sqlite"
    }
    assert set(ledgers) == {first["account_id"], second["account_id"]}

    # Corrupt the first account ledger: ticks and list stay isolated.
    ledgers[first["account_id"]].write_bytes(b"corrupt ledger")
    books.tick()
    summaries = {row["account_id"]: row for row in books.list()}
    assert set(summaries) == {first["account_id"], second["account_id"]}
    assert summaries[second["account_id"]]["seq"] == 2
    assert summaries[first["account_id"]]["state"] == "error"
    assert all(set(row) == SUMMARY_KEYS for row in summaries.values())
    books.tick()
    assert books.detail(second["account_id"])["seq"] == 3
