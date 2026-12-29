"""End-to-end L4 runner: bind, slices, OOS RSI selection, replay callback, freeze and publish S."""
from __future__ import annotations

import json

import pytest

from factorlab.io import artifacts
from factorlab.strategy._util import digest
from factorlab.strategy.decisions import StrategyCandidate
from factorlab.strategy.errors import StrategyError
from factorlab.strategy.folds import FoldWindow
from factorlab.strategy.runner import run_strategy
from factorlab.strategy.selection import RsiPolicy
from tests.factorlab.unit.strategy.helpers import (
    DOMAIN,
    FIT,
    SEL,
    bar,
    factor_value,
    prediction,
    publish_factor,
    publish_model,
)


def _times(day: str):
    return (
        f"{day}T21:00:00.000000Z",
        f"{day}T14:30:00.000000Z",
        f"{day}T21:05:00.000000Z",
        f"{day}T21:10:00.000000Z",
    )


DAYS = ("2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09")
SCORES = {
    "2024-01-02": {"A": 0.9, "B": 0.1},
    "2024-01-03": {"A": 0.2, "B": 0.8},
    "2024-01-04": {"A": 0.7, "B": 0.3},
    "2024-01-05": {"A": 0.1, "B": 0.9},
    "2024-01-08": {"A": 0.6, "B": 0.4},
    "2024-01-09": {"A": 0.3, "B": 0.7},
}


def _publish_dataset(root, bars, membership):
    bar_columns = {
        "sid": "text",
        "bar_end": "instant",
        "available_at": "instant",
        "open_at": "instant",
        "open_available_at": "instant",
        "open": "float64",
        "close": "float64",
        "volume": "int64",
    }
    bar_rows = [{column: row.get(column) for column in bar_columns} for row in bars]
    member_columns = {"sid": "text", "start": "instant", "end_excl": "instant", "available_at": "instant"}
    member_rows = [{column: row.get(column) for column in member_columns} for row in membership]
    tables = {
        "bars": artifacts.Table(
            columns=bar_columns,
            key=["sid", "bar_end", "available_at"],
            rows=bar_rows,
            role="bar",
            grain="security_time",
            domain=DOMAIN,
            frequency="1d",
            clock={"event": "bar_end", "known": "available_at"},
        ),
        "membership": artifacts.Table(
            columns=member_columns,
            key=["sid", "start", "available_at"],
            rows=member_rows,
            role="membership",
            grain="security_interval",
            domain=DOMAIN,
            frequency="event",
            clock={"event": "start", "known": "available_at"},
        ),
    }
    return artifacts.publish(root, kind="dataset", name="DEMO_D", version="r1", tables=tables)


def _release(tmp_path, *, fit_through=FIT, selection_through=SEL, with_factor=True):
    root = tmp_path / "rel"
    bars = []
    membership = [
        {
            "sid": sid,
            "start": "2024-01-01T00:00:00.000000Z",
            "end_excl": None,
            "available_at": "2024-01-01T00:00:00.000000Z",
        }
        for sid in ("A", "B", "C")
    ]
    predictions = []
    factors = []
    for index, day in enumerate(DAYS):
        bar_end, open_at, available_at, signal_at = _times(day)
        for sid, base in (("A", 100.0), ("B", 50.0)):
            bars.append(
                {
                    **bar(sid, bar_end, available_at, base + index, base + index + 1.0, open_at=open_at),
                    "open_available_at": open_at,
                }
            )
        for sid, score in SCORES[day].items():
            predictions.append(
                prediction(
                    sid,
                    signal_at,
                    signal_at,
                    score,
                    model="linear_rank",
                    output="security_score",
                    fit_through=fit_through,
                    selection_through=selection_through,
                )
            )
            factors.append(factor_value(sid, signal_at, signal_at, "MOM_20", score))
    first_signal = _times(DAYS[0])[3]
    # In-sample high score and a different model must never enter the selected stock scores.
    predictions.append(
        prediction("C", first_signal, first_signal, 9.9, model="linear_rank", output="security_score", is_oos=0)
    )
    predictions.append(
        prediction("A", first_signal, first_signal, 99.0, model="market_timing", output="market_timing")
    )
    d = _publish_dataset(root, bars, membership)
    f = publish_factor(root, factors, dataset_path=d) if with_factor else None
    m = publish_model(root, predictions, dataset_path=d, factor_path=f)
    return d, f, m


def _search_window():
    return FoldWindow(
        fold="search0",
        purpose="search",
        start="2024-01-02T00:00:00.000000Z",
        end_excl="2024-01-06T00:00:00.000000Z",
    )


