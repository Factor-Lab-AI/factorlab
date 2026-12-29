"""L4 replay request construction and injected replay-callback validation."""
from __future__ import annotations

import json
import math

import pytest

from factorlab.strategy._util import digest
from factorlab.strategy.decisions import Decision
from factorlab.strategy.errors import StrategyError
from factorlab.strategy.folds import FoldSlices
from factorlab.strategy.replay import ReplayConfig, build_replay_request, evaluate_replay
from tests.factorlab.unit.strategy.helpers import K0, K1, K2, O0, O1, O2, S0, S1, T0, T1, T2

BAR_COLUMNS = ("sid", "bar_end", "open_at", "open_available_at", "available_at", "open", "close", "volume")
MEMBERSHIP_COLUMNS = ("sid", "start", "end_excl", "available_at")


def _bar(sid, bar_end, open_at, available_at, open_, close, open_available_at=None):
    return {
        "sid": sid,
        "bar_end": bar_end,
        "open_at": open_at,
        "open_available_at": open_at if open_available_at is None else open_available_at,
        "available_at": available_at,
        "open": open_,
        "close": close,
        "volume": 1000,
    }


def _bars():
    return [
        _bar("A", T0, O0, K0, 100.0, 101.0),
        _bar("B", T0, O0, K0, 50.0, 51.0),
        _bar("A", T1, O1, K1, 102.0, 103.0),
        _bar("B", T1, O1, K1, 52.0, 53.0),
        _bar("A", T2, O2, K2, 104.0, 105.0),
        _bar("B", T2, O2, K2, 54.0, 55.0),
    ]


def _members():
    return [
        {"sid": sid, "start": "2024-01-01T00:00:00.000000Z", "end_excl": None, "available_at": "2024-01-01T00:00:00.000000Z"}
        for sid in ("A", "B")
    ]


def _slices(bars=None, *, membership=True, columns=None):
    rows = {"bars": tuple(bars if bars is not None else _bars())}
    cols = {"bars": columns or BAR_COLUMNS}
    if membership:
        rows["membership"] = tuple(_members())
        cols["membership"] = MEMBERSHIP_COLUMNS
    return FoldSlices(
        fold="f0",
        purpose="search",
        start="2024-01-02T00:00:00.000000Z",
        end_excl="2024-01-05T00:00:00.000000Z",
        as_of="2024-01-05T00:00:00.000000Z",
        rows=rows,
        columns=cols,
        manifests={},
    )


def _decision(at, weights):
    return Decision(
        decision_id=f"dec_{at}",
        fold="f0",
        purpose="search",
        at=at,
        weights=dict(weights),
        reason="test",
        earliest_execution_at=None,
    )


def _decisions():
    return [_decision(S0, {"A": 0.6, "B": 0.4}), _decision(S1, {"A": 1.0})]


def test_build_replay_request_has_frozen_shape_order_and_open_prices():
    request = build_replay_request(
        _decisions()[::-1],
        _slices(),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(initial_cash=1000.0, fee_bps=5.0, slippage_bps=2.0, benchmark="equal_weight"),
        config_sha256="cfg1",
        strategy_version="S@1",
    )
    assert set(request) == {"request_id", "initial_cash", "fee_bps", "slippage_bps", "benchmark", "events", "targets"}
    assert request["request_id"].startswith("req_")
    assert (request["initial_cash"], request["fee_bps"], request["slippage_bps"], request["benchmark"]) == (
        1000.0,
        5.0,
        2.0,
        "equal_weight",
    )
    assert json.loads(json.dumps(request, allow_nan=False)) == request
    events = request["events"]
    assert [event["at"] for event in events] == [O0, O1, O2]
    assert events[0]["prices"] == {"A": 100.0, "B": 50.0}
    assert events[1]["prices"] == {"A": 102.0, "B": 52.0}
    assert events[2]["prices"] == {"A": 104.0, "B": 54.0}
    assert all("splits" not in event for event in events)
    # Equal-weight benchmark only uses closes already visible at each open (no same-day close lookahead).
    assert events[0]["benchmark"] == pytest.approx(1.0, abs=1e-12)
    assert events[1]["benchmark"] == pytest.approx(1.0, abs=1e-12)
    expected = 1.0 + (((103.0 / 101.0 - 1.0) + (53.0 / 51.0 - 1.0)) / 2.0)
    assert events[2]["benchmark"] == pytest.approx(expected, abs=1e-12)
    assert request["targets"] == [
        {"at": S0, "target_id": f"dec_{S0}", "weights": {"A": 0.6, "B": 0.4}},
        {"at": S1, "target_id": f"dec_{S1}", "weights": {"A": 1.0}},
    ]
    assert [target["target_id"] for target in request["targets"]] == [d.decision_id for d in _decisions()]
    again = build_replay_request(
        _decisions(),
        _slices(),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(initial_cash=1000.0, fee_bps=5.0, slippage_bps=2.0, benchmark="equal_weight"),
        config_sha256="cfg1",
        strategy_version="S@1",
    )
    assert again == request
    changed = build_replay_request(
        _decisions(),
        _slices(),
        candidate_id="c2",
        fold="f0",
        purpose="search",
        config=ReplayConfig(initial_cash=1000.0, fee_bps=5.0, slippage_bps=2.0, benchmark="equal_weight"),
        config_sha256="cfg1",
        strategy_version="S@1",
    )
    assert changed["request_id"] != request["request_id"]


