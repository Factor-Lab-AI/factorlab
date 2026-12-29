"""L5 historical replay entry point built on the shared simulation kernel."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from factorlab.simulation.errors import SimulationError
from factorlab.simulation.kernel import add_target, step
from factorlab.simulation.metrics import (
    excess_return,
    max_drawdown,
    regression_alpha,
    returns_from_navs,
    sharpe_ratio,
    total_return,
)
from factorlab.simulation.model import (
    KernelState,
    check_event_window,
    config_from_payload,
    event_identity,
    initial_state,
    validate_event,
    validate_targets,
)

REQUIRED_KEYS = (
    "request_id",
    "initial_cash",
    "fee_bps",
    "slippage_bps",
    "benchmark",
    "events",
    "targets",
)


def _positions_snapshot(state: KernelState) -> dict:
    return {
        sid: {
            "quantity": pos.quantity,
            "last_price": pos.last_price,
            "last_price_at": pos.last_price_at,
            "stale": pos.stale,
            "market_value": pos.quantity * pos.last_price,
        }
        for sid, pos in sorted(state.positions.items())
    }


def _pending_snapshot(state: KernelState) -> dict:
    return {
        sid: {
            "sid": item.sid,
            "quantity": item.quantity,
            "amount_per_share": item.amount_per_share,
            "amount": item.amount,
            "last_price": item.last_price,
            "detected_at": item.detected_at,
            "value": item.value(),
            "estimated": item.amount is None,
            "unresolved": item.amount is None,
        }
        for sid, item in sorted(state.pending.items())
    }


def replay(request: Mapping) -> dict:
    """Run one frozen historical replay request and return a JSON-compatible report."""
    if not isinstance(request, Mapping):
        raise SimulationError("INVALID_REQUEST", "request must be a mapping")
    for key in REQUIRED_KEYS:
        if key not in request:
            raise SimulationError("INVALID_REQUEST", f"missing required key {key}")
    request_id = request["request_id"]
    if not isinstance(request_id, str) or not request_id:
        raise SimulationError("INVALID_REQUEST", "request_id must be a non-empty string")
    config = config_from_payload(request, code="INVALID_REQUEST")

    raw_events = request["events"]
    if isinstance(raw_events, (str, bytes)) or not isinstance(raw_events, Sequence):
        raise SimulationError("INVALID_REQUEST", "events must be a list")
    normalized_events: list[dict] = []
    seen_event_ids: dict[str, str] = {}
    previous_at: str | None = None
    for item in raw_events:
        normalized = validate_event(item)
        at = normalized["at"]
        if previous_at is not None and at <= previous_at:
            raise SimulationError(
                "EVENTS_NOT_ASCENDING", "events must be strictly ascending by at"
            )
        check_event_window(config, at)
        event_id, raw_json = event_identity(item, normalized)
        if event_id in seen_event_ids:
            raise SimulationError("EVENT_CONFLICT", "event_id is reused by more than one event")
        seen_event_ids[event_id] = raw_json
        previous_at = at
        normalized_events.append(normalized)

    raw_targets = request["targets"]
    if isinstance(raw_targets, (str, bytes)) or not isinstance(raw_targets, Sequence):
        raise SimulationError("INVALID_REQUEST", "targets must be a list")
    targets = validate_targets(raw_targets, code="INVALID_REQUEST")

    state = initial_state(config)
    for target in targets:
        state = add_target(state, target)
    outcomes: list[dict] = []
    for raw_event in raw_events:
        state, outcome = step(state, config, raw_event)
        outcomes.append(outcome)

    nav_records = [outcome["nav"] for outcome in outcomes]
    fills = [fill for outcome in outcomes for fill in outcome["fills"]]
    orders = [order for outcome in outcomes for order in outcome["orders"]]
    cash_flows = [flow for outcome in outcomes for flow in outcome["cash_flows"]]
    reasons: list[dict] = [
        reason for outcome in outcomes for reason in outcome.get("reasons", [])
    ]

    nav_series = [config.initial_cash] + [record["nav"] for record in nav_records]
    total = total_return(nav_series)
    drawdown = max_drawdown(nav_series)
    returns = returns_from_navs(nav_series)
    sharpe, sharpe_reason = sharpe_ratio(
        returns,
        periods_per_year=config.periods_per_year,
        risk_free_per_period=config.risk_free_per_period,
    )

    metrics_reasons: dict[str, str] = {}
    if total is None:
        metrics_reasons["total_return"] = "NO_NAV"
    if drawdown is None:
        metrics_reasons["max_drawdown"] = "NO_NAV"
    if sharpe is None:
        metrics_reasons["sharpe"] = sharpe_reason or "INSUFFICIENT_OBSERVATIONS"

    benchmark_values = [outcome["benchmark"]["value"] for outcome in outcomes]
    benchmark_complete = len(benchmark_values) > 0 and all(
        value is not None for value in benchmark_values
    )
    if benchmark_complete:
        benchmark_ret = total_return(benchmark_values)
    else:
        benchmark_ret = None
    if benchmark_ret is None:
        metrics_reasons["benchmark_return"] = "BENCHMARK_MISSING"

    excess = excess_return(total, benchmark_ret)
    if excess is None and "excess_return" not in metrics_reasons:
        metrics_reasons["excess_return"] = "BENCHMARK_MISSING"

    if benchmark_complete:
        event_navs = [record["nav"] for record in nav_records]
        strategy_event_returns = returns_from_navs(event_navs)
        benchmark_event_returns = returns_from_navs(benchmark_values)
        alpha, alpha_reason = regression_alpha(
            strategy_event_returns,
            benchmark_event_returns,
            risk_free_per_period=config.risk_free_per_period,
        )
        if alpha is None:
            metrics_reasons["alpha"] = alpha_reason or "INSUFFICIENT_OBSERVATIONS"
    else:
        alpha = None
        metrics_reasons["alpha"] = "BENCHMARK_MISSING"

    for sid, item in sorted(state.pending.items()):
        if item.amount is None:
            reasons.append({"code": "PENDING_SETTLEMENT_UNRESOLVED", "sid": sid})

    return {
        "request_id": request_id,
        "status": "completed",
        "initial_cash": config.initial_cash,
        "benchmark": config.benchmark,
        "config": config.to_dict(),
        "total_return": total,
        "max_drawdown": drawdown,
        "sharpe": sharpe,
        "excess_return": excess,
        "benchmark_return": benchmark_ret,
        "alpha": alpha,
        "metrics_reasons": metrics_reasons,
        "final_nav": state.last_nav,
        "cash": state.cash,
        "nav": nav_records,
        "fills": fills,
        "orders": orders,
        "cash_flows": cash_flows,
        "positions": _positions_snapshot(state),
        "pending_settlement": _pending_snapshot(state),
        "unexecuted_targets": [
            {key: (dict(value) if key == "weights" else value) for key, value in item.items()}
            for item in state.pending_targets
        ],
        "reasons": reasons,
        "event_count": len(outcomes),
    }
