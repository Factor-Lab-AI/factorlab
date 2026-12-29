"""Unit tests for the L5 pure simulation kernel (independent hand-computed expectations)."""
from __future__ import annotations

import math

import pytest

from factorlab.simulation.kernel import add_target, step
from factorlab.simulation.model import config_from_payload, initial_state, validate_target


def _config(**overrides):
    payload = {
        "initial_cash": 1000.0,
        "fee_bps": 0.0,
        "slippage_bps": 0.0,
        "benchmark": None,
    }
    payload.update(overrides)
    return config_from_payload(payload)


def _target(at, weights, **extra):
    body = {"at": at, "weights": weights}
    body.update(extra)
    return validate_target(body)


def _run(config, events, targets=()):
    state = initial_state(config)
    for target in targets:
        state = add_target(state, target)
    outcomes = []
    for event in events:
        state, outcome = step(state, config, event)
        outcomes.append(outcome)
    return state, outcomes


T0 = "2026-01-02T21:00:00Z"
T1 = "2026-01-05T14:30:00Z"
T2 = "2026-01-06T14:30:00Z"
T3 = "2026-01-07T14:30:00Z"
T4 = "2026-01-08T14:30:00Z"
T5 = "2026-01-09T14:30:00Z"


def test_target_executes_only_on_market_event_strictly_later():
    config = _config()
    events = [
        {"at": T0, "prices": {"A": 100.0}},
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 110.0}},
    ]
    state, outs = _run(config, events, [_target(T0, {"A": 0.5})])
    assert outs[0]["fills"] == []
    assert outs[0]["orders"] == []
    assert outs[0]["nav"]["nav"] == pytest.approx(1000.0)
    assert outs[0]["target"] is None
    assert outs[1]["target"]["at"] == T0
    assert len(outs[1]["fills"]) == 1
    assert outs[1]["fills"][0]["sid"] == "A"
    assert outs[1]["fills"][0]["side"] == "buy"
    assert outs[1]["fills"][0]["quantity"] == pytest.approx(5.0)
    assert outs[1]["fills"][0]["fill_price"] == pytest.approx(100.0)
    assert outs[1]["nav"]["nav"] == pytest.approx(1000.0)
    assert outs[2]["nav"]["nav"] == pytest.approx(1050.0)
    assert state.cash == pytest.approx(500.0)
    assert state.positions["A"].quantity == pytest.approx(5.0)
    assert state.pending_targets == []


def test_fee_and_cash_reconciliation_qa_example():
    config = _config(fee_bps=20.0)
    events = [
        {"at": T0, "prices": {"A": 100.0}},
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 110.0}},
    ]
    state, outs = _run(config, events, [_target(T0, {"A": 0.5})])
    fill = outs[1]["fills"][0]
    assert fill["quantity"] == pytest.approx(5.0)
    assert fill["notional"] == pytest.approx(500.0)
    assert fill["fee"] == pytest.approx(1.0)
    assert fill["slippage"] == pytest.approx(0.0)
    assert state.cash == pytest.approx(499.0)
    assert outs[2]["nav"]["nav"] == pytest.approx(1049.0)
    trade_flow = [f for f in outs[1]["cash_flows"] if f["kind"] == "trade"]
    fee_flow = [f for f in outs[1]["cash_flows"] if f["kind"] == "fee"]
    assert len(trade_flow) == 1 and trade_flow[0]["amount"] == pytest.approx(-500.0)
    assert len(fee_flow) == 1 and fee_flow[0]["amount"] == pytest.approx(-1.0)
    all_flows = [f for o in outs for f in o["cash_flows"]]
    assert 1000.0 + sum(f["amount"] for f in all_flows) == pytest.approx(state.cash)


