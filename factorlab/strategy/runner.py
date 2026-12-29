"""L4 strategy runner: bind inputs, slice folds, select OOS winner via replay, freeze and publish S."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ._util import canonical_json, digest, format_instant, normalise_instant, parse_instant
from .decisions import Decision, DecisionPlan, StrategyCandidate, build_decisions
from .deps import BoundInputs, bind_dependencies
from .errors import StrategyError
from .folds import FoldSlices, FoldWindow, materialize_fold_slices
from .publish import publish_strategy, strategy_tables
from .replay import METRIC_NAMES, ReplayConfig, build_replay_request, evaluate_replay
from .selection import RankingRow, RsiPolicy, TrialResult, rank_candidates, select_winner, should_stop

CANDIDATE_ERROR_CODES = {
    "MISSING_INPUT",
    "UNKNOWN_RULE",
    "UNKNOWN_SIGNAL",
    "MISSING_MODEL",
    "NO_SIGNAL",
    "INVALID_WEIGHTS",
    "RULE_PARAMS",
    "CANDIDATE_INVALID",
    "REPLAY_ERROR",
    "REPLAY_INVALID",
    "REPLAY_MISMATCH",
}


class _CandidateFailure(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class StrategyResult:
    path: Path
    manifest: Mapping[str, object]
    winner: StrategyCandidate
    selection: Mapping[str, object]
    trials: tuple[dict, ...]
    decisions: tuple[Decision, ...]
    replays: tuple[dict, ...]
    metrics: tuple[dict, ...]
    ranking: tuple[RankingRow, ...]


def _config_payload(config: ReplayConfig) -> dict:
    return {
        "initial_cash": float(config.initial_cash),
        "fee_bps": float(config.fee_bps),
        "slippage_bps": float(config.slippage_bps),
        "benchmark": config.benchmark,
        "event_time_col": config.event_time_col,
        "price_col": config.price_col,
        "benchmark_nav": dict(config.benchmark_nav) if config.benchmark_nav is not None else None,
        "splits_by_at": (
            {at: dict(per_sid) for at, per_sid in config.splits_by_at.items()}
            if config.splits_by_at is not None
            else None
        ),
    }


def _policy_payload(policy: RsiPolicy) -> dict:
    return {
        "primary_metric": policy.primary_metric,
        "direction": policy.direction,
        "max_trials": policy.max_trials,
        "max_no_improvement": policy.max_no_improvement,
        "target": policy.target,
        "tie_breakers": list(policy.tie_breakers),
    }


def _candidate_payload(candidate: StrategyCandidate) -> dict:
    return {
        "candidate_id": candidate.candidate_id,
        "rule": candidate.rule,
        "signal": candidate.signal,
        "params": dict(candidate.params),
        "hypothesis": candidate.hypothesis,
        "parent_id": candidate.parent_id,
        "seed": int(candidate.seed),
        "implementation": candidate.implementation,
    }


def _parse_folds(folds: Sequence[FoldWindow], purpose: str) -> list[tuple[FoldWindow, str, str, str]]:
    out: list[tuple[FoldWindow, str, str, str]] = []
    for window in folds:
        if not isinstance(window, FoldWindow):
            raise StrategyError("FOLD_WINDOW", "fold must be a FoldWindow")
        start, end_excl, as_of, _lookback = window.normalised()
        if window.purpose != purpose:
            raise StrategyError(
                "FOLD_WINDOW",
                "unexpected fold purpose",
                context={"fold": window.fold, "purpose": window.purpose},
            )
        out.append((window, start, end_excl, as_of))
    return out


def _max_instant(values: Sequence[str | None]) -> str | None:
    parsed = [parse_instant(value, field="instant") for value in values if value]
    if not parsed:
        return None
    return format_instant(max(parsed))


def _replay_row(
    replay_id: str,
    candidate_id: str,
    fold: str,
    purpose: str,
    request: Mapping[str, object],
    report: Mapping[str, object] | None,
    error: str,
) -> dict:
    request_sha = digest(request)
    if report is None:
        return {
            "replay_id": replay_id,
            "candidate_id": candidate_id,
            "fold": fold,
            "purpose": purpose,
            "request_id": request["request_id"],
            "request_sha256": request_sha,
            "report_sha256": None,
            "status": "failed",
            "error": error or "REPLAY_FAILED",
            "report": None,
            "release_sha256": None,
        }
    release = report.get("release_sha256") or report.get("b_release_sha256")
    if not isinstance(release, str):
        release = None
    return {
        "replay_id": replay_id,
        "candidate_id": candidate_id,
        "fold": fold,
        "purpose": purpose,
        "request_id": request["request_id"],
        "request_sha256": request_sha,
        "report_sha256": digest(report),
        "status": "ok",
        "error": "",
        "report": canonical_json(dict(report)),
        "release_sha256": release,
    }


def _metric_rows(
    candidate_id: str,
    fold: str,
    purpose: str,
    replay_id: str,
    report: Mapping[str, object],
) -> list[dict]:
    rows: list[dict] = []
    for name in METRIC_NAMES:
        raw = report.get(name)
        value = float(raw) if raw is not None else None
        rows.append(
            {
                "candidate_id": candidate_id,
                "fold": fold,
                "purpose": purpose,
                "name": name,
                "value": value,
                "reason": "" if value is not None else "MISSING",
                "replay_id": replay_id,
            }
        )
    return rows


def _aggregate(plans: Sequence[tuple]) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for name in METRIC_NAMES:
        values = [float(entry[4][name]) for entry in plans if entry[4].get(name) is not None]
        out[name] = sum(values) / len(values) if values else None
    return out


def run_strategy(
    *,
    root: str | Path,
    name: str,
    version: str,
    dataset: str | Path,
    factor: str | Path | None = None,
    model: str | Path | None = None,
    candidates: Sequence[StrategyCandidate],
    search_folds: Sequence[FoldWindow],
    decision_folds: Sequence[FoldWindow] = (),
    replay,
    work_dir: str | Path,
    config: ReplayConfig | None = None,
    policy: RsiPolicy | None = None,
    run_id: str = "l4",
    layer: str = "strategy",
    frozen_at: str | None = None,
    stopped: bool = False,
    registry: Mapping[str, object] | None = None,
    artifacts=None,
    slices=None,
) -> StrategyResult:
    """Run L4 OOS RSI selection, freeze the winner's decisions and publish the S artifact."""
    config = config or ReplayConfig()
    if not isinstance(config, ReplayConfig):
        raise StrategyError("INVALID_CONFIG", "ReplayConfig is required")
    policy = policy or RsiPolicy()
    should_stop((), policy)  # validates policy early (ValueError on invalid policy)
    if not isinstance(name, str) or not name or not isinstance(version, str) or not version:
        raise StrategyError("ARTIFACT_SCHEMA", "name and version are required")
    if not isinstance(run_id, str) or not run_id or not isinstance(layer, str) or not layer:
        raise StrategyError("SLICE_ERROR", "run_id and layer are required")
    if not callable(replay):
        raise StrategyError("INVALID_CONFIG", "replay callback is required")

    candidate_list = list(candidates)
    if not candidate_list:
        raise StrategyError("CANDIDATE_INVALID", "at least one candidate is required")
    seen_candidates: set[str] = set()
    for candidate in candidate_list:
        if not isinstance(candidate, StrategyCandidate) or not isinstance(candidate.candidate_id, str) or not candidate.candidate_id:
            raise StrategyError("CANDIDATE_INVALID", "candidate requires a non-empty candidate_id")
        if candidate.candidate_id in seen_candidates:
            raise StrategyError("KEY_AMBIGUOUS", "duplicate candidate_id", context={"candidate_id": candidate.candidate_id})
        seen_candidates.add(candidate.candidate_id)

    search_windows = _parse_folds(list(search_folds), "search")
    if not search_windows:
        raise StrategyError("FOLD_WINDOW", "at least one search fold is required")
    decision_windows = _parse_folds(list(decision_folds), "decision")
    fold_names = [window.fold for window, _, _, _ in search_windows] + [
        window.fold for window, _, _, _ in decision_windows
    ]
    if len(fold_names) != len(set(fold_names)):
        raise StrategyError("FOLD_WINDOW", "fold ids must be unique across search and decision windows")

    bound: BoundInputs = bind_dependencies(dataset, factor=factor, model=model, artifacts=artifacts)
    strategy_version = f"{name}@{version}"
    config_digest = digest(_config_payload(config))
    input_digest = digest({"releases": {role: bound.releases[role] for role in sorted(bound.releases)}})
    selection_through = format_instant(
        max(parse_instant(end_excl, field="end_excl") for _, _, end_excl, _ in search_windows)
    )
    frozen_at_norm = (
        normalise_instant(frozen_at, field="frozen_at") if frozen_at is not None else selection_through
    )
    selection_cutoff = parse_instant(selection_through, field="selection_through")
    for window, start, _end, _as_of in decision_windows:
        if parse_instant(start, field="start") <= selection_cutoff:
            raise StrategyError(
                "NOT_INDEPENDENT",
                "decision fold must start strictly after search selection cutoff",
                context={"fold": window.fold},
            )
    frozen_dt = parse_instant(frozen_at_norm, field="frozen_at")
    if frozen_dt < selection_cutoff:
        raise StrategyError(
            "FROZEN_AT",
            "frozen_at must not precede selection_through",
            context={"field": "frozen_at"},
        )
    for window, start, _end, _as_of in decision_windows:
        if frozen_dt >= parse_instant(start, field="start"):
            raise StrategyError(
                "FROZEN_AT",
                "frozen_at must be strictly before decision fold start",
                context={"fold": window.fold},
            )

    work = Path(work_dir)
    search_slices: list[tuple[FoldWindow, FoldSlices]] = []
    for window, _start, _end, _as_of in search_windows:
        search_slices.append(
            (
                window,
                materialize_fold_slices(
                    bound,
                    window,
                    dest=work / "search" / window.fold,
                    run=run_id,
                    layer=layer,
                    slices=slices,
                ),
            )
        )

    history: list[TrialResult] = []
    interim_trials: list[dict] = []
    evaluations: dict[str, dict] = {}
    all_metrics: list[dict] = []
    all_replays: list[dict] = []
    stop_reason = ""

    for candidate in candidate_list:
        decision = should_stop(history, policy, stopped=stopped)
        if decision.stop:
            stop_reason = decision.reason
            break
        local_replays: list[dict] = []
        local_metrics: list[dict] = []
        plans: list[tuple] = []
        failure_code: str | None = None
        try:
            for window, fold_slices in search_slices:
                start = window.normalised()[0]
                try:
                    plan: DecisionPlan = build_decisions(
                        fold_slices,
                        candidate,
                        eval_start=start,
                        strategy_version=strategy_version,
                        registry=registry,
                        event_time_col=config.event_time_col,
                    )
                    request = build_replay_request(
                        plan.decisions,
                        fold_slices,
                        candidate_id=candidate.candidate_id,
                        fold=window.fold,
                        purpose="search",
                        config=config,
                        config_sha256=config_digest,
                        strategy_version=strategy_version,
                    )
                except StrategyError as exc:
                    if exc.code in CANDIDATE_ERROR_CODES:
                        raise _CandidateFailure(exc.code) from exc
                    raise
                replay_id = "rep_" + digest(
                    {
                        "candidate_id": candidate.candidate_id,
                        "fold": window.fold,
                        "purpose": "search",
                        "request_id": request["request_id"],
                    }
                )[:16]
                try:
                    report = evaluate_replay(replay, request)
                except StrategyError as exc:
                    if exc.code in ("REPLAY_ERROR", "REPLAY_INVALID", "REPLAY_MISMATCH"):
                        local_replays.append(
                            _replay_row(replay_id, candidate.candidate_id, window.fold, "search", request, None, exc.code)
                        )
                        raise _CandidateFailure(exc.code) from exc
                    raise
                local_replays.append(
                    _replay_row(replay_id, candidate.candidate_id, window.fold, "search", request, report, "")
                )
                local_metrics.extend(
                    _metric_rows(candidate.candidate_id, window.fold, "search", replay_id, report)
                )
                plans.append((window, fold_slices, plan, request, report, replay_id))
        except _CandidateFailure as exc:
            failure_code = exc.code
        fit_through = _max_instant([entry[2].fit_through for entry in plans])
        if failure_code is None:
            aggregate = _aggregate(plans)
            trial_result = TrialResult(candidate.candidate_id, aggregate, status="completed", reason="")
        else:
            aggregate = {}
            trial_result = TrialResult(candidate.candidate_id, {}, status="failed", reason=failure_code)
        history.append(trial_result)
        all_replays.extend(local_replays)
        all_metrics.extend(local_metrics)
        evaluations[candidate.candidate_id] = {"plans": plans, "metrics": aggregate}
        interim_trials.append(
            {
                "candidate": candidate,
                "failure": failure_code,
                "fit_through": fit_through,
                "decision_count": sum(len(entry[2].decisions) for entry in plans),
                "replay_count": len(local_replays),
            }
        )

    final_stop = should_stop(history, policy, stopped=stopped)
    if not stop_reason and final_stop.stop:
        stop_reason = final_stop.reason
    ranking = rank_candidates(history, policy)
    winner_row = select_winner(history, policy)
    if winner_row is None:
        failures = {item["candidate"].candidate_id: item["failure"] for item in interim_trials if item["failure"]}
        raise StrategyError("NO_ELIGIBLE_CANDIDATE", "no candidate has an eligible OOS result", context={"failures": failures})
    winner_candidate = next(candidate for candidate in candidate_list if candidate.candidate_id == winner_row.candidate_id)

    decision_slices: list[tuple[FoldWindow, FoldSlices]] = []
    decision_plans: list[tuple] = []
    winner_interim = next(item for item in interim_trials if item["candidate"].candidate_id == winner_candidate.candidate_id)
    for window, start, _end, _as_of in decision_windows:
        fold_slices = materialize_fold_slices(
            bound,
            window,
            dest=work / "decision" / window.fold,
            run=run_id,
            layer=layer,
            slices=slices,
        )
        decision_slices.append((window, fold_slices))
        plan = build_decisions(
            fold_slices,
            winner_candidate,
            eval_start=start,
            strategy_version=strategy_version,
            registry=registry,
            event_time_col=config.event_time_col,
        )
        request = build_replay_request(
            plan.decisions,
            fold_slices,
            candidate_id=winner_candidate.candidate_id,
            fold=window.fold,
            purpose="decision",
            config=config,
            config_sha256=config_digest,
            strategy_version=strategy_version,
        )
        replay_id = "rep_" + digest(
            {
                "candidate_id": winner_candidate.candidate_id,
                "fold": window.fold,
                "purpose": "decision",
                "request_id": request["request_id"],
            }
        )[:16]
        try:
            report = evaluate_replay(replay, request)
        except StrategyError as exc:
            all_replays.append(
                _replay_row(replay_id, winner_candidate.candidate_id, window.fold, "decision", request, None, exc.code)
            )
            raise
        all_replays.append(
            _replay_row(replay_id, winner_candidate.candidate_id, window.fold, "decision", request, report, "")
        )
        all_metrics.extend(
            _metric_rows(winner_candidate.candidate_id, window.fold, "decision", replay_id, report)
        )
        decision_plans.append((window, fold_slices, plan, request, report, replay_id))
    winner_interim["decision_count"] += sum(len(entry[2].decisions) for entry in decision_plans)
    winner_interim["replay_count"] += len(decision_plans)

    winner_decisions: list[Decision] = []
    for entry in evaluations[winner_candidate.candidate_id]["plans"] + decision_plans:
        winner_decisions.extend(entry[2].decisions)
    seen_decision_ids: set[str] = set()
    for decision in winner_decisions:
        if decision.decision_id in seen_decision_ids:
            raise StrategyError("KEY_AMBIGUOUS", "duplicate decision_id", context={"decision_id": decision.decision_id})
        seen_decision_ids.add(decision.decision_id)

    rank_by_candidate: dict[str, RankingRow] = {row.candidate_id: row for row in ranking}
    final_trials: list[dict] = []
    for item in interim_trials:
        candidate = item["candidate"]
        rank_row = rank_by_candidate[candidate.candidate_id]
        if candidate.candidate_id == winner_candidate.candidate_id:
            status, reason, rank_value = "selected", "SELECTED", winner_row.rank
        elif item["failure"] is not None:
            status, reason, rank_value = "failed", str(item["failure"]), None
        elif rank_row.eligible:
            status, reason, rank_value = "eliminated", "NOT_BEST", rank_row.rank
        else:
            status, reason, rank_value = "eliminated", rank_row.reason, None
        final_trials.append(
            {
                "trial_id": f"trial:{candidate.candidate_id}",
                "candidate_id": candidate.candidate_id,
                "parent_id": candidate.parent_id,
                "hypothesis": candidate.hypothesis,
                "rule": candidate.rule,
                "signal": candidate.signal,
                "params": canonical_json(dict(candidate.params)),
                "implementation": candidate.implementation,
                "seed": int(candidate.seed),
                "input_digest": input_digest,
                "folds": canonical_json([window.fold for window, _ in search_slices]),
                "status": status,
                "reason": reason,
                "rank": rank_value,
                "fit_through": item["fit_through"],
                "selection_through": selection_through,
                "frozen_at": frozen_at_norm,
                "decision_count": item["decision_count"],
                "replay_count": item["replay_count"],
            }
        )

    independent_folds = [window.fold for window, _ in decision_slices]
    independent_evaluated = 1 if decision_slices else 0
    selection_row = {
        "selection_id": "sel_"
        + digest(
            {
                "strategy_version": strategy_version,
                "candidate_id": winner_candidate.candidate_id,
                "primary_metric": policy.primary_metric,
                "metric_value": winner_row.value,
                "trial_count": len(history),
            }
        )[:16],
        "strategy_version": strategy_version,
        "candidate_id": winner_candidate.candidate_id,
        "primary_metric": policy.primary_metric,
        "direction": policy.direction,
        "metric_value": winner_row.value,
        "trial_count": len(history),
        "failed_count": sum(1 for trial in history if trial.status != "completed"),
        "stop_reason": stop_reason,
        "selection_through": selection_through,
        "frozen_at": frozen_at_norm,
        "policy": canonical_json(_policy_payload(policy)),
        "ranking": canonical_json(
            [
                {
                    "candidate_id": row.candidate_id,
                    "eligible": row.eligible,
                    "value": row.value,
                    "reason": row.reason,
                    "rank": row.rank,
                }
                for row in ranking
            ]
        ),
        "independent_evaluated": independent_evaluated,
        "independent_folds": canonical_json(independent_folds),
        "note": "search metrics are selection results; decision folds evaluated after freeze"
        if independent_evaluated
        else "search metrics are selection results; no independent folds evaluated",
    }

    fold_rows: list[dict] = []
    for window, fold_slices in search_slices + decision_slices:
        fold_rows.append(
            {
                "fold": fold_slices.fold,
                "purpose": fold_slices.purpose,
                "start": fold_slices.start,
                "end_excl": fold_slices.end_excl,
                "as_of": fold_slices.as_of,
                "row_counts": canonical_json(
                    {table: len(rows) for table, rows in sorted(fold_slices.rows.items())}
                ),
            }
        )

    strategy_config_sha = digest(
        {"candidate": _candidate_payload(winner_candidate), "replay": _config_payload(config)}
    )
    tables = strategy_tables(
        strategy_version=strategy_version,
        name=name,
        version=version,
        winner=winner_candidate,
        config_sha256=strategy_config_sha,
        selection=selection_row,
        trials=final_trials,
        folds=fold_rows,
        decisions=winner_decisions,
        metrics=all_metrics,
        replays=all_replays,
    )
    path, manifest = publish_strategy(
        root=root,
        name=name,
        version=version,
        tables=tables,
        inputs=bound.references,
        artifacts=artifacts,
    )
    return StrategyResult(
        path=path,
        manifest=manifest,
        winner=winner_candidate,
        selection=selection_row,
        trials=tuple(final_trials),
        decisions=tuple(winner_decisions),
        replays=tuple(all_replays),
        metrics=tuple(all_metrics),
        ranking=tuple(ranking),
    )
