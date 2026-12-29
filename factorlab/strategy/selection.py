"""Pure RSI candidate selection logic: ranking, winner choice and stop rules."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

_VALID_DIRECTIONS = ("max", "min")
_INELIGIBLE_CANDIDATE_FAILED = "CANDIDATE_FAILED"
_INELIGIBLE_METRIC_MISSING = "METRIC_MISSING"
_INELIGIBLE_METRIC_NON_FINITE = "METRIC_NON_FINITE"


@dataclass(frozen=True, slots=True)
class RsiPolicy:
    primary_metric: str = "total_return"
    direction: str = "max"
    max_trials: int | None = None
    max_no_improvement: int | None = None
    target: float | None = None
    tie_breakers: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TrialResult:
    candidate_id: str
    metrics: Mapping[str, float | None]
    status: str = "completed"
    reason: str = ""


@dataclass(frozen=True, slots=True)
class RankingRow:
    candidate_id: str
    eligible: bool
    value: float | None
    reason: str
    rank: int | None


@dataclass(frozen=True, slots=True)
class StopDecision:
    stop: bool
    reason: str


def _is_finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def _validate_policy(policy: RsiPolicy) -> None:
    if not isinstance(policy.primary_metric, str) or not policy.primary_metric:
        raise ValueError("primary_metric must be a non-empty string")
    if policy.direction not in _VALID_DIRECTIONS:
        raise ValueError("direction must be 'max' or 'min'")
    for name in ("max_trials", "max_no_improvement"):
        value = getattr(policy, name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name} must be None or a positive integer")
    if policy.target is not None and not _is_finite_number(policy.target):
        raise ValueError("target must be None or a finite real number")
    if not isinstance(policy.tie_breakers, (tuple, list)):
        raise ValueError("tie_breakers must be a sequence of strings")
    for item in policy.tie_breakers:
        if not isinstance(item, str):
            raise ValueError("tie_breakers elements must all be strings")


def _validate_trials(trials: Sequence[TrialResult]) -> None:
    seen: set[str] = set()
    for t in trials:
        if not isinstance(t.candidate_id, str) or not t.candidate_id:
            raise ValueError("candidate_id must be a non-empty string")
        if t.candidate_id in seen:
            raise ValueError(f"duplicate candidate_id: {t.candidate_id!r}")
        seen.add(t.candidate_id)
        if not isinstance(t.metrics, Mapping):
            raise ValueError("metrics must be a mapping")


def _eligibility(trial: TrialResult, metric_name: str) -> tuple[bool, str, float | None]:
    if trial.status != "completed":
        return False, _INELIGIBLE_CANDIDATE_FAILED, None
    if metric_name not in trial.metrics or trial.metrics[metric_name] is None:
        return False, _INELIGIBLE_METRIC_MISSING, None
    value = trial.metrics[metric_name]
    if not _is_finite_number(value):
        return False, _INELIGIBLE_METRIC_NON_FINITE, None
    return True, "", float(value)


def _tie_break_key(trial: TrialResult, tie_breakers: tuple[str, ...], direction: str) -> tuple[float, ...]:
    sign = -1.0 if direction == "max" else 1.0
    key: list[float] = []
    for name in tie_breakers:
        raw = trial.metrics.get(name) if isinstance(trial.metrics, Mapping) else None
        if _is_finite_number(raw):
            # better values sort first (ascending); flip sign for "max"
            key.append(sign * float(raw))
        else:
            # missing/non-finite values are worst -> sort last
            key.append(math.inf)
    return tuple(key)


def rank_candidates(trials: Iterable[TrialResult], policy: RsiPolicy) -> tuple[RankingRow, ...]:
    _validate_policy(policy)
    trial_list = list(trials)
    _validate_trials(trial_list)

    eligible_entries: list[tuple[TrialResult, float]] = []
    ineligible_rows: list[RankingRow] = []

    for t in trial_list:
        is_eligible, reason, value = _eligibility(t, policy.primary_metric)
        if is_eligible:
            eligible_entries.append((t, value))  # type: ignore[arg-type]
        else:
            ineligible_rows.append(
                RankingRow(candidate_id=t.candidate_id, eligible=False, value=None, reason=reason, rank=None)
            )

    primary_sign = -1.0 if policy.direction == "max" else 1.0

    def sort_key(entry: tuple[TrialResult, float]) -> tuple[float, tuple[float, ...], str]:
        t, value = entry
        return (
            primary_sign * value,
            _tie_break_key(t, policy.tie_breakers, policy.direction),
            t.candidate_id,
        )

    eligible_entries.sort(key=sort_key)

    eligible_rows = [
        RankingRow(candidate_id=t.candidate_id, eligible=True, value=value, reason="", rank=i)
        for i, (t, value) in enumerate(eligible_entries, start=1)
    ]
    ineligible_rows.sort(key=lambda row: row.candidate_id)

    return tuple(eligible_rows) + tuple(ineligible_rows)


def select_winner(trials: Iterable[TrialResult], policy: RsiPolicy) -> RankingRow | None:
    for row in rank_candidates(trials, policy):
        if row.eligible:
            return row
    return None


def should_stop(history: Sequence[TrialResult], policy: RsiPolicy, *, stopped: bool = False) -> StopDecision:
    _validate_policy(policy)

    if stopped:
        return StopDecision(True, "MANUAL_STOP")

    if policy.max_trials is not None and len(history) >= policy.max_trials:
        return StopDecision(True, "BUDGET_EXHAUSTED")

    best: float | None = None
    no_improvement_count = 0

    for t in history:
        is_eligible, _, value = _eligibility(t, policy.primary_metric)
        if is_eligible:
            improved = best is None or (
                value > best if policy.direction == "max" else value < best  # type: ignore[operator]
            )
            if improved:
                best = value
                no_improvement_count = 0
            else:
                no_improvement_count += 1
        else:
            no_improvement_count += 1

    target_reached = policy.target is not None and best is not None and (
        best >= policy.target if policy.direction == "max" else best <= policy.target
    )
    if target_reached:
        return StopDecision(True, "TARGET_REACHED")

    if policy.max_no_improvement is not None and no_improvement_count >= policy.max_no_improvement:
        return StopDecision(True, "NO_IMPROVEMENT")

    return StopDecision(False, "")