def _decision_window(start="2024-01-08T00:00:00.000000Z"):
    return FoldWindow(
        fold="holdout0",
        purpose="decision",
        start=start,
        end_excl="2024-01-10T00:00:00.000000Z",
    )


class FakeReplay:
    def __init__(self, fail_when=None):
        self.requests: list[dict] = []
        self.fail_when = fail_when

    def __call__(self, request):
        self.requests.append(request)
        if self.fail_when is not None and self.fail_when(request):
            raise RuntimeError("synthetic replay failure /secret/path")
        first = request["targets"][0]["weights"] if request["targets"] else {}
        names = len(first)
        total_return = {1: 0.03, 2: 0.02}.get(names, 0.0)
        return {
            "request_id": request["request_id"],
            "request_sha256": digest(request),
            "total_return": total_return,
            "max_drawdown": -0.01 * names,
            "sharpe": 0.5,
            "excess_return": total_return - 0.01,
            "nav": [{"at": event["at"], "nav": 1.0 + total_return} for event in request["events"]],
            "fills": [{"sid": sid} for sid in sorted(first)],
        }


def _top1():
    return StrategyCandidate(candidate_id="top1", rule="rank_top_n", signal="model:linear_rank", params={"n": 1}, hypothesis="concentrated")


def _top2():
    return StrategyCandidate(candidate_id="top2", rule="rank_top_n", signal="model:linear_rank", params={"n": 2}, hypothesis="diversified", parent_id="top1")


