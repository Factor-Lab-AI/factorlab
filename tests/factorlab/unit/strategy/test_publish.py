"""L4 S artifact table assembly and publication through factorlab.io.artifacts."""
from __future__ import annotations

import json

import pytest

from factorlab.io import artifacts
from factorlab.strategy._util import canonical_json, digest
from factorlab.strategy.decisions import Decision, StrategyCandidate
from factorlab.strategy.deps import bind_dependencies
from factorlab.strategy.errors import StrategyError
from factorlab.strategy.publish import publish_strategy, strategy_tables
from tests.factorlab.unit.strategy.helpers import (
    FIT,
    K0,
    O1,
    S0,
    SEL,
    T0,
    bar,
    factor_value,
    prediction,
    publish_dataset,
    publish_factor,
    publish_model,
)


def _inputs(tmp_path):
    root = tmp_path / "rel"
    d = publish_dataset(root, [bar("A", T0, K0, 100.0, 101.0, open_at="2024-01-02T14:30:00.000000Z")])
    f = publish_factor(root, [factor_value("A", S0, S0, "MOM_20", 0.1)], dataset_path=d)
    m = publish_model(root, [prediction("A", S0, S0, 0.5)], dataset_path=d, factor_path=f)
    return bind_dependencies(d, factor=f, model=m)


def _candidate():
    return StrategyCandidate(
        candidate_id="top1",
        rule="rank_top_n",
        signal="model:linear_rank",
        params={"n": 1},
        hypothesis="h1",
    )


def _decision():
    return Decision(
        decision_id="dec_0000000000000001",
        fold="f0",
        purpose="search",
        at=S0,
        weights={"B": 0.5, "A": 0.5},
        reason="rule=rank_top_n;signal=model:linear_rank;selected=A,B",
        earliest_execution_at=O1,
    )


def _report():
    return {
        "request_id": "req_1",
        "total_return": 0.05,
        "max_drawdown": -0.02,
        "sharpe": None,
        "excess_return": 0.01,
        "nav": [{"at": O1, "nav": 1.05}],
        "fills": [],
    }


def _selection(strategy_version="DEMO_S@r1"):
    return {
        "selection_id": "sel_1",
        "strategy_version": strategy_version,
        "candidate_id": "top1",
        "primary_metric": "total_return",
        "direction": "max",
        "metric_value": 0.05,
        "trial_count": 2,
        "failed_count": 0,
        "stop_reason": "",
        "selection_through": S0,
        "frozen_at": S0,
        "policy": canonical_json({"primary_metric": "total_return", "direction": "max"}),
        "ranking": canonical_json([{"candidate_id": "top1", "rank": 1}]),
        "independent_evaluated": 0,
        "independent_folds": "[]",
        "note": "search metrics only",
    }


def _trials(candidate):
    common = {
        "implementation": candidate.implementation,
        "seed": 0,
        "input_digest": "d" * 64,
        "folds": canonical_json(["f0"]),
        "fit_through": FIT,
        "selection_through": S0,
        "frozen_at": SEL,
        "decision_count": 1,
        "replay_count": 1,
    }
    return [
        dict(common, trial_id="trial:top1", candidate_id="top1", parent_id=None, hypothesis="h1", rule="rank_top_n", signal="model:linear_rank", params=canonical_json({"n": 1}), status="selected", reason="SELECTED", rank=1),
        dict(common, trial_id="trial:top2", candidate_id="top2", parent_id="top1", hypothesis="h2", rule="rank_top_n", signal="model:linear_rank", params=canonical_json({"n": 2}), status="eliminated", reason="NOT_BEST", rank=2),
    ]


def _folds():
    return [
        {
            "fold": "f0",
            "purpose": "search",
            "start": "2024-01-02T00:00:00.000000Z",
            "end_excl": "2024-01-05T00:00:00.000000Z",
            "as_of": "2024-01-05T00:00:00.000000Z",
            "row_counts": canonical_json({"bars": 1}),
        }
    ]


def _metrics():
    return [
        {"candidate_id": "top1", "fold": "f0", "purpose": "search", "name": "total_return", "value": 0.05, "reason": "", "replay_id": "rep_1"},
        {"candidate_id": "top1", "fold": "f0", "purpose": "search", "name": "max_drawdown", "value": -0.02, "reason": "", "replay_id": "rep_1"},
        {"candidate_id": "top1", "fold": "f0", "purpose": "search", "name": "sharpe", "value": None, "reason": "MISSING", "replay_id": "rep_1"},
        {"candidate_id": "top1", "fold": "f0", "purpose": "search", "name": "excess_return", "value": 0.01, "reason": "", "replay_id": "rep_1"},
    ]


