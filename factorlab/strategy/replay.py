"""L4 replay request assembly and replay-callback report validation."""
from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ._util import canonical_json, digest, format_instant, parse_instant
from .decisions import Decision, _active_members, _resolve_event_time_col
from .errors import StrategyError
from .folds import FoldSlices
from .rules import validate_weights

METRIC_NAMES = ("total_return", "max_drawdown", "sharpe", "excess_return")


@dataclass(frozen=True, slots=True)
class ReplayConfig:
    initial_cash: float = 1000.0
    fee_bps: float = 0.0
    slippage_bps: float = 0.0
    benchmark: str = "equal_weight"
    event_time_col: str = "open_at"
    price_col: str = "open"
    benchmark_nav: Mapping[str, float] | None = None
    splits_by_at: Mapping[str, Mapping[str, float]] | None = None


def _finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _number(value: object, *, positive: bool = False, field: str = "") -> float:
    if not _finite(value):
        raise StrategyError("INVALID_CONFIG", f"{field} must be finite", context={"field": field})
    number = float(value)
    if positive and number <= 0.0:
        raise StrategyError("INVALID_CONFIG", f"{field} must be positive", context={"field": field})
    return number


def _validate_config(config: ReplayConfig) -> dict[str, object]:
    if not isinstance(config, ReplayConfig):
        raise StrategyError("INVALID_CONFIG", "ReplayConfig is required")
    initial_cash = _number(config.initial_cash, positive=True, field="initial_cash")
    fee_bps = _number(config.fee_bps, field="fee_bps")
    slippage_bps = _number(config.slippage_bps, field="slippage_bps")
    if fee_bps < 0.0 or slippage_bps < 0.0:
        raise StrategyError("INVALID_CONFIG", "costs must be non-negative", context={"field": "fee_bps/slippage_bps"})
    if not isinstance(config.benchmark, str) or not config.benchmark:
        raise StrategyError("INVALID_CONFIG", "benchmark must be non-empty text", context={"field": "benchmark"})
    if not isinstance(config.event_time_col, str) or not config.event_time_col:
        raise StrategyError("INVALID_CONFIG", "event_time_col must be non-empty text", context={"field": "event_time_col"})
    if not isinstance(config.price_col, str) or not config.price_col:
        raise StrategyError("INVALID_CONFIG", "price_col must be non-empty text", context={"field": "price_col"})
    benchmark_nav: dict[str, float] | None = None
    if config.benchmark_nav is not None:
        if not isinstance(config.benchmark_nav, Mapping):
            raise StrategyError("INVALID_CONFIG", "benchmark_nav must be a mapping", context={"field": "benchmark_nav"})
        benchmark_nav = {}
        for key, value in config.benchmark_nav.items():
            at = format_instant(parse_instant(key, field="benchmark_nav", code="INVALID_CONFIG"))
            benchmark_nav[at] = _number(value, positive=True, field="benchmark_nav")
    splits: dict[str, dict[str, float]] | None = None
    if config.splits_by_at is not None:
        if not isinstance(config.splits_by_at, Mapping):
            raise StrategyError("INVALID_CONFIG", "splits_by_at must be a mapping", context={"field": "splits_by_at"})
        splits = {}
        for key, per_sid in config.splits_by_at.items():
            at = format_instant(parse_instant(key, field="splits_by_at", code="INVALID_CONFIG"))
            if not isinstance(per_sid, Mapping):
                raise StrategyError("INVALID_CONFIG", "splits entry must be a mapping", context={"field": "splits_by_at"})
            clean: dict[str, float] = {}
            for sid, ratio in per_sid.items():
                if not isinstance(sid, str) or not sid:
                    raise StrategyError("INVALID_CONFIG", "split sid must be non-empty text")
                clean[sid] = _number(ratio, positive=True, field="splits_by_at")
            splits[at] = {sid: clean[sid] for sid in sorted(clean)}
    return {
        "initial_cash": initial_cash,
        "fee_bps": fee_bps,
        "slippage_bps": slippage_bps,
        "benchmark": config.benchmark,
        "event_time_col": config.event_time_col,
        "price_col": config.price_col,
        "benchmark_nav": benchmark_nav,
        "splits_by_at": splits,
    }