def test_slippage_applies_to_buy_and_sell_fill_price():
    config = _config(slippage_bps=100.0)
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 110.0}},
    ]
    # Buy at raw 100 with 1% slippage -> 101, cash 495, mark at raw 100 -> nav 995.
    state, outs = _run(config, events, [_target(T0, {"A": 0.5})])
    buy = outs[0]["fills"][0]
    assert buy["price"] == pytest.approx(100.0)
    assert buy["fill_price"] == pytest.approx(101.0)
    assert buy["fee"] == pytest.approx(0.0)
    assert buy["slippage"] == pytest.approx(5.0)
    assert state.cash == pytest.approx(495.0)
    assert outs[0]["nav"]["nav"] == pytest.approx(995.0)
    # Sell all at raw 110 with 1% slippage -> 108.9, proceeds 544.5.
    state2, outs2 = _run(
        config,
        events + [{"at": T3, "prices": {"A": 110.0}}],
        [_target(T0, {"A": 0.5}), _target(T2, {})],
    )
    sell = outs2[2]["fills"][0]
    assert sell["side"] == "sell"
    assert sell["price"] == pytest.approx(110.0)
    assert sell["fill_price"] == pytest.approx(108.9)
    assert sell["slippage"] == pytest.approx(5.5)
    assert state2.cash == pytest.approx(495.0 + 544.5)
    assert state2.positions == {}


def test_cash_constraint_scales_buy_to_affordable_and_reports_partial():
    config = _config(fee_bps=100.0)
    state, outs = _run(
        config,
        [{"at": T1, "prices": {"A": 100.0}}],
        [_target(T0, {"A": 1.0})],
    )
    order = outs[0]["orders"][0]
    fill = outs[0]["fills"][0]
    # Desired 10 shares costs 1010 > 1000; maximum affordable is 9 shares (909).
    assert order["requested_quantity"] == pytest.approx(10.0)
    assert order["quantity"] == pytest.approx(10.0)
    assert order["filled_quantity"] == pytest.approx(9.0)
    assert order["cancelled_quantity"] == pytest.approx(1.0)
    assert order["status"] == "partial"
    assert order["reason"] == "INSUFFICIENT_CASH"
    assert fill["quantity"] == pytest.approx(9.0)
    assert fill["fee"] == pytest.approx(9.0)
    assert state.cash == pytest.approx(91.0)
    assert state.positions["A"].quantity == pytest.approx(9.0)


def test_reject_buy_when_cash_cannot_afford_one_lot():
    config = _config(fee_bps=100.0)
    state, outs = _run(
        config,
        [{"at": T1, "prices": {"A": 1000.0}}],
        [_target(T0, {"A": 1.0})],
    )
    order = outs[0]["orders"][0]
    assert order["status"] == "rejected"
    assert order["reason"] == "INSUFFICIENT_CASH"
    assert order["filled_quantity"] == pytest.approx(0.0)
    assert outs[0]["fills"] == []
    assert state.cash == pytest.approx(1000.0)
    assert state.positions == {}


def test_lot_size_rounds_down_buy_and_rejects_below_lot():
    config = _config(initial_cash=100000.0, lot_size=100)
    state, outs = _run(
        config,
        [{"at": T1, "prices": {"A": 333.0}}],
        [_target(T0, {"A": 0.5})],
    )
    order = outs[0]["orders"][0]
    fill = outs[0]["fills"][0]
    # target 50000 / 333 = 150.15015 shares -> floor to 100-share lot.
    assert order["requested_quantity"] == pytest.approx(50000.0 / 333.0)
    assert order["quantity"] == pytest.approx(100.0)
    assert fill["quantity"] == pytest.approx(100.0)
    assert state.positions["A"].quantity == pytest.approx(100.0)
    assert state.cash == pytest.approx(100000.0 - 100.0 * 333.0)

    config_small = _config(lot_size=100)
    state_small, outs_small = _run(
        config_small,
        [{"at": T1, "prices": {"A": 100.0}}],
        [_target(T0, {"A": 0.5})],
    )
    rejected = outs_small[0]["orders"][0]
    assert rejected["status"] == "rejected"
    assert rejected["reason"] == "BELOW_LOT"
    assert rejected["quantity"] == pytest.approx(0.0)
    assert outs_small[0]["fills"] == []
    assert state_small.cash == pytest.approx(1000.0)


