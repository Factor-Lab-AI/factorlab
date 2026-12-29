"""Unit tests for factorlab.simulation.replay and report/metrics mapping."""
from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

import pytest

from factorlab.simulation import replay
from factorlab.simulation.account import SimulationAccount
from factorlab.simulation.errors import SimulationError

T0 = "2026-01-02T21:00:00Z"
T1 = "2026-01-05T14:30:00Z"
T2 = "2026-01-06T14:30:00Z"
T3 = "2026-01-07T14:30:00Z"


def _request(**overrides):
    body = {
        "request_id": "req-1",
        "initial_cash": 1000.0,
        "fee_bps": 0.0,
        "slippage_bps": 0.0,
        "benchmark": "DEMO",
        "events": [
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0},
        ],
        "targets": [],
    }
    body.update(overrides)
    return body


def _assert_json_safe(report):
    text = json.dumps(report, allow_nan=False)
    assert "NaN" not in text
    assert "Infinity" not in text
    return text


def test_report_metrics_qa_example_nav_100_110_99_and_benchmark():
    request = _request(
        initial_cash=100.0,
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0},
            {"at": T3, "prices": {"A": 99.0}, "benchmark": 101.0},
        ],
        targets=[{"at": T0, "weights": {"A": 1.0}}],
    )
    report = replay(request)
    _assert_json_safe(report)
    for key in ("total_return", "max_drawdown", "sharpe", "excess_return", "nav", "fills"):
        assert key in report
    assert [row["nav"] for row in report["nav"]] == pytest.approx([100.0, 110.0, 99.0])
    assert report["total_return"] == pytest.approx(-0.01)
    assert report["max_drawdown"] == pytest.approx(0.10)
    assert report["benchmark_return"] == pytest.approx(0.01)
    assert report["excess_return"] == pytest.approx(-0.02)
    # nav series [100, 100, 110, 99] -> returns [0, 0.1, -0.1]: mean 0, sample std 0.1.
    assert report["sharpe"] == pytest.approx(0.0, abs=1e-12)
    assert report["metrics_reasons"] == {}
    assert len(report["fills"]) == 1
    fill = report["fills"][0]
    assert fill["sid"] == "A"
    assert fill["side"] == "buy"
    assert fill["quantity"] == pytest.approx(1.0)
    assert fill["seq"] == 1
    assert fill["target_at"] == T0
    assert report["final_nav"] == pytest.approx(99.0)
    assert report["cash"] == pytest.approx(0.0)
    assert report["positions"]["A"]["quantity"] == pytest.approx(1.0)
    assert report["positions"]["A"]["market_value"] == pytest.approx(99.0)
    assert report["request_id"] == "req-1"
    assert report["config"]["fee_bps"] == pytest.approx(0.0)
    assert report["config"]["slippage_bps"] == pytest.approx(0.0)
    assert report["config"]["benchmark"] == "DEMO"
    assert report["config"]["initial_cash"] == pytest.approx(100.0)
    assert report["unexecuted_targets"] == []
    assert report["reasons"] == []

    x = [102.0 / 100.0 - 1.0, 101.0 / 102.0 - 1.0]
    y = [110.0 / 100.0 - 1.0, 99.0 / 110.0 - 1.0]
    mx = sum(x) / len(x)
    my = sum(y) / len(y)
    beta = sum((a - mx) * (b - my) for a, b in zip(x, y)) / sum((a - mx) ** 2 for a in x)
    expected_alpha = my - beta * mx
    assert report["alpha"] == pytest.approx(expected_alpha, abs=1e-12)


def test_signal_executes_only_on_strictly_later_event_in_replay():
    request = _request(
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T3, "prices": {"A": 110.0}, "benchmark": 100.0},
        ],
        targets=[{"at": T1, "weights": {"A": 0.5}}],
    )
    report = replay(request)
    assert len(report["fills"]) == 1
    assert report["fills"][0]["seq"] == 2
    assert report["fills"][0]["at"] == T2
    assert report["fills"][0]["target_at"] == T1
    assert report["nav"][0]["seq"] == 1
    assert report["nav"][0]["positions"] == {}
    assert report["nav"][1]["nav"] == pytest.approx(1000.0)
    assert report["nav"][2]["nav"] == pytest.approx(1050.0)


