"""Unit tests for factorlab.strategy.selection (pure RSI selection logic)."""

from __future__ import annotations

import dataclasses

import pytest

from factorlab.strategy.selection import (
    RankingRow,
    RsiPolicy,
    StopDecision,
    TrialResult,
    rank_candidates,
    select_winner,
    should_stop,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def trial(candidate_id: str, value: float | None, status: str = "completed", **extra: float | None) -> TrialResult:
    metrics: dict[str, float | None] = {"total_return": value}
    metrics.update(extra)
    return TrialResult(candidate_id=candidate_id, metrics=metrics, status=status)


# ---------------------------------------------------------------------------
# rank_candidates: basic ordering
# ---------------------------------------------------------------------------


def test_rank_candidates_max_direction_orders_descending() -> None:
    policy = RsiPolicy()
    trials = [trial("a", 1.0), trial("b", 3.0), trial("c", 2.0)]
    rows = rank_candidates(trials, policy)
    assert [r.candidate_id for r in rows] == ["b", "c", "a"]
    assert [r.rank for r in rows] == [1, 2, 3]
    assert all(r.eligible and r.reason == "" for r in rows)
    assert rows[0].value == 3.0


def test_rank_candidates_min_direction_orders_ascending() -> None:
    policy = RsiPolicy(direction="min")
    trials = [trial("a", 1.0), trial("b", 3.0), trial("c", 2.0)]
    rows = rank_candidates(trials, policy)
    assert [r.candidate_id for r in rows] == ["a", "c", "b"]
    assert [r.rank for r in rows] == [1, 2, 3]


def test_rank_candidates_returns_empty_tuple_for_empty_input() -> None:
    policy = RsiPolicy()
    assert rank_candidates([], policy) == ()


# ---------------------------------------------------------------------------
# rank_candidates: tie breakers
# ---------------------------------------------------------------------------


def test_tie_breakers_used_in_order_same_direction_max() -> None:
    policy = RsiPolicy(direction="max", tie_breakers=("sharpe", "mdd"))
    trials = [
        trial("a", 1.0, sharpe=0.5, mdd=0.1),
        trial("b", 1.0, sharpe=0.9, mdd=0.9),
        trial("c", 1.0, sharpe=0.9, mdd=0.95),
    ]
    rows = rank_candidates(trials, policy)
    # a loses on sharpe; between b and c, higher mdd wins (max direction)
    assert [r.candidate_id for r in rows] == ["c", "b", "a"]


def test_tie_breakers_used_in_order_min_direction() -> None:
    policy = RsiPolicy(direction="min", tie_breakers=("sharpe",))
    trials = [
        trial("a", 1.0, sharpe=0.5),
        trial("b", 1.0, sharpe=0.2),
    ]
    rows = rank_candidates(trials, policy)
    # min direction: smaller sharpe wins the tie-break too
    assert [r.candidate_id for r in rows] == ["b", "a"]


def test_tie_breaker_missing_or_nan_treated_as_worst() -> None:
    policy = RsiPolicy(direction="max", tie_breakers=("sharpe",))
    trials = [
        trial("a", 1.0, sharpe=0.5),
        trial("b", 1.0, sharpe=None),
        trial("c", 1.0),  # sharpe key absent entirely
        trial("d", 1.0, sharpe=float("nan")),
        trial("e", 1.0, sharpe=float("inf")),
    ]
    rows = rank_candidates(trials, policy)
    ids = [r.candidate_id for r in rows]
    # e has the real best (finite, highest) tie-break value: +inf treated as
    # non-finite -> worst, so e should NOT win just because it's +inf.
    assert ids[0] == "a"
    # the remaining ones with missing/non-finite tie-break values fall back
    # to candidate_id ascending order among themselves
    assert ids[1:] == ["b", "c", "d", "e"]


def test_still_tied_after_tie_breakers_orders_by_candidate_id() -> None:
    policy = RsiPolicy(direction="max", tie_breakers=("sharpe",))
    trials = [
        trial("c", 1.0, sharpe=0.5),
        trial("a", 1.0, sharpe=0.5),
        trial("b", 1.0, sharpe=0.5),
    ]
    rows = rank_candidates(trials, policy)
    assert [r.candidate_id for r in rows] == ["a", "b", "c"]


# ---------------------------------------------------------------------------
# rank_candidates: ineligibility reasons
# ---------------------------------------------------------------------------


def test_metric_missing_key_absent() -> None:
    t = TrialResult(candidate_id="a", metrics={}, status="completed")
    rows = rank_candidates([t], RsiPolicy())
    assert rows[0].eligible is False
    assert rows[0].reason == "METRIC_MISSING"
    assert rows[0].value is None
    assert rows[0].rank is None


def test_metric_missing_value_none() -> None:
    t = trial("a", None)
    rows = rank_candidates([t], RsiPolicy())
    assert rows[0].reason == "METRIC_MISSING"


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), float("-inf"), "not-a-number", True])
def test_metric_non_finite_or_non_numeric(bad_value: object) -> None:
    t = TrialResult(candidate_id="a", metrics={"total_return": bad_value}, status="completed")
    rows = rank_candidates([t], RsiPolicy())
    assert rows[0].reason == "METRIC_NON_FINITE"
    assert rows[0].eligible is False