def test_full_portfolio_target_sells_omitted_holding():
    config = _config(lot_size=100, initial_cash=100000.0)
    events = [
        {"at": T1, "prices": {"A": 100.0, "B": 100.0}},
        {"at": T2, "prices": {"A": 100.0, "B": 100.0}},
    ]
    # 0.3*100000=30000 -> 300 A; 0.2*100000=20000 -> 200 B; cash 50000.
    targets = [_target(T0, {"A": 0.3, "B": 0.2}), _target(T1, {"A": 0.5})]
    state, outs = _run(config, events, targets)
    first_orders = sorted(outs[0]["orders"], key=lambda o: o["sid"])
    assert first_orders[0]["sid"] == "A" and first_orders[0]["filled_quantity"] == pytest.approx(300.0)
    assert first_orders[1]["sid"] == "B" and first_orders[1]["filled_quantity"] == pytest.approx(200.0)
    second = outs[1]
    sell_orders = [o for o in second["orders"] if o["side"] == "sell"]
    buy_orders = [o for o in second["orders"] if o["side"] == "buy"]
    assert [o["sid"] for o in sell_orders] == ["B"]
    assert sell_orders[0]["filled_quantity"] == pytest.approx(200.0)
    assert [o["sid"] for o in buy_orders] == ["A"]
    assert buy_orders[0]["filled_quantity"] == pytest.approx(200.0)
    assert "B" not in state.positions
    assert state.positions["A"].quantity == pytest.approx(500.0)
    assert state.cash == pytest.approx(50000.0)


def test_full_exit_closes_odd_lot_quantity_after_split():
    config = _config(lot_size=2)
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 80.0}, "splits": {"A": 1.25}},
    ]
    # Target 0.5*1000/100=5 shares, floored to lot 2 -> 4 shares (cash 600).
    # Split 1.25 turns 4 shares into 5 (odd lot); a zero target must close all 5.
    state, outs = _run(
        config,
        events,
        [_target(T0, {"A": 0.5}), _target(T1, {})],
    )
    assert outs[0]["fills"][0]["quantity"] == pytest.approx(4.0)
    sell_order = outs[1]["orders"][0]
    assert sell_order["side"] == "sell"
    assert sell_order["status"] == "filled"
    assert sell_order["filled_quantity"] == pytest.approx(5.0)
    assert outs[1]["fills"][0]["quantity"] == pytest.approx(5.0)
    assert state.positions == {}
    assert state.cash == pytest.approx(600.0 + 5.0 * 80.0)


def test_sellable_quantity_caps_partial_sell_then_retry_sells_remainder():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 110.0}, "sellable": {"A": 2.0}},
        {"at": T3, "prices": {"A": 110.0}},
    ]
    targets = [
        _target(T0, {"A": 0.5}),
        _target(T1, {}),
        _target(T2, {}),
    ]
    state, outs = _run(config, events, targets)
    sell1 = outs[1]
    order = [o for o in sell1["orders"] if o["side"] == "sell"][0]
    assert order["status"] == "partial"
    assert order["reason"] == "SELLABLE_QTY"
    assert order["filled_quantity"] == pytest.approx(2.0)
    assert order["cancelled_quantity"] == pytest.approx(3.0)
    assert sell1["fills"][0]["quantity"] == pytest.approx(2.0)
    assert sell1["nav"]["nav"] == pytest.approx(500.0 + 220.0 + 3.0 * 110.0)
    assert sell1["positions"]["A"]["quantity"] == pytest.approx(3.0)
    sell2 = outs[2]
    assert sell2["fills"][0]["quantity"] == pytest.approx(3.0)
    assert state.positions == {}
    assert state.cash == pytest.approx(500.0 + 220.0 + 330.0)


def test_sellable_zero_rejects_and_never_sells_unheld_position():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 110.0}, "sellable": {"A": 0.0}},
    ]
    state, outs = _run(
        config,
        events,
        [_target(T0, {"A": 0.5}), _target(T1, {})],
    )
    order = outs[1]["orders"][0]
    assert order["status"] == "rejected"
    assert order["reason"] == "SELLABLE_QTY"
    assert outs[1]["fills"] == []
    assert state.positions["A"].quantity == pytest.approx(5.0)