def test_events_skip_missing_prices_and_keep_events():
    bars = _bars()
    bars[2] = dict(bars[2], open=None)  # A missing open at O1
    request = build_replay_request(
        _decisions(),
        _slices(bars),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(),
    )
    assert [event["at"] for event in request["events"]] == [O0, O1, O2]
    assert request["events"][1]["prices"] == {"B": 52.0}


def test_event_time_is_configurable_and_falls_back_to_bar_end():
    bars = []
    for sid, base in (("A", 100.0), ("B", 50.0)):
        for i, (end, available) in enumerate(((T0, K0), (T1, K1), (T2, K2))):
            bars.append(_bar(sid, end, O0, available, base + i * 2.0, base + i * 2.0 + 1.0))
    columns = ("sid", "bar_end", "available_at", "open", "close", "volume")
    fallback = build_replay_request(
        _decisions(),
        _slices(bars, columns=columns),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(),
    )
    assert [event["at"] for event in fallback["events"]] == [T0, T1, T2]
    configured = build_replay_request(
        _decisions(),
        _slices(_bars()),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(event_time_col="bar_end"),
    )
    assert [event["at"] for event in configured["events"]] == [T0, T1, T2]
    with pytest.raises(StrategyError) as info:
        build_replay_request(
            _decisions(),
            _slices(_bars()),
            candidate_id="c1",
            fold="f0",
            purpose="search",
            config=ReplayConfig(event_time_col="missing_col"),
        )
    assert info.value.code == "COLUMN_MISSING"


def test_events_accept_optional_splits_and_explicit_benchmark_nav():
    config = ReplayConfig(
        benchmark_nav={O0: 1.0, O1: 1.05, O2: 1.02},
        splits_by_at={O1: {"A": 2.0}},
    )
    request = build_replay_request(_decisions(), _slices(), candidate_id="c1", fold="f0", purpose="search", config=config)
    events = request["events"]
    assert [event["benchmark"] for event in events] == [1.0, 1.05, 1.02]
    assert events[1]["splits"] == {"A": 2.0}
    assert "splits" not in events[0] and "splits" not in events[2]
    with pytest.raises(StrategyError) as info:
        build_replay_request(
            _decisions(),
            _slices(),
            candidate_id="c1",
            fold="f0",
            purpose="search",
            config=ReplayConfig(splits_by_at={O1: {"A": 0.0}}),
        )
    assert info.value.code == "INVALID_CONFIG"
    with pytest.raises(StrategyError) as info:
        build_replay_request(
            _decisions(),
            _slices(),
            candidate_id="c1",
            fold="f0",
            purpose="search",
            config=ReplayConfig(benchmark_nav={O0: 1.0, O1: 1.1}),
        )
    assert info.value.code == "INVALID_CONFIG"


def test_build_replay_request_validates_config_and_targets():
    slices = _slices()
    for config in (
        ReplayConfig(initial_cash=0.0),
        ReplayConfig(fee_bps=-1.0),
        ReplayConfig(slippage_bps=math.nan),
        ReplayConfig(benchmark=""),
    ):
        with pytest.raises(StrategyError) as info:
            build_replay_request(_decisions(), slices, candidate_id="c1", fold="f0", purpose="search", config=config)
        assert info.value.code == "INVALID_CONFIG"
    with pytest.raises(StrategyError) as info:
        build_replay_request(
            [_decision(S0, {"A": 1.0}), _decision(S0, {"A": 0.5})],
            slices,
            candidate_id="c1",
            fold="f0",
            purpose="search",
            config=ReplayConfig(),
        )
    assert info.value.code == "KEY_AMBIGUOUS"
    with pytest.raises(StrategyError) as info:
        build_replay_request(
            [_decision(S0, {"A": 1.2})],
            slices,
            candidate_id="c1",
            fold="f0",
            purpose="search",
            config=ReplayConfig(),
        )
    assert info.value.code == "INVALID_WEIGHTS"


