"""L4 point-in-time decision builder: only visible OOS signals become target weights."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from ._util import digest, format_instant, parse_instant
from .deps import check_factor_timing, check_prediction_timing
from .errors import StrategyError
from .folds import FoldSlices
from .rules import get_rule, validate_weights


@dataclass(frozen=True, slots=True)
class StrategyCandidate:
    candidate_id: str
    rule: str
    signal: str = "model"
    params: Mapping[str, object] = field(default_factory=dict)
    hypothesis: str = ""
    parent_id: str | None = None
    seed: int = 0
    implementation: str = "factorlab.strategy.rules.v1"


@dataclass(frozen=True, slots=True)
class Decision:
    decision_id: str
    fold: str
    purpose: str
    at: str
    weights: Mapping[str, float]
    reason: str
    earliest_execution_at: str | None


@dataclass(frozen=True, slots=True)
class DecisionPlan:
    decisions: tuple[Decision, ...]
    excluded: tuple[dict, ...]
    selection_through: str | None
    fit_through: str | None


def parse_signal(signal: object) -> tuple[str, str | None]:
    if not isinstance(signal, str) or not signal:
        raise StrategyError("UNKNOWN_SIGNAL", "signal must be non-empty text")
    if signal == "members":
        return "members", None
    if signal == "model":
        return "model", None
    if signal.startswith("model:") and signal[6:]:
        return "model", signal[6:]
    if signal.startswith("factor:") and signal[7:]:
        return "factor", signal[7:]
    raise StrategyError("UNKNOWN_SIGNAL", "unsupported signal specification", context={"signal": signal})


def _row_columns(slices: FoldSlices, table: str) -> tuple[str, ...]:
    columns = slices.columns.get(table)
    if columns:
        return tuple(columns)
    rows = slices.rows.get(table, ())
    if rows:
        return tuple(rows[0].keys())
    return ()


def _resolve_event_time_col(slices: FoldSlices, event_time_col: str = "open_at") -> str:
    columns = _row_columns(slices, "bars")
    if event_time_col in columns:
        return event_time_col
    if event_time_col == "open_at" and "bar_end" in columns:
        return "bar_end"
    raise StrategyError(
        "COLUMN_MISSING",
        "bar execution-time column is missing",
        context={"table": "bars", "column": event_time_col},
    )


def _market_event_times(slices: FoldSlices, event_time_col: str = "open_at") -> tuple[str, ...]:
    column = _resolve_event_time_col(slices, event_time_col)
    times: set[str] = set()
    table = "execution" if column == "open_at" and "execution" in slices.rows else "bars"
    for raw in slices.rows.get(table, ()):
        value = raw.get(column)
        if value is None:
            continue
        times.add(format_instant(parse_instant(value, field=column)))
    return tuple(sorted(times))


def _next_event(times: Sequence[str], at: str) -> str | None:
    at_dt = parse_instant(at)
    for value in times:
        if parse_instant(value) > at_dt:
            return value
    return None


def _bound(value: object, *, field: str) -> tuple[str, object]:
    if value is None or value == "":
        return ("open", None)
    if not isinstance(value, str):
        raise StrategyError("TIME_META", "membership bound must be text", context={"field": field})
    if len(value) == 10:
        try:
            return ("date", date.fromisoformat(value))
        except ValueError as exc:
            raise StrategyError("TIME_META", "invalid membership date", context={"field": field}) from exc
    return ("instant", parse_instant(value, field=field))


def _bound_le(bound: tuple[str, object], at_dt: datetime) -> bool:
    kind, value = bound
    if kind == "date":
        return value <= at_dt.date()
    return value <= at_dt


def _bound_gt(bound: tuple[str, object], at_dt: datetime) -> bool:
    kind, value = bound
    if kind == "date":
        return at_dt.date() < value
    return at_dt < value


def _active_members(slices: FoldSlices, at_dt: datetime) -> set[str] | None:
    if "membership" not in slices.rows:
        return None
    latest: dict[tuple[str, str], tuple[datetime, dict]] = {}
    for raw in slices.rows["membership"]:
        row = dict(raw)
        sid = row.get("sid")
        if not isinstance(sid, str) or not sid:
            raise StrategyError("ARTIFACT_SCHEMA", "membership row requires sid", context={"field": "sid"})
        available = parse_instant(row.get("available_at"), field="available_at")
        if available > at_dt:
            continue
        start_key = str(row.get("start"))
        key = (sid, start_key)
        previous = latest.get(key)
        if previous is None or available > previous[0]:
            latest[key] = (available, row)
    active: set[str] = set()
    for (sid, _), (_, row) in latest.items():
        start = _bound(row.get("start"), field="start")
        end = _bound(row.get("end_excl"), field="end_excl")
        if _bound_le(start, at_dt) and (end[0] == "open" or _bound_gt(end, at_dt)):
            active.add(sid)
    return active


def _window(slices: FoldSlices) -> tuple[datetime, datetime]:
    return parse_instant(slices.start, field="start"), parse_instant(slices.end_excl, field="end_excl")


def _model_groups(
    slices: FoldSlices,
    selector: str | None,
    eval_start: str,
    excluded: list[dict],
) -> tuple[list[tuple[str, list[tuple[str, float]]]], datetime | None]:
    if "prediction" not in slices.rows:
        raise StrategyError("MISSING_INPUT", "prediction slice is required", context={"signal": "model"})
    columns = _row_columns(slices, "prediction")
    rows = list(slices.rows["prediction"])
    if selector is not None:
        if "model" not in columns:
            raise StrategyError("MISSING_MODEL", "prediction table has no model column", context={"model": selector})
        rows = [row for row in rows if row.get("model") == selector]
        if not rows:
            raise StrategyError("NO_SIGNAL", "no prediction rows for model", context={"model": selector})
    if "entity_kind" in columns or "output" in columns:
        # Older releases encode the grain in the output label.
        field, expected = (("entity_kind", "security") if "entity_kind" in columns
                           else ("output", "security_score"))
        security = []
        for row in rows:
            if row.get(field) == expected:
                security.append(row)
            else:
                excluded.append(
                    {
                        "sid": row.get("sid"),
                        "signal_at": row.get("signal_at"),
                        "reason": "NON_SECURITY_OUTPUT",
                    }
                )
        rows = security
        if not rows:
            raise StrategyError("NO_SIGNAL", "no security-level prediction rows", context={"signal": "model"})
    if selector is None:
        models = {row.get("model") for row in rows if row.get("model") is not None}
        if len(models) > 1:
            raise StrategyError("KEY_AMBIGUOUS", "multiple models present; specify model:<name>", context={"models": sorted(models)})
    audit = check_prediction_timing(rows, eval_start=eval_start, require_oos=True)
    excluded.extend(dict(item) for item in audit.excluded)
    start_dt, end_dt = _window(slices)
    grouped: dict[str, list[dict]] = {}
    fit_latest: datetime | None = None
    for row in audit.accepted:
        signal_dt = parse_instant(row["signal_at"], field="signal_at")
        parse_instant(row["available_at"], field="available_at")
        key = format_instant(signal_dt)
        grouped.setdefault(key, []).append(row)
        fit_dt = parse_instant(row["fit_through"], field="fit_through")
        if fit_latest is None or fit_dt > fit_latest:
            fit_latest = fit_dt
    out: list[tuple[str, list[tuple[str, float]]]] = []
    for _signal_key, group in sorted(grouped.items()):
        signal_dt = parse_instant(group[0]["signal_at"], field="signal_at")
        available_latest = max(parse_instant(row["available_at"], field="available_at") for row in group)
        decision_dt = max(signal_dt, available_latest)
        if not (start_dt <= decision_dt < end_dt):
            for row in group:
                excluded.append(
                    {
                        "sid": row.get("sid"),
                        "signal_at": format_instant(signal_dt),
                        "reason": "OUT_OF_WINDOW",
                    }
                )
            continue
        values: list[tuple[str, float]] = []
        seen: set[str] = set()
        for row in group:
            sid = row["sid"]
            if sid in seen:
                raise StrategyError(
                    "KEY_AMBIGUOUS",
                    "duplicate sid at decision time",
                    context={"sid": sid, "at": format_instant(decision_dt)},
                )
            seen.add(sid)
            values.append((sid, float(row["score"])))
        out.append((format_instant(decision_dt), values))
    return out, fit_latest


def _factor_cross_sections(
    slices: FoldSlices,
    name: str,
    excluded: list[dict],
) -> tuple[list[tuple[str, list[tuple[str, float | None]]]], None]:
    if "factor_value" not in slices.rows:
        raise StrategyError("MISSING_INPUT", "factor_value slice is required", context={"signal": f"factor:{name}"})
    rows = list(slices.rows["factor_value"])
    audit = check_factor_timing(rows)
    excluded.extend(dict(item) for item in audit.excluded)
    matching: list[dict] = []
    for row in audit.accepted:
        if row.get("name") != name:
            continue
        signal_dt = parse_instant(row["signal_at"], field="signal_at")
        available_dt = parse_instant(row["available_at"], field="available_at")
        matching.append(
            {
                **row,
                "_signal_dt": signal_dt,
                "_available_dt": available_dt,
                "_known_dt": max(signal_dt, available_dt),
            }
        )
    if not matching:
        raise StrategyError("NO_SIGNAL", "no factor rows for requested name", context={"factor": name})
    start_dt, end_dt = _window(slices)
    decision_times = sorted({row["_known_dt"] for row in matching if start_dt <= row["_known_dt"] < end_dt})
    if not decision_times:
        raise StrategyError("NO_SIGNAL", "no factor decisions in window", context={"factor": name})
    out: list[tuple[str, list[tuple[str, float | None]]]] = []
    for decision_dt in decision_times:
        latest: dict[str, tuple[tuple[datetime, datetime], dict]] = {}
        for row in matching:
            if row["_available_dt"] > decision_dt or row["_signal_dt"] > decision_dt:
                continue
            sid = row["sid"]
            order = (row["_signal_dt"], row["_available_dt"])
            previous = latest.get(sid)
            if previous is None or order > previous[0]:
                latest[sid] = (order, row)
        values: list[tuple[str, float | None]] = []
        at = format_instant(decision_dt)
        for sid in sorted(latest):
            value = latest[sid][1].get("value")
            if value is None:
                excluded.append({"sid": sid, "at": at, "reason": "MISSING_VALUE"})
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                excluded.append({"sid": sid, "at": at, "reason": "MISSING_VALUE"})
                continue
            values.append((sid, float(value)))
        out.append((at, values))
    return out, None


def _member_cross_sections(slices: FoldSlices) -> list[tuple[str, list[tuple[str, float | None]]]]:
    if "membership" not in slices.rows:
        raise StrategyError("MISSING_INPUT", "membership slice is required", context={"signal": "members"})
    bars = list(slices.rows.get("bars", ()))
    if not bars:
        raise StrategyError("NO_SIGNAL", "bars slice is required for member decisions")
    start_dt, end_dt = _window(slices)
    times: set[datetime] = set()
    for raw in bars:
        bar_end = parse_instant(raw.get("bar_end"), field="bar_end")
        available = parse_instant(raw.get("available_at"), field="available_at")
        known = max(bar_end, available)
        if start_dt <= known < end_dt:
            times.add(known)
    if not times:
        raise StrategyError("NO_SIGNAL", "no member decisions in window")
    out: list[tuple[str, list[tuple[str, float | None]]]] = []
    for decision_dt in sorted(times):
        active = _active_members(slices, decision_dt) or set()
        out.append((format_instant(decision_dt), [(sid, None) for sid in sorted(active)]))
    return out


def build_decisions(
    slices: FoldSlices,
    candidate: StrategyCandidate,
    *,
    eval_start: str,
    strategy_version: str = "",
    registry: Mapping[str, object] | None = None,
    event_time_col: str = "open_at",
) -> DecisionPlan:
    """Build frozen target-weight decisions from visible signals and PIT membership."""
    if not isinstance(candidate, StrategyCandidate) or not isinstance(candidate.candidate_id, str) or not candidate.candidate_id:
        raise StrategyError("CANDIDATE_INVALID", "candidate_id is required")
    rule = get_rule(candidate.rule, registry)
    kind, selector = parse_signal(candidate.signal)
    excluded: list[dict] = []
    fit_latest: datetime | None = None
    if kind == "model":
        sections, fit_latest = _model_groups(slices, selector, eval_start, excluded)
    elif kind == "factor":
        sections, _ = _factor_cross_sections(slices, str(selector), excluded)
    else:
        sections = _member_cross_sections(slices)
    events = _market_event_times(slices, event_time_col)
    decisions: list[Decision] = []
    for at, raw_values in sections:
        at_dt = parse_instant(at)
        active = _active_members(slices, at_dt)
        if active is None:
            allowed = {sid for sid, _ in raw_values}
            visible = list(raw_values)
        else:
            allowed = set(active)
            visible = []
            for sid, value in raw_values:
                if sid in allowed:
                    visible.append((sid, value))
                else:
                    excluded.append({"sid": sid, "at": at, "reason": "NON_MEMBER"})
        visible.sort(key=lambda item: item[0])
        rule_input = [{"sid": sid, "value": value} for sid, value in visible]
        weights = validate_weights(rule(rule_input, candidate.params), allowed={sid for sid, _ in visible})
        ordered = {sid: float(weights[sid]) for sid in sorted(weights)}
        if not ordered:
            empty_reason = "no_members" if active is not None and not active else "no_signal"
        else:
            empty_reason = ""
        reason = f"rule={candidate.rule};signal={candidate.signal}"
        reason += f";selected={','.join(ordered)}" if ordered else f";reason={empty_reason}"
        decision_id = "dec_" + digest(
            {
                "strategy_version": strategy_version,
                "fold": slices.fold,
                "purpose": slices.purpose,
                "at": at,
                "weights": ordered,
            }
        )[:16]
        decisions.append(
            Decision(
                decision_id=decision_id,
                fold=slices.fold,
                purpose=slices.purpose,
                at=at,
                weights=ordered,
                reason=reason,
                earliest_execution_at=_next_event(events, at),
            )
        )
    if not decisions:
        raise StrategyError("NO_SIGNAL", "no decisions built in window", context={"fold": slices.fold, "purpose": slices.purpose})
    selection_through = max((decision.at for decision in decisions), key=lambda item: parse_instant(item))
    return DecisionPlan(
        decisions=tuple(decisions),
        excluded=tuple(excluded),
        selection_through=selection_through,
        fit_through=format_instant(fit_latest) if fit_latest is not None else None,
    )