def test_liquidity_cap_partial_fill_cancels_remainder():
    config = _config()
    events = [{"at": T1, "prices": {"A": 100.0}, "max_quantity": {"A": 3.0}}]
    state, outs = _run(config, events, [_target(T0, {"A": 0.5})])
    order = outs[0]["orders"][0]
    assert order["status"] == "partial"
    assert order["reason"] == "LIQUIDITY"
    assert order["filled_quantity"] == pytest.approx(3.0)
    assert order["cancelled_quantity"] == pytest.approx(2.0)
    assert state.cash == pytest.approx(700.0)
    assert state.positions["A"].quantity == pytest.approx(3.0)

    state2, outs2 = _run(
        config,
        [{"at": T1, "prices": {"A": 100.0}, "max_quantity": {"A": 0.0}}],
        [_target(T0, {"A": 0.5})],
    )
    rejected = outs2[0]["orders"][0]
    assert rejected["status"] == "rejected"
    assert rejected["reason"] == "NO_LIQUIDITY"
    assert state2.cash == pytest.approx(1000.0)


def test_halted_limit_up_and_limit_down_reject_orders():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 110.0}, "halted": ["A"]},
        {"at": T3, "prices": {"B": 50.0}, "limit_up": {"B": 50.0}},
        {"at": T4, "prices": {"A": 90.0}, "limit_down": {"A": 90.0}},
    ]
    targets = [
        _target(T0, {"A": 0.5}),
        _target(T1, {}),
        _target(T2, {"B": 0.5}),
        _target(T3, {}),
    ]
    state, outs = _run(config, events, targets)
    halted = outs[1]["orders"][0]
    assert halted["status"] == "rejected"
    assert halted["reason"] == "HALTED"
    assert outs[1]["fills"] == []
    assert state.positions["A"].quantity == pytest.approx(5.0)

    third_orders = {o["sid"]: o for o in outs[2]["orders"]}
    assert third_orders["A"]["reason"] == "MISSING_PRICE"
    limit_up = third_orders["B"]
    assert limit_up["status"] == "rejected"
    assert limit_up["reason"] == "LIMIT_UP"
    assert "B" not in state.positions

    limit_down = [o for o in outs[3]["orders"] if o["sid"] == "A"][0]
    assert limit_down["status"] == "rejected"
    assert limit_down["reason"] == "LIMIT_DOWN"
    assert state.positions["A"].quantity == pytest.approx(5.0)


def test_missing_price_keeps_stale_valuation_and_rejects_trade():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {}},
    ]
    state, outs = _run(
        config,
        events,
        [_target(T0, {"A": 0.5}), _target(T1, {})],
    )
    nav2 = outs[1]["nav"]
    assert nav2["stale"] == ["A"]
    assert nav2["nav"] == pytest.approx(500.0 + 5.0 * 100.0)
    pos = outs[1]["positions"]["A"]
    assert pos["quantity"] == pytest.approx(5.0)
    assert pos["last_price"] == pytest.approx(100.0)
    assert pos["last_price_at"] == T1
    assert pos["stale"] is True
    assert pos["market_value"] == pytest.approx(500.0)
    order = outs[1]["orders"][0]
    assert order["status"] == "rejected"
    assert order["reason"] == "MISSING_PRICE"
    assert outs[1]["fills"] == []
    assert state.positions["A"].quantity == pytest.approx(5.0)

    state_unheld, outs_unheld = _run(
        config,
        [{"at": T1, "prices": {"A": 100.0}}],
        [_target(T0, {"B": 0.5})],
    )
    rejected = outs_unheld[0]["orders"][0]
    assert rejected["sid"] == "B"
    assert rejected["status"] == "rejected"
    assert rejected["reason"] == "MISSING_PRICE"
    assert state_unheld.cash == pytest.approx(1000.0)


def test_dividend_paid_on_ex_date_holdings_before_trade():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 100.0}, "dividends": {"A": 2.0}},
    ]
    state, outs = _run(
        config,
        events,
        [_target(T0, {"A": 0.5}), _target(T1, {})],
    )
    # Dividend credited on 5 shares before selling on ex-date; seller keeps the dividend.
    div_flow = [f for f in outs[1]["cash_flows"] if f["kind"] == "dividend"]
    assert len(div_flow) == 1
    assert div_flow[0]["amount"] == pytest.approx(10.0)
    assert outs[1]["nav"]["cash"] == pytest.approx(500.0 + 10.0 + 500.0)
    assert state.cash == pytest.approx(1010.0)
    assert state.positions == {}


