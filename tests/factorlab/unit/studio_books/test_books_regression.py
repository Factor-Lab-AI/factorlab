"""Owner regression counterexamples: whitelist, fees, account permissions and XNYS daily days."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from factorlab.io.artifacts import Table, describe, publish
from factorlab.six.books import Books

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
    {"at": "2025-01-05T21:00:00.000000Z", "target_id": "t2", "weights": {"A": 1.0}},
]
START_KEYS = {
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


def _setup(tmp_path: Path, *, clock=None, spec_extra=None):
    root = tmp_path / "published"
    root.mkdir(parents=True)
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
    if spec_extra:
        plan.update(spec_extra)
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


def _account_dirs(state: Path) -> list[Path]:
    return list((state / "accounts").glob("*"))


def test_start_whitelist_rejects_extra_and_permission_keys(tmp_path):
    books, state, _plans, key, pin = _setup(tmp_path)
    for extra_key in (
        "account",
        "account_id",
        "expected_revision",
        "permissions",
        "live",
        "future",
        "broker",
        "currency",
        "unknown",
    ):
        receipt = books.command(
            "start", _payload(key, pin, **{extra_key: True}), f"extra-{extra_key}"
        )
        assert receipt == {"ok": False, "error": "INVALID_PAYLOAD"}, extra_key
    assert books.list() == [] and _account_dirs(state) == []
    allowed = _payload(key, pin, timezone="UTC")
    assert set(allowed) == START_KEYS
    assert books.command("start", allowed, "allowed")["ok"] is True


def test_control_payload_whitelist_rejects_extra_permission_keys(tmp_path):
    books, state, _plans, key, pin = _setup(tmp_path)
    receipt = books.command("start", _payload(key, pin), "open")
    account_id = receipt["account_id"]
    current = books.list()[0]
    payload = {"account_id": account_id, "expected_revision": current["revision"]}
    for extra_key in ("account", "permissions", "live", "fee_bps", "extra"):
        tried = {**payload, extra_key: "x"}
        reply = books.command("pause", tried, f"ctl-{extra_key}")
        assert reply == {"ok": False, "error": "INVALID_PAYLOAD"}, extra_key
    assert books.list()[0]["state"] == "running"
    assert books.command("pause", payload, "pause-clean")["ok"] is True


def test_negative_or_invalid_fees_rejected_without_side_effects(tmp_path):
    books, state, _plans, key, pin = _setup(tmp_path)
    for field in ("fee_bps", "slippage_bps"):
        for index, bad in enumerate((-0.1, -3, True, "5", None, [1])):
            receipt = books.command(
                "start", _payload(key, pin, **{field: bad}), f"bad-{field}-{index}"
            )
            assert receipt == {"ok": False, "error": "INVALID_PAYLOAD"}, (field, bad)
    assert books.command("start", _payload(key, pin, fee_bps=10**400), "huge-fee") == {
        "ok": False,
        "error": "INVALID_PAYLOAD",
    }
    assert books.list() == [] and _account_dirs(state) == []


def test_fee_bps_and_slippage_override_really_affect_fills_and_summary(tmp_path):
    books, _state, _plans, key, pin = _setup(tmp_path)
    zero = books.command(
        "start",
        _payload(
            key, pin, fee_bps=0, slippage_bps=0, symbols=["A"], initial_cash=10000
        ),
        "zero",
    )
    costly = books.command(
        "start",
        _payload(
            key, pin, fee_bps=100, slippage_bps=100, symbols=["A"], initial_cash=10000
        ),
        "costly",
    )
    assert zero["ok"] and costly["ok"]
    configs = {row["account_id"]: row["config"] for row in books.list()}
    assert configs[zero["account_id"]]["fee_bps"] == 0
    assert configs[costly["account_id"]]["fee_bps"] == 100
    assert configs[costly["account_id"]]["slippage_bps"] == 100

    books.tick()
    d0 = books.detail(zero["account_id"])
    dc = books.detail(costly["account_id"])
    f0, fc = d0["fills"][0], dc["fills"][0]
    assert f0["fee"] == 0.0 and f0["slippage"] == 0.0
    assert f0["fill_price"] == pytest.approx(100.0)
    assert fc["fill_price"] == pytest.approx(101.0)
    assert fc["fee"] == pytest.approx(fc["notional"] * 100 / 10000)
    assert fc["fee"] == pytest.approx(40 * 101.0 * 0.01)
    assert d0["cash"] == pytest.approx(10000 - 40 * 100.0)
    assert dc["cash"] == pytest.approx(10000 - 40 * 101.0 - 40 * 101.0 * 0.01)
    assert d0["nav"] == pytest.approx(10000.0)
    assert dc["nav"] == pytest.approx(10000 - 40 * 101.0 * 0.01 - 40)
    assert d0["nav"] > dc["nav"]


def test_omitted_fees_use_plan_defaults_in_config_and_ledger(tmp_path):
    books, _state, _plans, key, pin = _setup(tmp_path)
    payload = _payload(key, pin, symbols=["A"], initial_cash=10000)
    payload.pop("fee_bps")
    payload.pop("slippage_bps")
    receipt = books.command("start", payload, "defaults")
    assert receipt["ok"] is True
    config = books.list()[0]["config"]
    assert config["fee_bps"] == 3.0 and config["slippage_bps"] == 2.0
    books.tick()
    fill = books.detail(receipt["account_id"])["fills"][0]
    assert fill["fee"] == pytest.approx(fill["notional"] * 3 / 10000)
    assert fill["fill_price"] == pytest.approx(fill["price"] * 1.0002)


def test_timezone_validation_and_plan_timezone_fallback(tmp_path):
    books, _state, _plans, key, pin = _setup(tmp_path)
    for index, bad in enumerate(("Mars/Olympus", 123, "")):
        reply = books.command(
            "start", _payload(key, pin, timezone=bad), f"tz-bad-{index}"
        )
        assert reply == {"ok": False, "error": "INVALID_PLAN"}, bad
    assert books.list() == []

    explicit = books.command(
        "start", _payload(key, pin, timezone="America/New_York"), "tz-explicit"
    )
    assert (
        explicit["ok"] and books.list()[0]["config"]["timezone"] == "America/New_York"
    )

    root2 = tmp_path / "with-spec-tz"
    other, _state2, _plans2, key2, pin2 = _setup(
        root2, spec_extra={"timezone": "America/New_York"}
    )
    reply = other.command("start", _payload(key2, pin2), "tz-spec")
    assert reply["ok"] is True
    assert other.list()[0]["config"]["fee_bps"] == 30
    assert other.list()[0]["config"]["timezone"] == "America/New_York"
    assert books.list()[0]["config"]["timezone"] == "America/New_York"


def test_daily_blocks_weekend_and_xnys_holiday_then_advances_on_session(tmp_path):
    # 2025-01-04 is Saturday; event 2025-01-02 is due but must not advance.
    weekend_now = [datetime(2025, 1, 4, 15, 0, tzinfo=timezone.utc)]
    books, state, plans, key, pin = _setup(
        tmp_path / "weekend", clock=lambda: weekend_now[0]
    )
    receipt = books.command("start", _payload(key, pin, mode="daily"), "daily-weekend")
    assert receipt["ok"] is True
    account_id = receipt["account_id"]
    books.tick()
    assert books.list()[0]["seq"] == 0
    # Monday 2025-01-06 is an XNYS session; one sample advances, then quota blocks.
    weekend_now[0] = datetime(2025, 1, 6, 15, 0, tzinfo=timezone.utc)
    books.tick()
    assert books.list()[0]["seq"] == 1
    books.tick()
    assert books.list()[0]["seq"] == 1
    assert books.detail(account_id)["seq"] == 1
    assert books.detail(account_id)["state"] == "running"

    # 2025-01-20 is MLK holiday: due events must not advance on the closed day.
    holiday_now = [datetime(2025, 1, 20, 15, 0, tzinfo=timezone.utc)]
    holiday, _state2, _plans2, key2, pin2 = _setup(
        tmp_path / "holiday", clock=lambda: holiday_now[0]
    )
    receipt2 = holiday.command(
        "start", _payload(key2, pin2, mode="daily"), "daily-holiday"
    )
    assert receipt2["ok"] is True
    holiday.tick()
    assert holiday.list()[0]["seq"] == 0
    # Tuesday 2025-01-21 is an XNYS session.
    holiday_now[0] = datetime(2025, 1, 21, 15, 0, tzinfo=timezone.utc)
    holiday.tick()
    assert holiday.list()[0]["seq"] == 1

    # DST local-date check: Sunday 2025-03-09 in New York is not a session;
    # Monday 2025-03-10 in New York is.
    dst_now = [datetime(2025, 3, 9, 7, 0, tzinfo=timezone.utc)]
    dst, _state3, _plans3, key3, pin3 = _setup(
        tmp_path / "dst", clock=lambda: dst_now[0]
    )
    assert dst.command(
        "start",
        _payload(key3, pin3, mode="daily", timezone="America/New_York"),
        "daily-dst",
    )["ok"]
    dst.tick()
    assert dst.list()[0]["seq"] == 0
    dst_now[0] = datetime(2025, 3, 10, 4, 0, tzinfo=timezone.utc)
    dst.tick()
    assert dst.list()[0]["seq"] == 1