def _request():
    return build_replay_request(
        _decisions(),
        _slices(),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(),
        config_sha256="cfg1",
    )


def _report(request, **overrides):
    report = {
        "request_id": request["request_id"],
        "request_sha256": digest(request),
        "total_return": 0.05,
        "max_drawdown": -0.02,
        "sharpe": None,
        "excess_return": 0.01,
        "nav": [{"at": O0, "nav": 1.0}, {"at": O2, "nav": 1.05}],
        "fills": [{"sid": "A", "quantity": 1.0, "price": 100.0}],
    }
    report.update(overrides)
    return report


def test_evaluate_replay_sends_request_and_accepts_valid_report_with_nullable_metrics():
    request = _request()
    seen = {}

    def replay(payload):
        seen["payload"] = payload
        return _report(payload)

    report = evaluate_replay(replay, request)
    assert seen["payload"] == request
    assert report["total_return"] == 0.05 and report["sharpe"] is None
    assert report["fills"] == [{"sid": "A", "quantity": 1.0, "price": 100.0}]
    all_null = _report(request, total_return=None, max_drawdown=None, sharpe=None, excess_return=None)
    assert evaluate_replay(lambda payload: all_null, request)["total_return"] is None


def test_evaluate_replay_rejects_mismatched_or_invalid_reports():
    request = _request()
    with pytest.raises(StrategyError) as info:
        evaluate_replay(lambda payload: _report(payload, request_id="req_other"), request)
    assert info.value.code == "REPLAY_MISMATCH"
    with pytest.raises(StrategyError) as info:
        evaluate_replay(lambda payload: _report(payload, request_sha256="0" * 64), request)
    assert info.value.code == "REPLAY_MISMATCH"
    unbound = _report(request)
    del unbound["request_id"]
    del unbound["request_sha256"]
    with pytest.raises(StrategyError) as info:
        evaluate_replay(lambda payload: unbound, request)
    assert info.value.code == "REPLAY_INVALID"
    null_id = _report(request, request_id=None)
    del null_id["request_sha256"]
    with pytest.raises(StrategyError) as info:
        evaluate_replay(lambda payload: null_id, request)
    assert info.value.code == "REPLAY_MISMATCH"
    bad_reports = [
        {k: v for k, v in _report(request).items() if k != "max_drawdown"},
        _report(request, total_return=math.nan),
        _report(request, sharpe=math.inf),
        _report(request, total_return="0.1"),
        _report(request, nav="bad"),
        _report(request, fills={}),
        "not-a-dict",
    ]
    for bad in bad_reports:
        with pytest.raises(StrategyError) as info:
            evaluate_replay(lambda payload, bad=bad: bad, request)
        assert info.value.code == "REPLAY_INVALID"


def test_evaluate_replay_accepts_report_bound_by_request_id_or_digest_only():
    request = _request()
    by_id = _report(request)
    del by_id["request_sha256"]
    assert evaluate_replay(lambda payload: by_id, request)["request_id"] == request["request_id"]
    by_digest = _report(request)
    del by_digest["request_id"]
    assert evaluate_replay(lambda payload: by_digest, request)["request_sha256"] == digest(request)


def test_targets_require_non_empty_decision_id():
    missing = Decision(
        decision_id="",
        fold="f0",
        purpose="search",
        at=S0,
        weights={"A": 1.0},
        reason="test",
        earliest_execution_at=None,
    )
    with pytest.raises(StrategyError) as info:
        build_replay_request([missing], _slices(), candidate_id="c1", fold="f0", purpose="search", config=ReplayConfig())
    assert info.value.code == "INVALID_REQUEST"


def test_evaluate_replay_wraps_callback_errors_without_leaking_details():
    request = _request()

    def broken(payload):
        raise RuntimeError("/secret/path failed")

    with pytest.raises(StrategyError) as info:
        evaluate_replay(broken, request)
    assert info.value.code == "REPLAY_ERROR"
    assert info.value.context["request_id"] == request["request_id"]
    assert "/secret/path" not in str(info.value)


def test_events_reject_splits_for_unknown_event_time_inside_window_only():
    with pytest.raises(StrategyError) as info:
        build_replay_request(
            _decisions(),
            _slices(),
            candidate_id="c1",
            fold="f0",
            purpose="search",
            config=ReplayConfig(splits_by_at={"2024-01-03T15:00:00.000000Z": {"A": 2.0}}),
        )
    assert info.value.code == "INVALID_CONFIG"