def test_run_strategy_selects_oos_winner_freezes_decisions_and_publishes_s(tmp_path):
    d, f, m = _release(tmp_path)
    fake = FakeReplay()
    result = run_strategy(
        root=tmp_path / "pub",
        name="DEMO_S",
        version="r1",
        dataset=d,
        factor=f,
        model=m,
        candidates=[_top1(), _top2()],
        search_folds=[_search_window()],
        decision_folds=[_decision_window()],
        replay=fake,
        work_dir=tmp_path / "work",
    )
    assert result.winner.candidate_id == "top1"
    assert result.path == tmp_path / "pub" / "strategy" / "DEMO_S" / "r1"
    manifest = result.manifest
    assert manifest["kind"] == "strategy" and manifest["version"] == "r1"
    assert [ref["alias"] for ref in manifest["inputs"]] == ["dataset", "factor", "model"]

    # Callback received JSON-compatible frozen requests with strictly-later open events.
    assert len(fake.requests) == 3
    for request in fake.requests:
        assert set(request) == {"request_id", "initial_cash", "fee_bps", "slippage_bps", "benchmark", "events", "targets"}
        assert json.loads(json.dumps(request, allow_nan=False)) == request
        assert all(event["at"].endswith("T14:30:00.000000Z") for event in request["events"])
        assert all(event["prices"] for event in request["events"])
        assert "splits" not in request["events"][0]
        for target in request["targets"]:
            assert sum(target["weights"].values()) <= 1.0 + 1e-12
            assert "C" not in target["weights"]
    assert [len(req["targets"]) for req in fake.requests] == [4, 4, 2]

    version = artifacts.read_rows(result.path, "strategy_version")[0]
    assert version["strategy_version"] == "DEMO_S@r1" and version["candidate_id"] == "top1"
    assert version["selection_through"] == "2024-01-06T00:00:00.000000Z"
    assert version["frozen_at"] == "2024-01-06T00:00:00.000000Z"
    assert version["independent_evaluated"] == 1
    assert json.loads(version["params"]) == {"n": 1}

    selection = artifacts.read_rows(result.path, "selection")[0]
    assert selection["candidate_id"] == "top1"
    assert selection["metric_value"] == pytest.approx(0.03)
    assert selection["trial_count"] == 2 and selection["failed_count"] == 0
    assert selection["stop_reason"] == ""
    assert selection["selection_through"] == "2024-01-06T00:00:00.000000Z"
    assert selection["independent_evaluated"] == 1
    assert json.loads(selection["independent_folds"]) == ["holdout0"]
    ranking = json.loads(selection["ranking"])
    assert [(row["candidate_id"], row["rank"]) for row in ranking] == [("top1", 1), ("top2", 2)]

    decisions = artifacts.read_rows(result.path, "decision")
    assert len(decisions) == 6
    assert sorted(row["purpose"] for row in decisions) == ["decision", "decision", "search", "search", "search", "search"]
    by_at = {row["at"]: row for row in decisions}
    first_at = _times(DAYS[0])[3]
    second_at = _times(DAYS[1])[3]
    assert json.loads(by_at[first_at]["weights"]) == {"A": 1.0}
    assert json.loads(by_at[second_at]["weights"]) == {"B": 1.0}
    assert "selected=A" in by_at[first_at]["reason"]
    assert all("C" not in json.loads(row["weights"]) for row in decisions)
    targets_by_id = {
        target["target_id"]: target for request in fake.requests for target in request["targets"]
    }
    assert all(target["target_id"] for request in fake.requests for target in request["targets"])
    assert {row["decision_id"] for row in decisions} <= set(targets_by_id)
    for row in decisions:
        target = targets_by_id[row["decision_id"]]
        assert target["at"] == row["at"]
        assert target["weights"] == json.loads(row["weights"])
    assert by_at[first_at]["earliest_execution_at"] == _times(DAYS[1])[1]
    assert by_at[second_at]["earliest_execution_at"] == _times(DAYS[2])[1]

    trials = {row["candidate_id"]: row for row in artifacts.read_rows(result.path, "trial")}
    assert trials["top1"]["status"] == "selected" and trials["top1"]["reason"] == "SELECTED"
    assert trials["top1"]["rank"] == 1 and trials["top1"]["decision_count"] == 6 and trials["top1"]["replay_count"] == 2
    assert trials["top2"]["status"] == "eliminated" and trials["top2"]["reason"] == "NOT_BEST"
    assert trials["top2"]["rank"] == 2 and trials["top2"]["decision_count"] == 4 and trials["top2"]["replay_count"] == 1
    assert json.loads(trials["top1"]["folds"]) == ["search0"]
    assert trials["top1"]["selection_through"] == "2024-01-06T00:00:00.000000Z"
    assert trials["top1"]["fit_through"] == FIT

    metrics = artifacts.read_rows(result.path, "metric")
    assert len(metrics) == 12
    by_key = {(row["candidate_id"], row["fold"], row["purpose"], row["name"]): row for row in metrics}
    assert by_key[("top1", "search0", "search", "total_return")]["value"] == pytest.approx(0.03)
    assert by_key[("top1", "search0", "search", "max_drawdown")]["value"] == pytest.approx(-0.01)
    assert by_key[("top1", "search0", "search", "sharpe")]["value"] == pytest.approx(0.5)
    assert by_key[("top1", "search0", "search", "excess_return")]["value"] == pytest.approx(0.02)
    assert by_key[("top2", "search0", "search", "total_return")]["value"] == pytest.approx(0.02)
    assert by_key[("top1", "holdout0", "decision", "total_return")]["value"] == pytest.approx(0.03)
    assert by_key[("top1", "holdout0", "decision", "max_drawdown")]["value"] == pytest.approx(-0.01)

    replays = artifacts.read_rows(result.path, "replay_ref")
    assert len(replays) == 3 and all(row["status"] == "ok" for row in replays)
    assert {row["request_id"] for row in replays} == {req["request_id"] for req in fake.requests}
    for row in replays:
        report = json.loads(row["report"])
        assert row["report_sha256"] == digest(report)
        assert report["request_id"] == row["request_id"]

    folds = {row["fold"]: row for row in artifacts.read_rows(result.path, "fold")}
    assert folds["search0"]["purpose"] == "search" and folds["holdout0"]["purpose"] == "decision"
    assert folds["search0"]["end_excl"] == "2024-01-06T00:00:00.000000Z"
    counts = json.loads(folds["holdout0"]["row_counts"])
    assert counts["bars"] == 4 and counts["prediction"] == 4