def test_failed_status_is_candidate_failed_even_if_metric_present() -> None:
    t = trial("a", 1.0, status="failed")
    rows = rank_candidates([t], RsiPolicy())
    assert rows[0].reason == "CANDIDATE_FAILED"


def test_failed_status_candidate_failed_even_if_metric_missing() -> None:
    t = TrialResult(candidate_id="a", metrics={}, status="failed")
    rows = rank_candidates([t], RsiPolicy())
    assert rows[0].reason == "CANDIDATE_FAILED"


@pytest.mark.parametrize("status", ["running", "pending", "cancelled", ""])
def test_other_non_completed_statuses_are_candidate_failed(status: str) -> None:
    t = trial("a", 1.0, status=status)
    rows = rank_candidates([t], RsiPolicy())
    assert rows[0].reason == "CANDIDATE_FAILED"


def test_ineligible_rows_ordered_after_eligible_by_candidate_id() -> None:
    trials = [
        trial("z", 1.0),
        trial("b", None),
        trial("a", None),
    ]
    rows = rank_candidates(trials, RsiPolicy())
    assert [r.candidate_id for r in rows] == ["z", "a", "b"]
    assert rows[0].eligible is True
    assert rows[1].eligible is False and rows[1].value is None and rows[1].rank is None
    assert rows[2].eligible is False and rows[2].value is None and rows[2].rank is None


# ---------------------------------------------------------------------------
# rank_candidates: validation errors
# ---------------------------------------------------------------------------


def test_duplicate_candidate_id_raises() -> None:
    trials = [trial("a", 1.0), trial("a", 2.0)]
    with pytest.raises(ValueError):
        rank_candidates(trials, RsiPolicy())


def test_empty_candidate_id_raises() -> None:
    trials = [trial("", 1.0)]
    with pytest.raises(ValueError):
        rank_candidates(trials, RsiPolicy())


def test_metrics_not_mapping_raises() -> None:
    t = TrialResult(candidate_id="a", metrics=[("total_return", 1.0)], status="completed")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        rank_candidates([t], RsiPolicy())


@pytest.mark.parametrize(
    "policy_kwargs",
    [
        {"primary_metric": ""},
        {"primary_metric": None},
        {"direction": "ascending"},
        {"max_trials": 0},
        {"max_trials": -1},
        {"max_trials": 1.5},
        {"max_trials": True},
        {"max_no_improvement": 0},
        {"max_no_improvement": -5},
        {"max_no_improvement": 2.0},
        {"tie_breakers": "sharpe"},
        {"tie_breakers": (1, 2)},
        {"tie_breakers": ("sharpe", None)},
    ],
)
def test_invalid_policy_raises(policy_kwargs: dict[str, object]) -> None:
    base = {
        "primary_metric": "total_return",
        "direction": "max",
        "max_trials": None,
        "max_no_improvement": None,
        "target": None,
        "tie_breakers": (),
    }
    base.update(policy_kwargs)
    with pytest.raises(ValueError):
        rank_candidates([trial("a", 1.0)], RsiPolicy(**base))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# select_winner
