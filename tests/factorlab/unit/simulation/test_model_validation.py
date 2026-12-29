"""Validation and serialisation counterexample tests for the L5 model layer."""
from __future__ import annotations

import pytest

from factorlab.simulation.errors import SimulationError
from factorlab.simulation.model import (
    KernelState,
    PendingSettlement,
    PositionState,
    SimulationConfig,
    canonical_json,
    compute_nav,
    config_from_payload,
    initial_state,
    state_from_dict,
    state_to_dict,
    validate_event,
    validate_kernel_state,
    validate_target,
    validate_targets,
)


def _expect_error(expected_code, func, *args, **kwargs):
    with pytest.raises(SimulationError) as excinfo:
        func(*args, **kwargs)
    assert excinfo.value.code == expected_code


def test_config_defaults_overrides_roundtrip_and_lot_lookup():
    minimal = config_from_payload({"initial_cash": 1000})
    assert minimal.initial_cash == pytest.approx(1000.0)
    assert minimal.fee_bps == 0.0
    assert minimal.slippage_bps == 0.0
    assert minimal.benchmark is None
    assert minimal.symbols is None
    assert minimal.lot_size == 1
    assert minimal.lot_sizes == ()
    assert minimal.periods_per_year == 252.0
    assert minimal.risk_free_per_period == 0.0
    assert minimal.liquidate_on_stop is False
    assert minimal.lot_for("A") == 1

    cfg = config_from_payload(
        {
            "initial_cash": 1000,
            "fee_bps": 10,
            "slippage_bps": 5,
            "benchmark": "DEMO",
            "symbols": ["A", "A", "B"],
            "start": "2026-01-01",
            "end_excl": "2026-02-01",
            "frequency": "1d",
            "lot_size": 2,
            "lot_sizes": {"A": 10, "B": 5},
            "periods_per_year": 252.0,
            "risk_free_per_period": 0.01,
            "liquidate_on_stop": True,
            "strategy": "ignored-unknown-key",
        }
    )
    assert cfg.symbols == ("A", "B")
    assert cfg.lot_for("A") == 10
    assert cfg.lot_for("B") == 5
    assert cfg.lot_for("C") == 2
    assert SimulationConfig.from_dict(cfg.to_dict()) == cfg
    assert "strategy" not in cfg.to_dict()


def test_config_validation_rejects_bad_payloads():
    cases = [
        (None, "INVALID_PAYLOAD"),
        ("not-a-mapping", "INVALID_PAYLOAD"),
        ({}, "INVALID_PAYLOAD"),
        ({"initial_cash": True}, "INVALID_PAYLOAD"),
        ({"initial_cash": "1000"}, "INVALID_PAYLOAD"),
        ({"initial_cash": float("nan")}, "INVALID_PAYLOAD"),
        ({"initial_cash": 0}, "INVALID_PAYLOAD"),
        ({"initial_cash": -1}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "fee_bps": -1}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "fee_bps": float("inf")}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "slippage_bps": True}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "benchmark": 123}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "benchmark": ""}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "symbols": "AB"}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "symbols": [1]}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "symbols": [""]}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "start": 20260101}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "end_excl": ""}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "frequency": 1}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "lot_size": 0}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "lot_size": True}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "lot_size": 1.5}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "lot_sizes": "bad"}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "lot_sizes": {"A": 0}}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "lot_sizes": {"": 5}}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "periods_per_year": 0}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "periods_per_year": float("nan")}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "risk_free_per_period": "x"}, "INVALID_PAYLOAD"),
        ({"initial_cash": 1000, "liquidate_on_stop": 1}, "INVALID_PAYLOAD"),
    ]
    for payload, code in cases:
        _expect_error(code, config_from_payload, payload)