def test_run_strategy_honours_budget_stop_and_retains_failed_trials(tmp_path):
    d, f, m = _release(tmp_path)
    third = StrategyCandidate(candidate_id="top3", rule="rank_top_n", signal="model:linear_rank", params={"n": 3})
    fake = FakeReplay()
    result = run_strategy(
        root=tmp_path / "pub_budget",
        name="DEMO_S",
        version="r1",
        dataset=d,
        factor=f,
        model=m,
        candidates=[_top1(), _top2(), third],
        search_folds=[_search_window()],
        replay=fake,
        work_dir=tmp_path / "work_budget",
        policy=RsiPolicy(max_trials=2),
    )
    assert len(fake.requests) == 2
    trials = {row["candidate_id"]: row for row in artifacts.read_rows(result.path, "trial")}
    assert set(trials) == {"top1", "top2"}
    selection = artifacts.read_rows(result.path, "selection")[0]
    assert selection["trial_count"] == 2 and selection["stop_reason"] == "BUDGET_EXHAUSTED"
    assert selection["independent_evaluated"] == 0

    def fail_single_name(request):
        return bool(request["targets"]) and len(request["targets"][0]["weights"]) == 1

    failing = FakeReplay(fail_when=fail_single_name)
    result2 = run_strategy(
        root=tmp_path / "pub_failed",
        name="DEMO_S",
        version="r1",
        dataset=d,
        factor=f,
        model=m,
        candidates=[_top1(), _top2()],
        search_folds=[_search_window()],
        replay=failing,
        work_dir=tmp_path / "work_failed",
    )
    assert result2.winner.candidate_id == "top2"
    trials2 = {row["candidate_id"]: row for row in artifacts.read_rows(result2.path, "trial")}
    assert trials2["top1"]["status"] == "failed" and trials2["top1"]["reason"] == "REPLAY_ERROR"
    assert trials2["top1"]["rank"] is None and trials2["top2"]["status"] == "selected"
    replays = artifacts.read_rows(result2.path, "replay_ref")
    failed = [row for row in replays if row["candidate_id"] == "top1"]
    assert len(failed) == 1 and failed[0]["status"] == "failed" and failed[0]["error"] == "REPLAY_ERROR"
    metrics = artifacts.read_rows(result2.path, "metric")
    assert all(row["candidate_id"] != "top1" for row in metrics)
    selection2 = artifacts.read_rows(result2.path, "selection")[0]
    assert selection2["failed_count"] == 1 and selection2["candidate_id"] == "top2"

    all_fail = FakeReplay(fail_when=lambda request: True)
    with pytest.raises(StrategyError) as info:
        run_strategy(
            root=tmp_path / "pub_none",
            name="DEMO_S",
            version="r1",
            dataset=d,
            factor=f,
            model=m,
            candidates=[_top1(), _top2()],
            search_folds=[_search_window()],
            replay=all_fail,
            work_dir=tmp_path / "work_none",
        )
    assert info.value.code == "NO_ELIGIBLE_CANDIDATE"
    assert not (tmp_path / "pub_none").exists()


def test_run_strategy_rejects_overlapping_independent_window_and_bad_oos_metadata(tmp_path):
    d, f, m = _release(tmp_path)
    fake = FakeReplay()
    with pytest.raises(StrategyError) as info:
        run_strategy(
            root=tmp_path / "pub_overlap",
            name="DEMO_S",
            version="r1",
            dataset=d,
            factor=f,
            model=m,
            candidates=[_top1(), _top2()],
            search_folds=[_search_window()],
            decision_folds=[_decision_window(start="2024-01-06T00:00:00.000000Z")],
            replay=fake,
            work_dir=tmp_path / "work_overlap",
        )
    assert info.value.code == "NOT_INDEPENDENT"
    assert not (tmp_path / "pub_overlap").exists()

    d2, f2, m2 = _release(tmp_path / "leak", fit_through="2024-01-02T00:00:00.000000Z")
    with pytest.raises(StrategyError) as info:
        run_strategy(
            root=tmp_path / "pub_leak",
            name="DEMO_S",
            version="r1",
            dataset=d2,
            factor=f2,
            model=m2,
            candidates=[_top1(), _top2()],
            search_folds=[_search_window()],
            replay=FakeReplay(),
            work_dir=tmp_path / "work_leak",
        )
    assert info.value.code == "NOT_OOS"
    assert not (tmp_path / "pub_leak").exists()


def test_run_strategy_supports_dataset_only_fixed_rule(tmp_path):
    root = tmp_path / "rel"
    bars = []
    for index, day in enumerate(DAYS[:3]):
        bar_end, open_at, available_at, _ = _times(day)
        for sid, base in (("A", 100.0), ("B", 50.0)):
            bars.append(
                {
                    **bar(sid, bar_end, available_at, base + index, base + index + 1.0, open_at=open_at),
                    "open_available_at": open_at,
                }
            )
    membership = [
        {
            "sid": sid,
            "start": "2024-01-01T00:00:00.000000Z",
            "end_excl": None,
            "available_at": "2024-01-01T00:00:00.000000Z",
        }
        for sid in ("A", "B")
    ]
    d = _publish_dataset(root, bars, membership)
    candidate = StrategyCandidate(candidate_id="equal", rule="equal_all", signal="members", params={})
    result = run_strategy(
        root=tmp_path / "pub_donly",
        name="DEMO_S",
        version="r1",
        dataset=d,
        candidates=[candidate],
        search_folds=[
            FoldWindow(fold="s0", purpose="search", start="2024-01-02T00:00:00.000000Z", end_excl="2024-01-05T00:00:00.000000Z")
        ],
        replay=FakeReplay(),
        work_dir=tmp_path / "work_donly",
    )
    assert [ref["alias"] for ref in result.manifest["inputs"]] == ["dataset"]
    decisions = artifacts.read_rows(result.path, "decision")
    assert decisions and all(json.loads(row["weights"]) == {"A": 0.5, "B": 0.5} for row in decisions)
    assert result.selection["candidate_id"] == "equal"