# ---------------------------------------------------------------------------


def test_select_winner_returns_top_eligible_row() -> None:
    trials = [trial("a", 1.0), trial("b", 3.0)]
    winner = select_winner(trials, RsiPolicy())
    assert winner is not None
    assert winner.candidate_id == "b"
    assert winner.rank == 1


def test_select_winner_returns_none_when_no_eligible() -> None:
    trials = [trial("a", None), TrialResult(candidate_id="b", metrics={}, status="failed")]
    assert select_winner(trials, RsiPolicy()) is None


def test_select_winner_on_empty_trials_returns_none() -> None:
    assert select_winner([], RsiPolicy()) is None


# ---------------------------------------------------------------------------
# should_stop
# ---------------------------------------------------------------------------


def test_should_stop_manual_stop_has_highest_priority() -> None:
    policy = RsiPolicy(max_trials=1, target=0.0)
    history = [trial("a", 1.0)]
    decision = should_stop(history, policy, stopped=True)
    assert decision == StopDecision(True, "MANUAL_STOP")


def test_should_stop_budget_exhausted() -> None:
    policy = RsiPolicy(max_trials=2)
    history = [trial("a", 1.0), trial("b", 1.0)]
    assert should_stop(history, policy) == StopDecision(True, "BUDGET_EXHAUSTED")


def test_should_stop_budget_not_yet_exhausted() -> None:
    policy = RsiPolicy(max_trials=3)
    history = [trial("a", 1.0), trial("b", 1.0)]
    assert should_stop(history, policy) == StopDecision(False, "")


def test_should_stop_target_reached_max_direction() -> None:
    policy = RsiPolicy(direction="max", target=2.0)
    history = [trial("a", 1.0), trial("b", 2.5)]
    assert should_stop(history, policy) == StopDecision(True, "TARGET_REACHED")


def test_should_stop_target_reached_min_direction() -> None:
    policy = RsiPolicy(direction="min", target=2.0)
    history = [trial("a", 3.0), trial("b", 1.5)]
    assert should_stop(history, policy) == StopDecision(True, "TARGET_REACHED")


def test_should_stop_target_none_never_triggers_target_reached() -> None:
    policy = RsiPolicy(direction="max", target=None, max_no_improvement=100)
    history = [trial("a", 1000.0)]
    assert should_stop(history, policy) == StopDecision(False, "")


def test_should_stop_no_improvement_triggers_at_threshold() -> None:
    policy = RsiPolicy(max_no_improvement=2)
    history = [trial("a", 3.0), trial("b", 1.0), trial("c", 2.0)]
    # a establishes best=3 (reset 0); b worse -> count=1; c worse -> count=2 -> stop
    assert should_stop(history, policy) == StopDecision(True, "NO_IMPROVEMENT")


def test_should_stop_no_improvement_resets_on_better_value() -> None:
    policy = RsiPolicy(max_no_improvement=2)
    history = [trial("a", 1.0), trial("b", 0.5), trial("c", 2.0), trial("d", 1.5)]
    # a best=1 (reset 0); b worse -> count=1; c better(2) -> reset 0, best=2;
    # d worse -> count=1; not yet reached threshold of 2
    assert should_stop(history, policy) == StopDecision(False, "")


def test_should_stop_equal_value_does_not_count_as_improvement() -> None:
    policy = RsiPolicy(max_no_improvement=2)
    history = [trial("a", 1.0), trial("b", 1.0), trial("c", 1.0)]
    # a best=1 (reset 0); b equal -> not improvement -> count=1;
    # c equal -> count=2 -> stop
    assert should_stop(history, policy) == StopDecision(True, "NO_IMPROVEMENT")