def test_target_validation_and_sorting():
    normalized = validate_target(
        {"at": "2026-01-02", "weights": {"A": 0.5, "B": -0.0}, "target_id": "t1"}
    )
    assert normalized == {
        "at": "2026-01-02",
        "weights": {"A": 0.5, "B": 0.0},
        "target_id": "t1",
    }
    other = validate_target({"at": "2026-01-01", "weights": {}})
    targets = validate_targets([normalized, other])
    assert [item["at"] for item in targets] == ["2026-01-01", "2026-01-02"]
    _expect_error("DUPLICATE_TARGET_AT", validate_targets, [other, other])

    bad = [
        ("not-a-mapping", "INVALID_TARGET"),
        ({"weights": {}}, "INVALID_TARGET"),
        ({"at": "", "weights": {}}, "INVALID_TARGET"),
        ({"at": "T"}, "INVALID_TARGET"),
        ({"at": "T", "weights": "bad"}, "INVALID_TARGET"),
        ({"at": "T", "weights": {"": 0.1}}, "INVALID_TARGET"),
        ({"at": "T", "weights": {"A": -0.1}}, "INVALID_TARGET"),
        ({"at": "T", "weights": {"A": True}}, "INVALID_TARGET"),
        ({"at": "T", "weights": {"A": float("nan")}}, "INVALID_TARGET"),
        ({"at": "T", "weights": {"A": 0.6, "B": 0.5}}, "INVALID_TARGET"),
        ({"at": "T", "weights": {"A": 0.5}, "target_id": 123}, "INVALID_TARGET"),
        ({"at": "T", "weights": {"A": 0.5}, "target_id": ""}, "INVALID_TARGET"),
    ]
    for target, code in bad:
        _expect_error(code, validate_target, target)
    _expect_error("INVALID_REQUEST", validate_targets, "not-a-list", code="INVALID_REQUEST")


def test_event_normalisation_covers_optional_fields():
    normalized = validate_event(
        {
            "at": "2026-01-02T21:00:00Z",
            "event_id": "evt-1",
            "prices": {"A": 10},
            "benchmark": 100,
            "halted": {"A": True, "B": False},
            "limit_up": {"A": 11, "B": True},
            "limit_down": {"A": 9, "B": False},
            "max_quantity": {"A": 5},
            "sellable": {"A": 2},
            "dividends": {"A": 1},
            "splits": {"A": 2},
            "delistings": {
                "A": 80,
                "B": {"cash_per_share": 0},
                "C": {"pending": True},
                "D": {"pending_per_share": 10},
                "E": {"pending": False, "pending_per_share": 5},
            },
            "settlements": {"A": 3},
            "unknown_extra": "kept-by-ledger-not-by-normalizer",
        }
    )
    assert normalized["at"] == "2026-01-02T21:00:00Z"
    assert normalized["event_id"] == "evt-1"
    assert normalized["prices"] == {"A": 10.0}
    assert normalized["benchmark"] == 100.0
    assert normalized["halted"] == ["A"]
    assert normalized["limit_up"] == {"A": 11.0, "B": True}
    assert normalized["limit_down"] == {"A": 9.0, "B": False}
    assert normalized["max_quantity"] == {"A": 5.0}
    assert normalized["sellable"] == {"A": 2.0}
    assert normalized["dividends"] == {"A": 1.0}
    assert normalized["splits"] == {"A": 2.0}
    assert normalized["settlements"] == {"A": 3.0}
    assert normalized["delistings"] == {
        "A": {"mode": "settled", "cash_per_share": 80.0},
        "B": {"mode": "settled", "cash_per_share": 0.0},
        "C": {"mode": "pending", "pending_per_share": None},
        "D": {"mode": "pending", "pending_per_share": 10.0},
        "E": {"mode": "pending", "pending_per_share": 5.0},
    }
    assert "unknown_extra" not in normalized

    minimal = validate_event({"at": "T", "prices": {}})
    assert minimal["benchmark"] is None
    assert minimal["halted"] == []
    assert minimal["delistings"] == {}
    assert minimal["splits"] == {}


