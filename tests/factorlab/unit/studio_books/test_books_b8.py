"""B8 independent constant oracle: target timing, fees, slippage and two-book reconciliation."""

from __future__ import annotations

from pathlib import Path

import pytest

from factorlab.io.artifacts import Table, describe, publish
from factorlab.six.books import Books

EVENT1_AT = "2025-01-02T14:30:00.000000Z"
EVENT2_AT = "2025-01-03T14:30:00.000000Z"
TARGET_AT = "2025-01-02T14:00:00.000000Z"
TARGET_ID = "t-materialize"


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
        events=[
            {"at": EVENT1_AT, "prices": {"X": 100.0}, "benchmark": 100.0},
            {"at": EVENT2_AT, "prices": {"X": 110.0}, "benchmark": 110.0},
        ],
        targets=[
            {"at": TARGET_AT, "target_id": TARGET_ID, "weights": {"X": 0.5}},
        ],
        refs={},
    )
    plans = {key: (pin, plan)}
    books = Books(root, tmp_path / "private", plans)
    return books, plans, key, pin


def _payload(key: str, pin: str, **overrides):
    base = dict(
        name="A",
        mode="replay",
        strategy=key,
        strategy_sha=pin,
        initial_cash=1000,
        symbols=["X"],
        start="2025-01-01",
        end_excl="2025-01-04",
        frequency="1d",
        benchmark="X",
        fee_bps=20,
        slippage_bps=100,
    )
    base.update(overrides)
    return base


def test_constant_oracle_fee_slippage_target_timing_and_zero_cost_book(tmp_path):
    books, _plans, key, pin = _setup(tmp_path)
    costly = books.command("start", _payload(key, pin, name="A"), "start-A")
    zero = books.command(
        "start",
        _payload(key, pin, name="B", fee_bps=0, slippage_bps=0),
        "start-B",
    )
    assert costly["ok"] and zero["ok"]
    assert (costly["revision"], zero["revision"]) == (1, 1)
    id_a, id_b = costly["account_id"], zero["account_id"]

    # Before any event there is no fill and no position.
    before = books.detail(id_a)
    assert (
        before["fills"] == [] and before["orders"] == [] and before["positions"] == {}
    )
    assert before["cash"] == 1000.0 and before["nav"] == 1000.0

    books.tick()
    a1 = books.detail(id_a)
    b1 = books.detail(id_b)
    assert a1["seq"] == 1 and a1["revision"] == 3  # submit_target + process_event
    assert a1["cash"] == pytest.approx(493.99, abs=1e-9)
    assert a1["nav"] == pytest.approx(993.99, abs=1e-9)
    assert a1["total_return"] == pytest.approx(-0.00601, abs=1e-9)
    assert a1["positions"]["X"]["quantity"] == 5.0
    assert a1["positions"]["X"]["last_price"] == 100.0
    assert len(a1["fills"]) == 1
    fill = a1["fills"][0]
    assert fill["at"] == EVENT1_AT
    assert fill["target_at"] == TARGET_AT
    assert fill["target_at"] < fill["at"]
    assert fill["target_id"] == TARGET_ID
    assert (fill["sid"], fill["side"]) == ("X", "buy")
    assert fill["quantity"] == 5.0
    assert fill["price"] == 100.0
    assert fill["fill_price"] == pytest.approx(101.0, abs=1e-9)
    assert fill["notional"] == pytest.approx(505.0, abs=1e-9)
    assert fill["fee"] == pytest.approx(1.01, abs=1e-9)
    assert fill["slippage"] == pytest.approx(5.0, abs=1e-9)
    assert len(a1["orders"]) == 1
    order = a1["orders"][0]
    assert order["at"] == fill["at"] == EVENT1_AT
    assert order["target_at"] == TARGET_AT and order["target_id"] == TARGET_ID
    assert order["status"] == "filled" and order["quantity"] == 5.0
    assert len(a1["nav_history"]) == 1
    assert a1["nav_history"][0]["at"] == EVENT1_AT
    assert a1["nav_history"][0]["nav"] == pytest.approx(993.99, abs=1e-9)
    assert a1["nav_history"][0]["benchmark"] == 100.0

    assert b1["seq"] == 1 and b1["revision"] == 3
    assert b1["cash"] == pytest.approx(500.0, abs=1e-9)
    assert b1["nav"] == pytest.approx(1000.0, abs=1e-9)
    bfill = b1["fills"][0]
    assert bfill["fill_price"] == 100.0
    assert bfill["notional"] == pytest.approx(500.0, abs=1e-9)
    assert bfill["fee"] == 0.0 and bfill["slippage"] == 0.0

    books.tick()
    a2 = books.detail(id_a)
    b2 = books.detail(id_b)
    assert a2["state"] == "stopped" and a2["seq"] == 2
    assert a2["revision"] == 5  # process_event + auto-stop command
    assert a2["cash"] == pytest.approx(493.99, abs=1e-9)
    assert a2["nav"] == pytest.approx(1043.99, abs=1e-9)
    assert a2["total_return"] == pytest.approx(0.04399, abs=1e-9)
    assert len(a2["fills"]) == 1  # second event has no new target/trade
    assert len(a2["orders"]) == 1
    assert len(a2["nav_history"]) == 2
    assert a2["nav_history"][1]["at"] == EVENT2_AT
    assert a2["nav_history"][1]["nav"] == pytest.approx(1043.99, abs=1e-9)
    assert a2["nav_history"][1]["benchmark"] == 110.0

    assert b2["state"] == "stopped" and b2["revision"] == 5
    assert b2["cash"] == pytest.approx(500.0, abs=1e-9)
    assert b2["nav"] == pytest.approx(1050.0, abs=1e-9)
    assert b2["total_return"] == pytest.approx(0.05, abs=1e-9)
    assert b2["nav_history"][1]["nav"] == pytest.approx(1050.0, abs=1e-9)

    # Summary list matches detail constants and configured effective fees.
    summaries = {row["account_id"]: row for row in books.list()}
    cfg_a, cfg_b = summaries[id_a]["config"], summaries[id_b]["config"]
    assert (cfg_a["fee_bps"], cfg_a["slippage_bps"]) == (20, 100)
    assert (cfg_b["fee_bps"], cfg_b["slippage_bps"]) == (0, 0)
    assert summaries[id_a]["nav"] == pytest.approx(1043.99, abs=1e-9)
    assert summaries[id_b]["nav"] == pytest.approx(1050.0, abs=1e-9)
    assert cfg_a["timezone"] == "UTC" and cfg_b["timezone"] == "UTC"