def test_zero_variance_sharpe_and_insufficient_sample_return_none_with_reason():
    flat = _request(
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 100.0}, "benchmark": 101.0},
            {"at": T3, "prices": {"A": 100.0}, "benchmark": 102.0},
        ],
        targets=[],
    )
    report = replay(flat)
    _assert_json_safe(report)
    assert report["total_return"] == pytest.approx(0.0)
    assert report["max_drawdown"] == pytest.approx(0.0)
    assert report["sharpe"] is None
    assert report["metrics_reasons"]["sharpe"] == "ZERO_VARIANCE"
    assert report["excess_return"] == pytest.approx(-0.02)
    assert report["nav"][-1]["stale"] == []

    one_event = _request(
        events=[{"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0}],
        targets=[],
    )
    report_one = replay(one_event)
    _assert_json_safe(report_one)
    assert report_one["sharpe"] is None
    assert report_one["metrics_reasons"]["sharpe"] == "INSUFFICIENT_OBSERVATIONS"
    assert report_one["total_return"] == pytest.approx(0.0)
    assert report_one["excess_return"] == pytest.approx(0.0)
    assert report_one["alpha"] is None
    assert report_one["metrics_reasons"]["alpha"] == "INSUFFICIENT_OBSERVATIONS"


def test_missing_benchmark_keeps_own_metrics_and_blanks_relative_metrics():
    request = _request(
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 110.0}, "benchmark": None},
            {"at": T3, "prices": {"A": 99.0}, "benchmark": 101.0},
        ],
        targets=[{"at": T0, "weights": {"A": 1.0}}],
    )
    report = replay(request)
    _assert_json_safe(report)
    assert report["total_return"] == pytest.approx(-0.01)
    assert report["max_drawdown"] == pytest.approx(0.10)
    assert report["benchmark_return"] is None
    assert report["excess_return"] is None
    assert report["alpha"] is None
    assert report["metrics_reasons"]["excess_return"] == "BENCHMARK_MISSING"
    assert report["metrics_reasons"]["benchmark_return"] == "BENCHMARK_MISSING"
    assert report["metrics_reasons"]["alpha"] == "BENCHMARK_MISSING"
    assert report["benchmark"] == "DEMO"


def test_empty_events_report_is_well_formed():
    request = _request(events=[], targets=[])
    report = replay(request)
    _assert_json_safe(report)
    assert report["total_return"] == pytest.approx(0.0)
    assert report["max_drawdown"] == pytest.approx(0.0)
    assert report["sharpe"] is None
    assert report["excess_return"] is None
    assert report["nav"] == []
    assert report["fills"] == []
    assert report["final_nav"] == pytest.approx(1000.0)
    assert report["cash"] == pytest.approx(1000.0)
    assert report["metrics_reasons"]["sharpe"] == "INSUFFICIENT_OBSERVATIONS"
    assert report["metrics_reasons"]["excess_return"] == "BENCHMARK_MISSING"


def test_unresolved_pending_delisting_keeps_replay_and_flags_reason():
    request = _request(
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 120.0}, "delistings": {"A": {"pending": True}}, "benchmark": 102.0},
        ],
        targets=[{"at": T0, "weights": {"A": 0.5}}],
    )
    report = replay(request)
    _assert_json_safe(report)
    assert len(report["nav"]) == 2
    assert report["nav"][-1]["unresolved_pending"] is True
    assert report["nav"][-1]["pending_value"] == pytest.approx(5.0 * 120.0)
    assert report["pending_settlement"]["A"]["estimated"] is True
    assert report["pending_settlement"]["A"]["value"] == pytest.approx(600.0)
    assert report["total_return"] is not None
    assert {"code": "PENDING_SETTLEMENT_UNRESOLVED", "sid": "A"} in report["reasons"]
    assert report["final_nav"] == pytest.approx(500.0 + 600.0)