def test_event_validation_rejects_bad_fields():
    base = {"at": "T", "prices": {"A": 10.0}}
    cases = [
        ("not-a-mapping", "INVALID_EVENT"),
        ({"prices": {"A": 10}}, "INVALID_EVENT"),
        ({"at": "", "prices": {"A": 10}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {"A": 10}, "event_id": ""}, "INVALID_EVENT"),
        ({"at": "T"}, "INVALID_EVENT"),
        ({"at": "T", "prices": "bad"}, "INVALID_EVENT"),
        ({"at": "T", "prices": {"": 10}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {"A": 0}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {"A": -1}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {"A": True}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {"A": float("nan")}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "benchmark": 0}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "benchmark": "x"}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "halted": 123}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "halted": {"A": "yes"}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "halted": [""]}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "limit_up": "x"}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "limit_up": {"A": 0}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "limit_down": {"A": -1}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "max_quantity": {"A": -1}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "sellable": {"A": True}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "dividends": {"A": -1}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "splits": {"A": 0}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "settlements": {"A": -1}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "delistings": "bad"}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "delistings": {"A": True}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "delistings": {"A": {"mode": "settled"}}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "delistings": {"A": {"pending": "yes"}}}, "INVALID_EVENT"),
        (
            {"at": "T", "prices": {}, "delistings": {"A": {"pending": True, "cash_per_share": 1}}},
            "INVALID_EVENT",
        ),
        (
            {"at": "T", "prices": {}, "delistings": {"A": {"cash_per_share": 1, "pending_per_share": 2}}},
            "INVALID_EVENT",
        ),
        ({"at": "T", "prices": {}, "delistings": {"A": {}}}, "INVALID_EVENT"),
        ({"at": "T", "prices": {}, "delistings": {"A": -1}}, "INVALID_EVENT"),
        (
            {"at": "T", "prices": {}, "delistings": {"A": {"pending_per_share": -1}}},
            "INVALID_EVENT",
        ),
    ]
    for event, code in cases:
        _expect_error(code, validate_event, event)
    assert validate_event(base)["at"] == "T"


def test_state_roundtrip_with_positions_pending_and_snapshot_math():
    config = config_from_payload(
        {
            "initial_cash": 1000,
            "symbols": ["A"],
            "lot_sizes": {"A": 10},
            "liquidate_on_stop": True,
        }
    )
    fresh = initial_state(config)
    validate_kernel_state(fresh)
    assert fresh.last_nav == pytest.approx(1000.0)
    assert state_from_dict(state_to_dict(fresh)).cash == pytest.approx(1000.0)

    state = KernelState(
        cash=100.0,
        positions={"A": PositionState(2.0, 10.0, "T", False)},
        pending={"C": PendingSettlement("C", 1.0, None, None, 5.0, "T")},
        pending_targets=[{"at": "T2", "weights": {"A": 0.5}, "target_id": "tg"}],
        delisted={"D"},
        seq=3,
        last_event_at="T",
        last_nav=125.0,
    )
    validate_kernel_state(state)
    assert compute_nav(state) == pytest.approx((125.0, 20.0, 5.0))
    roundtrip = state_from_dict(state_to_dict(state))
    assert roundtrip.cash == pytest.approx(100.0)
    assert roundtrip.positions["A"].quantity == pytest.approx(2.0)
    assert roundtrip.pending["C"].value() == pytest.approx(5.0)
    assert roundtrip.pending["C"].amount is None
    assert roundtrip.pending_targets == state.pending_targets
    assert roundtrip.delisted == {"D"}
    assert roundtrip.seq == 3
    validate_kernel_state(roundtrip)

    assert PendingSettlement("X", 2.0, 3.0, 7.0, None, "T").value() == pytest.approx(7.0)
    assert PendingSettlement("X", 2.0, None, None, 3.0, "T").value() == pytest.approx(6.0)
    assert PendingSettlement("X", 2.0, None, None, None, "T").value() == 0.0
    zero_pending = KernelState(
        cash=100.0,
        positions={},
        pending={"X": PendingSettlement("X", 2.0, None, None, None, "T")},
        pending_targets=[],
        delisted=set(),
        seq=1,
        last_event_at="T",
        last_nav=100.0,
    )
    validate_kernel_state(zero_pending)
    assert compute_nav(zero_pending) == pytest.approx((100.0, 0.0, 0.0))


