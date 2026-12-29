"""L4 point-in-time decisions: OOS-only signals, PIT membership, revisions and weights."""
from __future__ import annotations

import json

import pytest

from factorlab.strategy.decisions import Decision, build_decisions
from factorlab.strategy.errors import StrategyError
from factorlab.strategy.folds import FoldSlices
from tests.factorlab.unit.strategy.helpers import (
    K0,
    K1,
    K2,
    O0,
    O1,
    O2,
    S0,
    S1,
    S2,
    T0,
    T1,
    T2,
    factor_value,
    prediction,
)

EVAL_START = "2024-01-02T00:00:00.000000Z"
START = "2024-01-02T00:00:00.000000Z"
END = "2024-01-05T00:00:00.000000Z"

BAR_COLUMNS = ("sid", "bar_end", "open_at", "available_at", "open", "close", "volume")
PREDICTION_COLUMNS = (
    "sid",
    "model",
    "signal_at",
    "available_at",
    "score",
    "fold",
    "fit_through",
    "selection_through",
    "is_oos",
)
FACTOR_COLUMNS = ("sid", "signal_at", "available_at", "name", "value")
MEMBERSHIP_COLUMNS = ("sid", "start", "end_excl", "available_at")


def _bar(sid, bar_end, open_at, available_at, open_, close):
    return {
        "sid": sid,
        "bar_end": bar_end,
        "open_at": open_at,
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


def _members(specs):
    return [
        {"sid": sid, "start": start, "end_excl": end, "available_at": available}
        for sid, start, end, available in specs
    ]


def _all_members():
    return _members(
        [
            ("A", "2024-01-01T00:00:00.000000Z", None, "2024-01-01T00:00:00.000000Z"),
            ("B", "2024-01-01T00:00:00.000000Z", None, "2024-01-01T00:00:00.000000Z"),
        ]
    )


def _slices(*, bars=None, membership=None, factor=None, prediction=None):
    rows = {"bars": tuple(bars if bars is not None else _bars())}
    columns = {"bars": BAR_COLUMNS}
    if membership is not None:
        rows["membership"] = tuple(membership)
        columns["membership"] = MEMBERSHIP_COLUMNS
    if factor is not None:
        rows["factor_value"] = tuple(factor)
        columns["factor_value"] = FACTOR_COLUMNS
    if prediction is not None:
        rows["prediction"] = tuple(prediction)
        columns["prediction"] = PREDICTION_COLUMNS
    return FoldSlices(
        fold="f0",
        purpose="search",
        start=START,
        end_excl=END,
        as_of=END,
        rows=rows,
        columns=columns,
        manifests={},
    )


def _candidate(rule="rank_top_n", signal="model:linear_rank", params=None, candidate_id="c1"):
    from factorlab.strategy.decisions import StrategyCandidate

    return StrategyCandidate(
        candidate_id=candidate_id,
        rule=rule,
        signal=signal,
        params=params if params is not None else {"n": 1},
    )


def test_decisions_use_only_selected_model_and_visible_scores():
    preds = [
        prediction("A", S0, S0, 0.2, model="linear_rank"),
        prediction("B", S0, S0, 0.8, model="linear_rank"),
        prediction("A", S0, S0, 0.99, model="market_timing"),
        prediction("A", S1, S1, 0.9, model="linear_rank"),
        prediction("B", S1, S1, 0.1, model="linear_rank"),
    ]
    plan = build_decisions(
        _slices(membership=_all_members(), prediction=preds),
        _candidate(signal="model:linear_rank", params={"n": 1}),
        eval_start=EVAL_START,
        strategy_version="DEMO_S@r1",
    )
    assert len(plan.decisions) == 2
    first, second = plan.decisions
    assert isinstance(first, Decision)
    assert first.at == S0 and first.fold == "f0" and first.purpose == "search"
    assert first.weights == {"B": 1.0}
    assert second.at == S1 and second.weights == {"A": 1.0}
    assert first.earliest_execution_at == O1
    assert second.earliest_execution_at == O2
    assert "selected=B" in first.reason and "signal=model:linear_rank" in first.reason
    assert first.decision_id.startswith("dec_") and len(first.decision_id) == 20
    assert len({first.decision_id, second.decision_id}) == 2
    # market_timing scores never participate in stock selection
    assert "C" not in first.weights


def test_decisions_exclude_in_sample_rows_and_keep_oos_only():
    preds = [
        prediction("A", S0, S0, 0.5, is_oos=1),
        prediction("B", S0, S0, 0.9, is_oos=0),
    ]
    plan = build_decisions(
        _slices(membership=_all_members(), prediction=preds),
        _candidate(params={"n": 1}),
        eval_start=EVAL_START,
    )
    assert len(plan.decisions) == 1
    assert plan.decisions[0].weights == {"A": 1.0}
    assert any(item.get("reason") == "IN_SAMPLE" and item.get("sid") == "B" for item in plan.excluded)
    with pytest.raises(StrategyError) as info:
        build_decisions(
            _slices(membership=_all_members(), prediction=[prediction("A", S0, S0, 0.5, is_oos=0)]),
            _candidate(),
            eval_start=EVAL_START,
        )
    assert info.value.code == "NO_OOS_SIGNALS"


def test_decisions_reject_fit_or_selection_looking_into_evaluation_window():
    preds = [prediction("A", S0, S0, 0.5, selection_through=EVAL_START)]
    with pytest.raises(StrategyError) as info:
        build_decisions(_slices(membership=_all_members(), prediction=preds), _candidate(), eval_start=EVAL_START)
    assert info.value.code == "NOT_OOS"


def test_factor_revisions_are_visible_only_from_their_known_time():
    values = [
        factor_value("A", S0, S0, "MOM_20", 1.0),
        factor_value("B", S0, S0, "MOM_20", 2.0),
        factor_value("A", S0, S1, "MOM_20", 5.0),
        factor_value("A", S0, S2, "MOM_20", 9.0),
        factor_value("X", S0, S0, "OTHER", 100.0),
    ]
    plan = build_decisions(
        _slices(membership=_all_members(), factor=values),
        _candidate(signal="factor:MOM_20", params={"n": 1}),
        eval_start=EVAL_START,
    )
    assert [(d.at, d.weights) for d in plan.decisions] == [
        (S0, {"B": 1.0}),
        (S1, {"A": 1.0}),
        (S2, {"A": 1.0}),
    ]


def test_membership_visibility_filters_nonmembers_and_empty_cross_section():
    membership = _members(
        [
            ("A", "2024-01-01T00:00:00.000000Z", S1, "2024-01-01T00:00:00.000000Z"),
            ("B", "2024-01-01T00:00:00.000000Z", "2024-01-01T00:00:00.000000Z", "2024-01-01T00:00:00.000000Z"),
        ]
    )
    preds = [
        prediction("A", S0, S0, 0.1),
        prediction("B", S0, S0, 0.9),
        prediction("D", S0, S0, 0.8),
        prediction("A", S1, S1, 0.1),
    ]
    plan = build_decisions(
        _slices(membership=membership, prediction=preds),
        _candidate(params={"n": 1}),
        eval_start=EVAL_START,
    )
    assert len(plan.decisions) == 2
    assert plan.decisions[0].weights == {"A": 1.0}
    assert plan.decisions[1].weights == {}
    assert "no_members" in plan.decisions[1].reason


def test_dataset_only_fixed_rule_targets_pit_members():
    plan = build_decisions(
        _slices(membership=_all_members()),
        _candidate(rule="equal_all", signal="members", params={"max_weight": 0.4}),
        eval_start=EVAL_START,
    )
    assert [(d.at, d.weights) for d in plan.decisions] == [
        (K0, {"A": 0.4, "B": 0.4}),
        (K1, {"A": 0.4, "B": 0.4}),
        (K2, {"A": 0.4, "B": 0.4}),
    ]


def test_decision_ids_are_deterministic_and_weight_sensitive():
    slices = _slices(
        membership=_all_members(),
        prediction=[prediction("A", S0, S0, 0.5), prediction("B", S0, S0, 0.4)],
    )
    first = build_decisions(slices, _candidate(), eval_start=EVAL_START, strategy_version="S@1")
    again = build_decisions(slices, _candidate(), eval_start=EVAL_START, strategy_version="S@1")
    other_version = build_decisions(slices, _candidate(), eval_start=EVAL_START, strategy_version="S@2")
    other_weights = build_decisions(slices, _candidate(params={"n": 2}), eval_start=EVAL_START, strategy_version="S@1")
    assert first.decisions[0].decision_id == again.decisions[0].decision_id
    assert first.decisions[0].decision_id != other_version.decisions[0].decision_id
    assert first.decisions[0].decision_id != other_weights.decisions[0].decision_id
    assert json.loads(json.dumps(first.decisions[0].weights)) == first.decisions[0].weights


def test_decision_errors_are_stable_and_explicit():
    preds = [prediction("A", S0, S0, 0.5)]
    with pytest.raises(StrategyError) as info:
        build_decisions(_slices(membership=_all_members(), prediction=preds), _candidate(rule="nope"), eval_start=EVAL_START)
    assert info.value.code == "UNKNOWN_RULE"
    with pytest.raises(StrategyError) as info:
        build_decisions(_slices(membership=_all_members(), prediction=preds), _candidate(signal="wat"), eval_start=EVAL_START)
    assert info.value.code == "UNKNOWN_SIGNAL"
    with pytest.raises(StrategyError) as info:
        build_decisions(_slices(membership=_all_members(), prediction=None), _candidate(), eval_start=EVAL_START)
    assert info.value.code == "MISSING_INPUT"
    with pytest.raises(StrategyError) as info:
        build_decisions(_slices(membership=_all_members(), prediction=[]), _candidate(), eval_start=EVAL_START)
    assert info.value.code == "NO_SIGNAL"
    with pytest.raises(StrategyError) as info:
        build_decisions(
            _slices(membership=_all_members(), prediction=[prediction("A", S0, S0, 0.5, model="m1"), prediction("B", S0, S0, 0.1, model="m2")]),
            _candidate(signal="model"),
            eval_start=EVAL_START,
        )
    assert info.value.code == "KEY_AMBIGUOUS"


def test_missing_model_column_rejects_named_model_signal():
    slices = _slices(membership=_all_members(), prediction=[])
    columns = dict(slices.columns)
    columns["prediction"] = tuple(c for c in columns["prediction"] if c != "model")
    slices = FoldSlices(
        fold=slices.fold,
        purpose=slices.purpose,
        start=slices.start,
        end_excl=slices.end_excl,
        as_of=slices.as_of,
        rows={**slices.rows, "prediction": tuple(prediction("A", S0, S0, 0.5))},
        columns=columns,
        manifests={},
    )
    with pytest.raises(StrategyError) as info:
        build_decisions(slices, _candidate(signal="model:linear_rank"), eval_start=EVAL_START)
    assert info.value.code == "MISSING_MODEL"


def test_model_signal_only_uses_security_score_output():
    rows = [
        prediction("A", S0, S0, 0.5, model="linear_rank", output="security_score"),
        prediction("B", S0, S0, 0.99, model="linear_rank", output="market_timing"),
        prediction("C", S0, S0, 0.98, model="market_timing", output="security_score"),
    ]
    slices = _slices(membership=_all_members(), prediction=rows)
    slices = FoldSlices(
        fold=slices.fold,
        purpose=slices.purpose,
        start=slices.start,
        end_excl=slices.end_excl,
        as_of=slices.as_of,
        rows=slices.rows,
        columns={**slices.columns, "prediction": PREDICTION_COLUMNS + ("output",)},
        manifests={},
    )
    plan = build_decisions(slices, _candidate(signal="model:linear_rank", params={"n": 1}), eval_start=EVAL_START)
    assert plan.decisions[0].weights == {"A": 1.0}
    assert any(item.get("reason") == "NON_SECURITY_OUTPUT" and item.get("sid") == "B" for item in plan.excluded)