def _event_prices(slices: FoldSlices, event_time_col: str, price_col: str) -> dict[str, dict[str, float]]:
    table = ("execution" if event_time_col == "open_at" and price_col in ("execution_open", "open")
             and "execution" in slices.rows else "bars")
    bars_rows = slices.rows.get(table, ())
    columns = slices.columns.get(table) or (tuple(bars_rows[0]) if bars_rows else ())
    if price_col not in columns:
        raise StrategyError(
            "COLUMN_MISSING",
            "bar execution-price column is missing",
            context={"table": "bars", "column": price_col},
        )
    resolved = _resolve_event_time_col(slices, event_time_col)
    declares_open_at = "open_at" in columns or any("open_at" in raw for raw in bars_rows)
    versions: dict[str, dict[str, tuple[object, float | None]]] = {}
    for raw in bars_rows:
        raw_at = raw.get(resolved)
        if raw_at is None:
            continue
        at_dt = parse_instant(raw_at, field=resolved)
        at = format_instant(at_dt)
        bucket = versions.setdefault(at, {})
        sid = raw.get("sid")
        if not isinstance(sid, str) or not sid:
            raise StrategyError("ARTIFACT_SCHEMA", "bar row requires sid", context={"field": "sid"})
        open_at_dt = at_dt
        if declares_open_at and raw.get("open_at") is not None:
            open_at_dt = parse_instant(raw.get("open_at"), field="open_at")
        open_available_raw = raw.get("open_available_at")
        price_available = True
        if declares_open_at and (open_available_raw is None or open_available_raw == ""):
            price_available = False
        elif open_available_raw is not None and open_available_raw != "":
            open_available = parse_instant(open_available_raw, field="open_available_at")
            if open_available > open_at_dt:
                raise StrategyError(
                    "FUTURE_INPUT",
                    "open_available_at must not be later than open_at",
                    context={"sid": sid, "at": at, "field": "open_available_at"},
                )
        available_raw = raw.get("available_at")
        if available_raw is None:
            raise StrategyError("TIME_META", "bar row requires available_at", context={"field": "available_at"})
        available = parse_instant(available_raw, field="available_at")
        price = raw.get(price_col)
        price_value = float(price) if price_available and _finite(price) else None
        previous = bucket.get(sid)
        if previous is None or available < previous[0]:
            bucket[sid] = (available, price_value)
        elif available == previous[0] and price_value != previous[1]:
            raise StrategyError(
                "KEY_AMBIGUOUS",
                "conflicting first open price versions",
                context={"sid": sid, "at": at},
            )
    out: dict[str, dict[str, float]] = {}
    for at in sorted(versions, key=parse_instant):
        out[at] = {
            sid: versions[at][sid][1]
            for sid in sorted(versions[at])
            if versions[at][sid][1] is not None
        }
    return out


def _visible_closes(slices: FoldSlices, at_dt) -> dict[str, float]:
    active = _active_members(slices, at_dt)
    latest: dict[str, tuple[tuple[object, object], float]] = {}
    for raw in slices.rows.get("bars", ()):
        available_raw = raw.get("available_at")
        close = raw.get("close")
        if available_raw is None or not _finite(close):
            continue
        available = parse_instant(available_raw, field="available_at")
        if available > at_dt:
            continue
        sid = raw.get("sid")
        if not isinstance(sid, str) or not sid:
            raise StrategyError("ARTIFACT_SCHEMA", "bar row requires sid", context={"field": "sid"})
        if active is not None and sid not in active:
            continue
        bar_end = parse_instant(raw.get("bar_end"), field="bar_end")
        if bar_end > at_dt:
            continue
        order = (bar_end, available)
        previous = latest.get(sid)
        if previous is None or order > previous[0]:
            latest[sid] = (order, float(close))
    return {sid: latest[sid][1] for sid in sorted(latest)}


def _benchmark_navs(slices: FoldSlices, event_times: Sequence[str], override: Mapping[str, float] | None) -> list[float]:
    if override is not None:
        missing = [at for at in event_times if at not in override]
        if missing:
            raise StrategyError("INVALID_CONFIG", "benchmark_nav misses event time", context={"at": missing[0]})
        return [override[at] for at in event_times]
    navs: list[float] = []
    nav = 1.0
    previous: dict[str, float] | None = None
    for at in event_times:
        at_dt = parse_instant(at)
        closes = _visible_closes(slices, at_dt)
        if previous is not None:
            returns = [
                closes[sid] / previous[sid] - 1.0
                for sid in sorted(set(closes) & set(previous))
                if previous[sid] > 0.0
            ]
            if returns:
                nav *= 1.0 + sum(returns) / len(returns)
        navs.append(nav)
        previous = closes
    return navs