def test_state_from_dict_and_invariants_reject_corruption():
    good = state_to_dict(initial_state(config_from_payload({"initial_cash": 1000})))
    bad_payloads = []
    bad_payloads.append("not-a-mapping")
    for key in ("cash", "positions", "pending", "pending_targets", "delisted", "seq"):
        copied = dict(good)
        copied.pop(key)
        bad_payloads.append(copied)
    for mutate in [
        lambda d: d.update(cash=-1),
        lambda d: d.update(cash=True),
        lambda d: d.update(seq=-1),
        lambda d: d.update(seq=True),
        lambda d: d.update(last_event_at=123),
        lambda d: d.update(last_nav=0),
        lambda d: d.update(last_nav="x"),
        lambda d: d.update(pending_targets="x"),
        lambda d: d.update(pending_targets=[{"at": "T", "weights": {"A": 2}}]),
        lambda d: d.update(delisted="x"),
        lambda d: d.update(delisted=[""]),
        lambda d: d.update(positions={"A": {"quantity": 0, "last_price": 10, "last_price_at": "T"}}),
        lambda d: d.update(
            positions={"A": {"quantity": 1, "last_price": 10, "last_price_at": "T", "stale": 1}}
        ),
        lambda d: d.update(
            positions={"A": {"quantity": 1, "last_price": 0, "last_price_at": "T"}}
        ),
        lambda d: d.update(
            pending={
                "A": {
                    "sid": "A",
                    "quantity": 1,
                    "amount_per_share": None,
                    "amount": None,
                    "last_price": 10,
                    "detected_at": "T",
                },
                "B": {
                    "sid": "C",
                    "quantity": 1,
                    "amount_per_share": None,
                    "amount": None,
                    "last_price": 10,
                    "detected_at": "T",
                },
            }
        ),
        lambda d: d.update(
            pending={
                "A": {
                    "sid": "A",
                    "quantity": 0,
                    "amount_per_share": None,
                    "amount": None,
                    "last_price": 10,
                    "detected_at": "T",
                }
            }
        ),
        lambda d: d.update(
            pending={
                "A": {
                    "sid": "A",
                    "quantity": 1,
                    "amount_per_share": None,
                    "amount": -1,
                    "last_price": 10,
                    "detected_at": "T",
                }
            }
        ),
    ]:
        copied = {key: (dict(value) if isinstance(value, dict) else list(value) if isinstance(value, list) else value) for key, value in good.items()}
        mutate(copied)
        bad_payloads.append(copied)
    for payload in bad_payloads:
        _expect_error("INVALID_STATE", state_from_dict, payload)

    base = initial_state(config_from_payload({"initial_cash": 1000}))
    invalid_states = [
        KernelState(-1.0, {}, {}, [], set(), 0, None, 1000.0),
        KernelState(0.0, {"A": PositionState(0.0, 10.0, "T")}, {}, [], set(), 0, None, 0.0),
        KernelState(0.0, {"A": PositionState(1.0, 0.0, "T")}, {}, [], set(), 0, None, 0.0),
        KernelState(100.0, {"A": PositionState(1.0, 10.0, "T")}, {}, [], set(), 0, None, 120.0),
        KernelState(100.0, {}, {"A": PendingSettlement("A", 0.0, None, None, 10.0, "T")}, [], set(), 0, None, 100.0),
        KernelState(100.0, {}, {"A": PendingSettlement("A", 1.0, None, -1.0, 10.0, "T")}, [], set(), 0, None, 100.0),
        KernelState(100.0, {"A": PositionState(1.0, 10.0, "T")}, {"A": PendingSettlement("A", 1.0, None, 10.0, 10.0, "T")}, [], set(), 0, None, 210.0),
        KernelState(100.0, {}, {}, [], set(), 0, None, None),
        KernelState(100.0, {}, {}, [], set(), 0, None, 0.0),
    ]
    for state in invalid_states:
        _expect_error("INVALID_STATE", validate_kernel_state, state)
    validate_kernel_state(base)
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})