def test_split_multiplies_quantity_and_marks_post_split_price():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 55.0}, "splits": {"A": 2.0}},
    ]
    state, outs = _run(config, events, [_target(T0, {"A": 0.5})])
    actions = outs[1]["corporate_actions"]
    assert actions[0]["kind"] == "split"
    assert actions[0]["sid"] == "A"
    assert actions[0]["quantity_before"] == pytest.approx(5.0)
    assert actions[0]["quantity_after"] == pytest.approx(10.0)
    assert state.positions["A"].quantity == pytest.approx(10.0)
    assert state.cash == pytest.approx(500.0)
    assert outs[1]["nav"]["nav"] == pytest.approx(500.0 + 10.0 * 55.0)
    assert outs[1]["fills"] == []


def test_delisting_settled_credits_cash_and_closes_position():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {}, "delistings": {"A": 80.0}},
        {"at": T3, "prices": {"A": 50.0}},
    ]
    targets = [_target(T0, {"A": 0.5}), _target(T2, {"A": 0.5})]
    state, outs = _run(config, events, targets)
    action = outs[1]["corporate_actions"][0]
    assert action["kind"] == "delisting_settlement"
    assert action["quantity"] == pytest.approx(5.0)
    assert action["amount"] == pytest.approx(400.0)
    flows = [f for f in outs[1]["cash_flows"] if f["kind"] == "delisting"]
    assert len(flows) == 1 and flows[0]["amount"] == pytest.approx(400.0)
    assert state.cash == pytest.approx(900.0)
    assert state.positions == {}
    assert outs[1]["nav"]["nav"] == pytest.approx(900.0)
    # Delisted symbol can never be traded again even if a later price arrives.
    rejected = outs[2]["orders"][0]
    assert rejected["status"] == "rejected"
    assert rejected["reason"] == "DELISTED"
    assert state.positions == {}


def test_delisting_pending_tracked_and_later_settled():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 110.0}, "delistings": {"A": {"pending": True, "pending_per_share": 100.0}}},
        {"at": T3, "prices": {}, "settlements": {"A": 520.0}},
    ]
    state_before_settle, before_outs = _run(config, events[:2], [_target(T0, {"A": 0.5})])
    pending = before_outs[1]["pending_settlement"]["A"]
    assert pending["quantity"] == pytest.approx(5.0)
    assert pending["amount"] == pytest.approx(500.0)
    assert pending["estimated"] is False
    assert before_outs[1]["nav"]["pending_value"] == pytest.approx(500.0)
    assert before_outs[1]["nav"]["unresolved_pending"] is False
    assert before_outs[1]["nav"]["cash"] == pytest.approx(500.0)
    assert before_outs[1]["positions"] == {}
    assert "A" in state_before_settle.pending
    assert state_before_settle.positions == {}

    state, outs = _run(config, events, [_target(T0, {"A": 0.5})])
    settled = outs[2]["cash_flows"]
    assert settled[0]["kind"] == "settlement"
    assert settled[0]["amount"] == pytest.approx(520.0)
    assert state.pending == {}
    assert state.cash == pytest.approx(1020.0)
    assert outs[2]["nav"]["nav"] == pytest.approx(1020.0)
    assert outs[2]["nav"]["unresolved_pending"] is False


def test_unresolved_delisting_uses_last_price_estimate_and_flags_unresolved():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {"A": 120.0}, "delistings": {"A": {"pending": True}}},
    ]
    state, outs = _run(config, events, [_target(T0, {"A": 0.5})])
    pending = outs[1]["pending_settlement"]["A"]
    assert pending["amount"] is None
    assert pending["estimated"] is True
    assert pending["value"] == pytest.approx(5.0 * 120.0)
    assert outs[1]["nav"]["pending_value"] == pytest.approx(600.0)
    assert outs[1]["nav"]["unresolved_pending"] is True
    assert state.cash == pytest.approx(500.0)
    assert state.positions == {}