def test_replay_is_deterministic_idempotent_and_does_not_mutate_request():
    request = _request(
        fee_bps=20.0,
        slippage_bps=10.0,
        events=[
            {"at": T1, "prices": {"A": 100.0, "B": 50.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 110.0, "B": 55.0}, "benchmark": 102.0},
            {"at": T3, "prices": {"A": 105.0, "B": 52.0}, "dividends": {"A": 1.0}, "benchmark": 101.0},
        ],
        targets=[
            {"at": T0, "weights": {"A": 0.5, "B": 0.25}, "target_id": "t0"},
            {"at": T1, "weights": {"A": 0.25}, "target_id": "t1"},
            {"at": T2, "weights": {}, "target_id": "t2"},
        ],
    )
    snapshot = copy.deepcopy(request)
    first = replay(request)
    second = replay(request)
    assert first == second
    assert request == snapshot
    _assert_json_safe(first)


def test_historical_replay_matches_rolling_account_ledger(tmp_path):
    request = _request(
        initial_cash=1000.0,
        fee_bps=20.0,
        slippage_bps=10.0,
        events=[
            {"at": T1, "prices": {"A": 100.0, "B": 50.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 110.0, "B": 55.0}, "benchmark": 102.0},
            {"at": T3, "prices": {"A": 105.0, "B": 52.0}, "dividends": {"A": 1.0}, "benchmark": 101.0},
        ],
        targets=[
            {"at": T0, "weights": {"A": 0.5, "B": 0.25}, "target_id": "t0"},
            {"at": T1, "weights": {"A": 0.25}, "target_id": "t1"},
            {"at": T2, "weights": {}, "target_id": "t2"},
        ],
    )
    report = replay(request)
    path = tmp_path / "rolling.sqlite"
    account = SimulationAccount.create(path, account_id="acc-roll")
    start_payload = {
        "initial_cash": request["initial_cash"],
        "fee_bps": request["fee_bps"],
        "slippage_bps": request["slippage_bps"],
        "benchmark": request["benchmark"],
    }
    assert account.command("start", start_payload, "cmd-start")["ok"] is True
    for target, event in zip(request["targets"], request["events"]):
        assert account.submit_target(target)["ok"] is True
        account.process_event(event)

    assert report["fills"] == account.fills()
    assert report["orders"] == account.orders()
    assert report["nav"] == account.nav()
    assert report["cash_flows"] == account.cash_flows()
    status = account.status()
    assert status["cash"] == pytest.approx(report["cash"])
    assert status["nav"] == pytest.approx(report["final_nav"])
    assert status["seq"] == len(report["nav"])
    assert report["total_return"] == pytest.approx(status["total_return"])
    account_positions = {row["sid"]: row for row in account.positions()}
    assert set(account_positions) == set(report["positions"])
    for sid, row in report["positions"].items():
        assert account_positions[sid]["quantity"] == row["quantity"]
        assert account_positions[sid]["last_price"] == row["last_price"]
        assert account_positions[sid]["last_price_at"] == row["last_price_at"]
        assert account_positions[sid]["stale"] == row["stale"]