def test_should_stop_failed_trial_counts_as_no_improvement() -> None:
    policy = RsiPolicy(max_no_improvement=1)
    history = [trial("a", 1.0), trial("b", 1.0, status="failed")]
    # a establishes best, reset 0; b is ineligible -> count=1 -> stop
    assert should_stop(history, policy) == StopDecision(True, "NO_IMPROVEMENT")


def test_should_stop_no_improvement_none_disables_check() -> None:
    policy = RsiPolicy(max_no_improvement=None)
    history = [trial("a", 3.0), trial("b", 1.0), trial("c", 0.5)]
    assert should_stop(history, policy) == StopDecision(False, "")


def test_should_stop_empty_history_no_limits() -> None:
    assert should_stop([], RsiPolicy()) == StopDecision(False, "")


def test_should_stop_priority_budget_over_target_and_no_improvement() -> None:
    policy = RsiPolicy(max_trials=2, target=0.0, max_no_improvement=1)
    history = [trial("a", 5.0), trial("b", 5.0)]
    # target reached and no-improvement both would fire, but budget exhausted wins
    assert should_stop(history, policy) == StopDecision(True, "BUDGET_EXHAUSTED")


def test_should_stop_priority_target_over_no_improvement() -> None:
    policy = RsiPolicy(direction="max", target=1.0, max_no_improvement=1)
    history = [trial("a", 5.0), trial("b", 1.0)]
    # b is worse than a (no improvement count=1 -> would stop), but a already
    # reached target earlier, so TARGET_REACHED should take priority
    assert should_stop(history, policy) == StopDecision(True, "TARGET_REACHED")


@pytest.mark.parametrize("bad_target", [float("nan"), float("inf"), float("-inf")])
def test_should_stop_invalid_target_raises(bad_target: float) -> None:
    policy = RsiPolicy(target=bad_target)
    with pytest.raises(ValueError):
        should_stop([trial("a", 1.0)], policy)


@pytest.mark.parametrize("bad_target", ["not-a-number", True])
def test_should_stop_non_numeric_target_raises(bad_target: object) -> None:
    policy = RsiPolicy(target=bad_target)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        should_stop([trial("a", 1.0)], policy)


@pytest.mark.parametrize("bad_budget", [0, -1, 1.5, True])
def test_should_stop_invalid_max_trials_raises(bad_budget: object) -> None:
    policy = RsiPolicy(max_trials=bad_budget)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        should_stop([trial("a", 1.0)], policy)


@pytest.mark.parametrize("bad_limit", [0, -1, 1.5, True])
def test_should_stop_invalid_max_no_improvement_raises(bad_limit: object) -> None:
    policy = RsiPolicy(max_no_improvement=bad_limit)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        should_stop([trial("a", 1.0)], policy)


def test_should_stop_invalid_policy_checked_before_stop_logic() -> None:
    # even if stopped=True (which would otherwise short circuit), invalid
    # policy fields must still raise before any stop decision is made
    policy = RsiPolicy(direction="bogus")
    with pytest.raises(ValueError):
        should_stop([], policy, stopped=True)


# ---------------------------------------------------------------------------
# dataclass contracts
# ---------------------------------------------------------------------------


def test_trial_result_is_frozen() -> None:
    t = trial("a", 1.0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        t.candidate_id = "b"  # type: ignore[misc]


def test_rsi_policy_is_frozen() -> None:
    p = RsiPolicy()
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.direction = "min"  # type: ignore[misc]


def test_ranking_row_is_frozen() -> None:
    row = RankingRow(candidate_id="a", eligible=True, value=1.0, reason="", rank=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        row.rank = 2  # type: ignore[misc]


def test_stop_decision_is_frozen() -> None:
    decision = StopDecision(stop=False, reason="")
    with pytest.raises(dataclasses.FrozenInstanceError):
        decision.stop = True  # type: ignore[misc]


def test_rank_candidates_value_is_float_type() -> None:
    t = TrialResult(candidate_id="a", metrics={"total_return": 3}, status="completed")
    rows = rank_candidates([t], RsiPolicy())
    assert isinstance(rows[0].value, float)
    assert rows[0].value == 3.0