def test_run_strategy_supports_factor_signal_candidate(tmp_path):
    d, f, m = _release(tmp_path)
    candidate = StrategyCandidate(candidate_id="f1", rule="rank_top_n", signal="factor:MOM_20", params={"n": 1})
    fake = FakeReplay()
    result = run_strategy(
        root=tmp_path / "pub_factor",
        name="FACTOR_S",
        version="r1",
        dataset=d,
        factor=f,
        model=m,
        candidates=[candidate],
        search_folds=[_search_window()],
        replay=fake,
        work_dir=tmp_path / "work_factor",
    )
    assert result.winner.candidate_id == "f1"
    assert result.selection["metric_value"] == pytest.approx(0.03)
    decisions = {row["at"]: row for row in artifacts.read_rows(result.path, "decision")}
    first_at = _times(DAYS[0])[3]
    second_at = _times(DAYS[1])[3]
    assert json.loads(decisions[first_at]["weights"]) == {"A": 1.0}
    assert json.loads(decisions[second_at]["weights"]) == {"B": 1.0}
    assert len(decisions) == 4


def test_run_strategy_uses_injected_rule_registry(tmp_path):
    d, f, m = _release(tmp_path)
    registry = {"pick_first": lambda visible, params: {visible[0]["sid"]: 1.0}}
    candidate = StrategyCandidate(candidate_id="custom", rule="pick_first", signal="model:linear_rank", params={})
    result = run_strategy(
        root=tmp_path / "pub_custom",
        name="CUSTOM_S",
        version="r1",
        dataset=d,
        factor=f,
        model=m,
        candidates=[candidate],
        search_folds=[_search_window()],
        replay=FakeReplay(),
        work_dir=tmp_path / "work_custom",
        registry=registry,
    )
    assert result.winner.candidate_id == "custom"
    decisions = artifacts.read_rows(result.path, "decision")
    assert len(decisions) == 4
    assert json.loads(decisions[0]["weights"]) == {"A": 1.0}


def test_run_strategy_validates_frozen_at_bounds(tmp_path):
    d, f, m = _release(tmp_path)
    for bad in ("2024-01-05T00:00:00.000000Z", "2024-01-08T00:00:00.000000Z"):
        with pytest.raises(StrategyError) as info:
            run_strategy(
                root=tmp_path / "pub_frozen_bad",
                name="DEMO_S",
                version="r1",
                dataset=d,
                factor=f,
                model=m,
                candidates=[_top1(), _top2()],
                search_folds=[_search_window()],
                decision_folds=[_decision_window()],
                replay=FakeReplay(),
                work_dir=tmp_path / "work_frozen_bad",
                frozen_at=bad,
            )
        assert info.value.code == "FROZEN_AT"
        assert not (tmp_path / "pub_frozen_bad").exists()
    good = "2024-01-07T00:00:00.000000Z"
    result = run_strategy(
        root=tmp_path / "pub_frozen_ok",
        name="DEMO_S",
        version="r1",
        dataset=d,
        factor=f,
        model=m,
        candidates=[_top1(), _top2()],
        search_folds=[_search_window()],
        decision_folds=[_decision_window()],
        replay=FakeReplay(),
        work_dir=tmp_path / "work_frozen_ok",
        frozen_at=good,
    )
    assert artifacts.read_rows(result.path, "strategy_version")[0]["frozen_at"] == good
    assert artifacts.read_rows(result.path, "selection")[0]["frozen_at"] == good


def test_run_strategy_rejects_frozen_at_before_selection_without_decision_folds(tmp_path):
    d, f, m = _release(tmp_path)
    with pytest.raises(StrategyError) as info:
        run_strategy(
            root=tmp_path / "pub_frozen_search_only",
            name="DEMO_S",
            version="r1",
            dataset=d,
            factor=f,
            model=m,
            candidates=[_top1(), _top2()],
            search_folds=[_search_window()],
            replay=FakeReplay(),
            work_dir=tmp_path / "work_frozen_search_only",
            frozen_at="2024-01-05T00:00:00.000000Z",
        )
    assert info.value.code == "FROZEN_AT"