def test_replay_rejects_invalid_requests():
    base = _request()
    cases = []

    missing_id = copy.deepcopy(base)
    del missing_id["request_id"]
    cases.append((missing_id, "INVALID_REQUEST"))

    missing_events = copy.deepcopy(base)
    del missing_events["events"]
    cases.append((missing_events, "INVALID_REQUEST"))

    cases.append((_request(initial_cash=0.0), "INVALID_REQUEST"))
    cases.append((_request(initial_cash=-10.0), "INVALID_REQUEST"))
    cases.append((_request(fee_bps=-1.0), "INVALID_REQUEST"))
    cases.append((_request(slippage_bps=float("nan")), "INVALID_REQUEST"))
    cases.append((_request(benchmark=123), "INVALID_REQUEST"))

    not_ascending = _request(
        events=[
            {"at": T2, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
        ]
    )
    cases.append((not_ascending, "EVENTS_NOT_ASCENDING"))
    duplicate_at = _request(
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T1, "prices": {"A": 101.0}, "benchmark": 100.0},
        ]
    )
    cases.append((duplicate_at, "EVENTS_NOT_ASCENDING"))
    bad_price = _request(
        events=[{"at": T1, "prices": {"A": 0.0}, "benchmark": 100.0}]
    )
    cases.append((bad_price, "INVALID_EVENT"))
    bad_event_time = _request(events=[{"at": "", "prices": {}, "benchmark": 100.0}])
    cases.append((bad_event_time, "INVALID_EVENT"))
    overweight = _request(targets=[{"at": T0, "weights": {"A": 0.8, "B": 0.5}}])
    cases.append((overweight, "INVALID_REQUEST"))
    negative_weight = _request(targets=[{"at": T0, "weights": {"A": -0.1}}])
    cases.append((negative_weight, "INVALID_REQUEST"))
    duplicate_target = _request(
        targets=[
            {"at": T0, "weights": {"A": 0.5}},
            {"at": T0, "weights": {"A": 0.25}},
        ]
    )
    cases.append((duplicate_target, "DUPLICATE_TARGET_AT"))
    bad_events_type = _request(events="not-a-list")
    cases.append((bad_events_type, "INVALID_REQUEST"))
    cases.append((_request(targets="not-a-list"), "INVALID_REQUEST"))
    cases.append(([], "INVALID_REQUEST"))

    for request, expected_code in cases:
        with pytest.raises(SimulationError) as excinfo:
            replay(request)
        assert excinfo.value.code == expected_code, (request, excinfo.value.code)


def test_simulation_package_has_no_business_layer_imports():
    root = Path(__file__).resolve().parents[4] / "factorlab" / "simulation"
    files = sorted(root.glob("*.py"))
    assert files
    stdlib = set(getattr(__import__("sys"), "stdlib_module_names", set()))
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    modules = ["." * node.level + (node.module or "")]
                elif node.module:
                    modules = [node.module]
            for module in modules:
                if module.startswith("factorlab"):
                    assert module == "factorlab.simulation" or module.startswith(
                        "factorlab.simulation."
                    ), (path.name, module)
                else:
                    top = module.split(".")[0]
                    assert top in stdlib, (path.name, module)


def test_replay_rejects_events_outside_configured_window():
    end_excl = _request(
        start="2026-01-05",
        end_excl="2026-01-07",
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0},
            {"at": T3, "prices": {"A": 105.0}, "benchmark": 101.0},
        ],
        targets=[],
    )
    with pytest.raises(SimulationError) as excinfo:
        replay(end_excl)
    assert excinfo.value.code == "EVENT_OUT_OF_RANGE"

    before_start = _request(
        start="2026-01-06",
        end_excl="2026-01-08",
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0},
        ],
        targets=[],
    )
    with pytest.raises(SimulationError) as excinfo:
        replay(before_start)
    assert excinfo.value.code == "EVENT_OUT_OF_RANGE"

    inclusive_start = _request(
        start=T1,
        end_excl=T3,
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
            {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0},
        ],
        targets=[],
    )
    report = replay(inclusive_start)
    assert [row["at"] for row in report["nav"]] == [T1, T2]


def test_replay_rejects_reused_event_id_with_distinct_timestamps():
    request = _request(
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0, "event_id": "evt-1"},
            {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0, "event_id": "evt-1"},
        ],
        targets=[],
    )
    with pytest.raises(SimulationError) as excinfo:
        replay(request)
    assert excinfo.value.code == "EVENT_CONFLICT"

    unique = _request(
        events=[
            {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0, "event_id": "evt-1"},
            {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0, "event_id": "evt-2"},
        ],
        targets=[],
    )
    report = replay(unique)
    assert [row["seq"] for row in report["nav"]] == [1, 2]