def _replays():
    report = _report()
    return [
        {
            "replay_id": "rep_1",
            "candidate_id": "top1",
            "fold": "f0",
            "purpose": "search",
            "request_id": "req_1",
            "request_sha256": "a" * 64,
            "report_sha256": digest(report),
            "status": "ok",
            "error": "",
            "report": canonical_json(report),
            "release_sha256": None,
        }
    ]


def _tables(strategy_version="DEMO_S@r1", **overrides):
    candidate = _candidate()
    payload = {
        "strategy_version": strategy_version,
        "name": "DEMO_S",
        "version": "r1",
        "winner": candidate,
        "config_sha256": "c" * 64,
        "selection": _selection(strategy_version),
        "trials": _trials(candidate),
        "folds": _folds(),
        "decisions": [_decision()],
        "metrics": _metrics(),
        "replays": _replays(),
    }
    payload.update(overrides)
    return strategy_tables(**payload)


def test_strategy_tables_and_publish_expose_s_contract(tmp_path):
    bound = _inputs(tmp_path)
    tables = _tables()
    assert set(tables) == {"strategy_version", "decision", "trial", "fold", "metric", "replay_ref", "selection"}
    path, manifest = publish_strategy(
        tmp_path / "pub",
        name="DEMO_S",
        version="r1",
        tables=tables,
        inputs=bound.references,
    )
    assert path == tmp_path / "pub" / "strategy" / "DEMO_S" / "r1"
    assert manifest["kind"] == "strategy" and manifest["name"] == "DEMO_S" and manifest["version"] == "r1"
    assert [ref["alias"] for ref in manifest["inputs"]] == ["dataset", "factor", "model"]
    assert artifacts.describe(path)["release_sha256"] == manifest["release_sha256"]

    version = artifacts.read_rows(path, "strategy_version")
    assert len(version) == 1
    assert version[0]["strategy_version"] == "DEMO_S@r1" and version[0]["candidate_id"] == "top1"
    assert json.loads(version[0]["params"]) == {"n": 1}

    decisions = artifacts.read_rows(path, "decision")
    assert len(decisions) == 1
    assert decisions[0]["decision_id"] == "dec_0000000000000001"
    assert decisions[0]["weights"] == '{"A":0.5,"B":0.5}'
    assert decisions[0]["earliest_execution_at"] == O1
    assert decisions[0]["strategy_version"] == "DEMO_S@r1"

    trials = artifacts.read_rows(path, "trial")
    assert [row["status"] for row in trials] == ["selected", "eliminated"]
    assert [row["rank"] for row in trials] == [1, 2]
    folds = artifacts.read_rows(path, "fold")
    assert folds[0]["purpose"] == "search"
    metrics = artifacts.read_rows(path, "metric")
    by_name = {row["name"]: row for row in metrics}
    assert by_name["total_return"]["value"] == pytest.approx(0.05)
    assert by_name["max_drawdown"]["value"] == pytest.approx(-0.02)
    assert by_name["sharpe"]["value"] is None and by_name["sharpe"]["reason"] == "MISSING"
    replays = artifacts.read_rows(path, "replay_ref")
    assert json.loads(replays[0]["report"]) == _report()
    assert replays[0]["report_sha256"] == digest(_report())
    selections = artifacts.read_rows(path, "selection")
    assert selections[0]["candidate_id"] == "top1" and selections[0]["metric_value"] == pytest.approx(0.05)
    assert manifest["roots"][0]["kind"] == "dataset" and manifest["roots"][0]["name"] == "DEMO_D"


def test_strategy_tables_fill_nullable_columns_and_reject_unknown(tmp_path):
    candidate = _candidate()
    tables = _tables(
        selection={
            "selection_id": "sel_min",
            "strategy_version": "DEMO_S@r1",
            "candidate_id": "top1",
            "primary_metric": "total_return",
            "direction": "max",
        },
        trials=[],
        folds=[],
        metrics=[],
        replays=[],
    )
    assert tables["selection"]["rows"][0]["note"] is None
    _, manifest = publish_strategy(tmp_path / "pub", name="DEMO_S", version="r1", tables=tables, inputs=())
    assert manifest["kind"] == "strategy"
    with pytest.raises(StrategyError) as info:
        _tables(selection=dict(_selection(), unexpected="x"))
    assert info.value.code == "ARTIFACT_SCHEMA"
    with pytest.raises(StrategyError) as info:
        _tables(trials=[dict(_trials(candidate)[0], unexpected="x")])
    assert info.value.code == "ARTIFACT_SCHEMA"


def test_publish_strategy_rejects_version_conflict(tmp_path):
    publish_strategy(tmp_path / "pub", name="DEMO_S", version="r1", tables=_tables(), inputs=())
    changed = _tables()
    changed["selection"]["rows"][0]["note"] = "changed"
    with pytest.raises(ValueError):
        publish_strategy(tmp_path / "pub", name="DEMO_S", version="r1", tables=changed, inputs=())