def build_replay_request(
    decisions: Sequence[Decision],
    slices: FoldSlices,
    *,
    candidate_id: str,
    fold: str,
    purpose: str,
    config: ReplayConfig | None = None,
    config_sha256: str = "",
    strategy_version: str = "",
) -> dict:
    """Build the frozen JSON-compatible replay request for one candidate/fold."""
    config = config or ReplayConfig()
    settings = _validate_config(config)
    if not all(isinstance(value, str) and value for value in (candidate_id, fold, purpose)):
        raise StrategyError("INVALID_REQUEST", "candidate_id, fold and purpose are required")
    prices_by_at = _event_prices(slices, str(settings["event_time_col"]), str(settings["price_col"]))
    event_times = list(prices_by_at)
    navs = _benchmark_navs(slices, event_times, settings["benchmark_nav"])
    splits_by_at = settings["splits_by_at"] or {}
    window_start = parse_instant(slices.start, field="start")
    window_end = parse_instant(slices.end_excl, field="end_excl")
    for at in sorted(splits_by_at):
        if at in prices_by_at:
            continue
        at_dt = parse_instant(at, field="splits_by_at", code="INVALID_CONFIG")
        if window_start <= at_dt < window_end:
            raise StrategyError(
                "INVALID_CONFIG",
                "splits_by_at references an unknown event time in window",
                context={"at": at},
            )
    events: list[dict] = []
    for at, nav in zip(event_times, navs):
        event: dict = {"at": at, "prices": prices_by_at[at], "benchmark": nav}
        if at in splits_by_at and splits_by_at[at]:
            event["splits"] = dict(splits_by_at[at])
        events.append(event)

    ordered: list[tuple[object, str]] = []
    for decision in decisions:
        if not isinstance(decision, Decision):
            raise StrategyError("INVALID_REQUEST", "decisions must be Decision values")
        if not isinstance(decision.decision_id, str) or not decision.decision_id:
            raise StrategyError("INVALID_REQUEST", "decision_id is required for targets")
        ordered.append((parse_instant(decision.at, field="at"), decision))
    ordered.sort(key=lambda item: item[0])
    targets: list[dict] = []
    seen_at: set[str] = set()
    for at_dt, decision in ordered:
        at = format_instant(at_dt)
        if at in seen_at:
            raise StrategyError("KEY_AMBIGUOUS", "duplicate target decision time", context={"at": at})
        seen_at.add(at)
        weights = validate_weights(decision.weights)
        targets.append(
            {
                "at": at,
                "target_id": decision.decision_id,
                "weights": {sid: float(weights[sid]) for sid in sorted(weights)},
            }
        )

    payload = {
        "initial_cash": settings["initial_cash"],
        "fee_bps": settings["fee_bps"],
        "slippage_bps": settings["slippage_bps"],
        "benchmark": settings["benchmark"],
        "events": events,
        "targets": targets,
    }
    request_id = "req_" + digest(
        {
            "candidate_id": candidate_id,
            "fold": fold,
            "purpose": purpose,
            "config_sha256": config_sha256,
            "strategy_version": strategy_version,
            "request": payload,
        }
    )[:24]
    request = {"request_id": request_id, **payload}
    try:
        canonical_json(request)
    except StrategyError as exc:
        raise StrategyError("INVALID_REQUEST", "request is not JSON-compatible") from exc
    return request


def evaluate_replay(replay, request: Mapping[str, object]) -> dict:
    """Call the injected replay callback and validate the returned report."""
    if not isinstance(request, Mapping) or not isinstance(request.get("request_id"), str):
        raise StrategyError("INVALID_REQUEST", "request requires request_id")
    request_id = str(request["request_id"])
    request_sha = digest(request)
    try:
        raw = replay(request)
    except Exception as exc:
        raise StrategyError(
            "REPLAY_ERROR",
            "replay callback failed",
            context={"request_id": request_id, "cause": type(exc).__name__},
        ) from exc
    if not isinstance(raw, Mapping):
        raise StrategyError("REPLAY_INVALID", "report must be a mapping", context={"request_id": request_id})
    required = {"total_return", "max_drawdown", "sharpe", "excess_return", "nav", "fills"}
    missing = sorted(required - set(raw))
    if missing:
        raise StrategyError("REPLAY_INVALID", "report misses required fields", context={"missing": missing})
    has_request_id = "request_id" in raw
    has_digest = "request_sha256" in raw
    if not has_request_id and not has_digest:
        raise StrategyError(
            "REPLAY_INVALID",
            "report has neither request_id nor request_sha256 binding",
            context={"request_id": request_id},
        )
    if has_request_id and raw.get("request_id") != request_id:
        raise StrategyError("REPLAY_MISMATCH", "report request_id does not match", context={"request_id": request_id})
    if has_digest and raw.get("request_sha256") != request_sha:
        raise StrategyError("REPLAY_MISMATCH", "report request_sha256 does not match", context={"request_id": request_id})
    for name in METRIC_NAMES:
        value = raw.get(name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise StrategyError(
                "REPLAY_INVALID",
                "report metric must be finite or None",
                context={"request_id": request_id, "field": name},
            )
    if not isinstance(raw.get("nav"), list) or not isinstance(raw.get("fills"), list):
        raise StrategyError(
            "REPLAY_INVALID",
            "report nav and fills must be lists",
            context={"request_id": request_id},
        )
    try:
        text = canonical_json(dict(raw))
    except StrategyError as exc:
        raise StrategyError("REPLAY_INVALID", "report is not JSON-compatible", context={"request_id": request_id}) from exc
    return json.loads(text)
