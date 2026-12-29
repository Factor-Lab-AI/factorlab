"""Layer-local L3 RSI loop and visibility-bounded candidate selection."""

from __future__ import annotations

import copy
import json
import math
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .causal import format_instant, parse_instant


@dataclass(frozen=True, slots=True)
class Candidate:
    candidate_id: str
    parent: str | None
    hypothesis: str
    params: Mapping[str, Any]
    plugin: str
    plugin_version: str
    implementation_sha256: str
    seed: int
    inputs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CandidateResult:
    candidate_id: str
    metrics: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    failure: str = ""


def _candidate_dict(candidate: Candidate) -> dict[str, Any]:
    return {
        "candidate_id": candidate.candidate_id,
        "parent": candidate.parent,
        "hypothesis": candidate.hypothesis,
        "params": dict(candidate.params),
        "plugin": candidate.plugin,
        "plugin_version": candidate.plugin_version,
        "implementation_sha256": candidate.implementation_sha256,
        "seed": candidate.seed,
        "inputs": list(candidate.inputs),
    }


def initial_state(*, run_id: str, budget: int, seed: int) -> dict[str, Any]:
    """Create an empty JSON-serializable L3 RSI state."""
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("INVALID_RUN_ID")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
        raise ValueError("INVALID_BUDGET")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("INVALID_SEED")
    return {
        "run_id": run_id,
        "budget": budget,
        "seed": seed,
        "stopped": False,
        "stop_reason": None,
        "used": 0,
        "history": [],
        "selection": [],
    }


def _persist(state: Mapping[str, Any], state_path: str | Path) -> None:
    target = Path(state_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, allow_nan=False, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(temporary, target)


def stop(state: Mapping[str, Any], reason: str = "STOPPED") -> dict[str, Any]:
    stopped = copy.deepcopy(dict(state))
    stopped["stopped"] = True
    stopped["stop_reason"] = reason
    return stopped


def resume(state: Mapping[str, Any]) -> dict[str, Any]:
    reopened = copy.deepcopy(dict(state))
    reopened["stopped"] = False
    reopened["stop_reason"] = None
    return reopened


def run_rsi(
    state: Mapping[str, Any],
    *,
    proposer: Callable[[int, list[dict[str, Any]]], Candidate | None],
    evaluator: Callable[[Candidate, list[dict[str, Any]]], CandidateResult],
    stop_condition: Callable[[dict[str, Any]], bool | str] | None = None,
    selector: Callable[[int, list[dict[str, Any]]], Iterable[Mapping[str, Any]] | None] | None = None,
    state_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run or resume L3 RSI until budget exhaustion, stop or no candidate."""
    work: dict[str, Any] = copy.deepcopy(dict(state))
    work.setdefault("history", [])
    work.setdefault("selection", [])
    work.setdefault("stopped", False)
    work.setdefault("stop_reason", None)
    if isinstance(work.get("budget"), bool) or not isinstance(work.get("budget"), int) or work["budget"] < 0:
        raise ValueError("INVALID_BUDGET")
    while True:
        if work["stopped"]:
            break
        if work["used"] >= work["budget"]:
            work["stop_reason"] = "BUDGET_EXHAUSTED"
            break
        used = work["used"]
        snapshot = copy.deepcopy(work["history"])
        candidate = proposer(used, snapshot)
        if candidate is None:
            work["stop_reason"] = "NO_CANDIDATES"
            break
        if not isinstance(candidate, Candidate):
            raise ValueError("INVALID_CANDIDATE")
        if any(row["candidate"]["candidate_id"] == candidate.candidate_id for row in work["history"]):
            raise ValueError("DUPLICATE_CANDIDATE")
        metrics: list[dict[str, Any]] = []
        failure = ""
        try:
            result = evaluator(candidate, copy.deepcopy(snapshot))
            if not isinstance(result, CandidateResult):
                raise TypeError("INVALID_RESULT")
            if result.candidate_id != candidate.candidate_id:
                raise ValueError("CANDIDATE_MISMATCH")
            metrics = copy.deepcopy(list(result.metrics))
            failure = result.failure
        except Exception as exc:
            failure = f"{type(exc).__name__}: {exc}"
        row = {
            "candidate": _candidate_dict(candidate),
            "round": used,
            "metrics": metrics,
            "failure": failure,
            "elimination_reason": "",
        }
        work["history"].append(row)
        work["used"] = used + 1
        if selector is not None:
            selection_rows = selector(used, copy.deepcopy(work["history"])) or []
            for raw in selection_rows:
                selection_row = copy.deepcopy(dict(raw))
                selection_row["round"] = used
                work["selection"].append(selection_row)
                target = selection_row.get("candidate_id")
                for entry in work["history"]:
                    if entry["candidate"]["candidate_id"] != target:
                        continue
                    if selection_row.get("selected"):
                        entry["elimination_reason"] = ""
                    elif selection_row.get("reason"):
                        entry["elimination_reason"] = str(selection_row["reason"])
        if stop_condition is not None:
            decision = stop_condition(copy.deepcopy(work))
            if decision:
                work["stopped"] = True
                work["stop_reason"] = decision if isinstance(decision, str) else "STOP_CONDITION"
        if state_path is not None:
            _persist(work, state_path)
        if work["stopped"]:
            break
    if state_path is not None:
        _persist(work, state_path)
    return work


def select_candidate(
    metrics: Iterable[Mapping[str, Any]],
    *,
    candidates: Sequence[Mapping[str, Any]],
    output: str,
    metric_name: str,
    selection_through: str,
    default: str,
) -> dict[str, Any]:
    """Choose the best candidate using only metrics known at ``selection_through``."""
    cutoff = parse_instant(selection_through)
    order = [
        str(candidate["trial_id"])
        for candidate in candidates
        if candidate.get("output") == output
    ]
    visible: dict[str, list[float]] = {trial: [] for trial in order}
    observed: list[Any] = []
    for row in metrics:
        if row.get("output") != output or row.get("metric") != metric_name:
            continue
        trial = row.get("trial")
        if trial not in visible:
            continue
        value = row.get("value")
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        number = float(value)
        if not math.isfinite(number):
            continue
        known = row.get("known_at")
        if not known:
            continue
        moment = parse_instant(known)
        if moment > cutoff:
            continue
        visible[trial].append(number)
        observed.append(moment)
    best_trial: str | None = None
    best_value: float | None = None
    for trial in order:
        values = visible[trial]
        if not values:
            continue
        mean = sum(values) / len(values)
        if best_value is None or mean > best_value:
            best_trial, best_value = trial, mean
    if best_trial is None:
        return {
            "trial_id": default,
            "reason": "DEFAULT",
            "metric_name": metric_name,
            "metric_value": None,
            "observed_through": None,
        }
    return {
        "trial_id": best_trial,
        "reason": "SELECTED_VISIBLE_METRIC",
        "metric_name": metric_name,
        "metric_value": best_value,
        "observed_through": format_instant(max(observed)) if observed else None,
    }