def test_events_ignore_splits_outside_the_current_window():
    config = ReplayConfig(
        splits_by_at={
            O1: {"A": 2.0},
            "2024-01-05T14:30:00.000000Z": {"B": 3.0},  # later fold, outside [start, end_excl)
            "2024-01-05T00:00:00.000000Z": {"B": 4.0},  # exactly end_excl, next window
        }
    )
    request = build_replay_request(_decisions(), _slices(), candidate_id="c1", fold="f0", purpose="search", config=config)
    assert request["events"][1]["splits"] == {"A": 2.0}
    assert all("splits" not in request["events"][i] for i in (0, 2))


def test_execution_open_price_uses_first_declared_version_not_later_correction():
    bars = _bars()
    original = bars[2]
    corrected = dict(
        original,
        open=51.0,
        close=52.0,
        available_at=K2,
    )
    # Put the later correction first to prove version selection uses available_at, not input order.
    mixed = [corrected] + list(bars)
    request = build_replay_request(
        _decisions(),
        _slices(mixed),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(),
    )
    by_at = {event["at"]: event for event in request["events"]}
    assert by_at[O1]["prices"]["A"] == 102.0
    assert by_at[O2]["prices"]["A"] == 104.0


def test_empty_first_open_is_kept_even_when_later_revision_backfills_price():
    bars = _bars()
    original = dict(bars[2], open=None)
    corrected = dict(bars[2], open=102.0, available_at=K2)
    # Later correction listed first; earliest available version has an empty open and must win.
    mixed = [corrected, original] + [row for index, row in enumerate(bars) if index != 2]
    request = build_replay_request(
        _decisions(),
        _slices(mixed),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(),
    )
    by_at = {event["at"]: event for event in request["events"]}
    assert "A" not in by_at[O1]["prices"]
    assert by_at[O1]["prices"] == {"B": 52.0}
    assert by_at[O0]["prices"]["A"] == 100.0
    assert by_at[O2]["prices"]["A"] == 104.0


def test_optional_open_available_at_must_not_be_after_open_at():
    bars = _bars()
    for row in bars:
        row["open_available_at"] = row["open_at"]
    columns = BAR_COLUMNS
    request = build_replay_request(
        _decisions(),
        _slices(bars, columns=columns),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(),
    )
    assert request["events"][1]["prices"]["A"] == 102.0
    late = [dict(row) for row in bars]
    for row in late:
        if row["sid"] == "A" and row["open_at"] == O1:
            row["open_available_at"] = "2024-01-03T14:30:00.000001Z"
    with pytest.raises(StrategyError) as info:
        build_replay_request(
            _decisions(),
            _slices(late, columns=columns),
            candidate_id="c1",
            fold="f0",
            purpose="search",
            config=ReplayConfig(),
        )
    assert info.value.code == "FUTURE_INPUT"


def test_missing_open_available_at_column_keeps_event_times_without_trades():
    bars = [{k: v for k, v in row.items() if k != "open_available_at"} for row in _bars()]
    columns = tuple(column for column in BAR_COLUMNS if column != "open_available_at")
    request = build_replay_request(
        _decisions(),
        _slices(bars, columns=columns),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(),
    )
    assert [event["at"] for event in request["events"]] == [O0, O1, O2]
    assert all(event["prices"] == {} for event in request["events"])
    assert [target["target_id"] for target in request["targets"]] == [f"dec_{S0}", f"dec_{S1}"]


def test_empty_open_available_at_keeps_event_time_without_trade():
    bars = _bars()
    for row in bars:
        if row["open_at"] == O1:
            row["open_available_at"] = None if row["sid"] == "A" else ""
    request = build_replay_request(
        _decisions(),
        _slices(bars),
        candidate_id="c1",
        fold="f0",
        purpose="search",
        config=ReplayConfig(),
    )
    by_at = {event["at"]: event for event in request["events"]}
    assert by_at[O0]["prices"] == {"A": 100.0, "B": 50.0}
    assert by_at[O1]["prices"] == {}
    assert by_at[O2]["prices"] == {"A": 104.0, "B": 54.0}


def test_only_late_open_quote_is_rejected_not_omitted():
    bars = _bars()
    for row in bars:
        row["open_available_at"] = (
            "2024-01-03T14:30:00.000001Z" if row["open_at"] == O1 else row["open_at"]
        )
    with pytest.raises(StrategyError) as info:
        build_replay_request(
            _decisions(),
            _slices(bars),
            candidate_id="c1",
            fold="f0",
            purpose="search",
            config=ReplayConfig(),
        )
    assert info.value.code == "FUTURE_INPUT"