def test_multiple_due_targets_use_latest_and_record_superseded():
    config = _config()
    events = [{"at": T3, "prices": {"A": 100.0}}]
    targets = [
        _target(T0, {"A": 1.0}, target_id="t-early"),
        _target(T1, {"A": 0.5}, target_id="t-late"),
    ]
    state, outs = _run(config, events, targets)
    out = outs[0]
    assert out["target"]["target_id"] == "t-late"
    assert [t["target_id"] for t in out["superseded_targets"]] == ["t-early"]
    assert len(out["fills"]) == 1
    assert out["fills"][0]["quantity"] == pytest.approx(5.0)
    assert out["fills"][0]["target_id"] == "t-late"
    assert state.cash == pytest.approx(500.0)


def test_unexecuted_future_target_stays_pending():
    config = _config()
    events = [{"at": T1, "prices": {"A": 100.0}}]
    state, outs = _run(config, events, [_target(T5, {"A": 1.0})])
    assert outs[0]["fills"] == []
    assert outs[0]["target"] is None
    assert len(state.pending_targets) == 1
    assert state.pending_targets[0]["at"] == T5
    assert state.cash == pytest.approx(1000.0)


def test_benchmark_recorded_with_missing_values():
    config = _config(benchmark="DEMO")
    events = [
        {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
        {"at": T2, "prices": {"A": 100.0}, "benchmark": None},
    ]
    _, outs = _run(config, events)
    assert outs[0]["benchmark"] == {"seq": 1, "at": T1, "value": 100.0}
    assert outs[1]["benchmark"] == {"seq": 2, "at": T2, "value": None}
    assert outs[0]["nav"]["nav"] == pytest.approx(1000.0)


def test_nav_series_does_not_change_when_no_targets():
    config = _config(benchmark="DEMO")
    events = [
        {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
        {"at": T2, "prices": {"A": 120.0}, "benchmark": 110.0},
    ]
    state, outs = _run(config, events)
    assert [o["nav"]["nav"] for o in outs] == pytest.approx([1000.0, 1000.0])
    assert [o["nav"]["cash"] for o in outs] == pytest.approx([1000.0, 1000.0])
    assert state.seq == 2
    assert state.last_event_at == T2
    assert math.isclose(state.cash, 1000.0, rel_tol=0, abs_tol=1e-9)


def test_symbols_restriction_ignores_disallowed_target_and_uses_per_sid_lot_sizes():
    config = _config(initial_cash=10000.0, symbols=["A"], lot_sizes={"A": 10})
    state, outs = _run(
        config,
        [{"at": T1, "prices": {"A": 100.0, "B": 50.0}}],
        [_target(T0, {"A": 0.5, "B": 0.5})],
    )
    out = outs[0]
    assert {"code": "TARGET_SYMBOL_NOT_ALLOWED", "sid": "B"} in out["reasons"]
    assert [order["sid"] for order in out["orders"]] == ["A"]
    assert len(out["fills"]) == 1
    assert out["fills"][0]["sid"] == "A"
    assert out["fills"][0]["quantity"] == pytest.approx(50.0)
    assert state.cash == pytest.approx(5000.0)
    assert "A" in state.positions and "B" not in state.positions


def test_split_without_new_price_preserves_value_and_marks_stale():
    config = _config()
    events = [
        {"at": T1, "prices": {"A": 100.0}},
        {"at": T2, "prices": {}, "splits": {"A": 2.0}},
    ]
    state, outs = _run(config, events, [_target(T0, {"A": 0.5})])
    pos = outs[1]["positions"]["A"]
    assert pos["quantity"] == pytest.approx(10.0)
    assert pos["last_price"] == pytest.approx(50.0)
    assert pos["stale"] is True
    assert outs[1]["nav"]["stale"] == ["A"]
    assert outs[1]["nav"]["nav"] == pytest.approx(1000.0)
    assert state.positions["A"].quantity == pytest.approx(10.0)
    assert state.positions["A"].last_price == pytest.approx(50.0)
