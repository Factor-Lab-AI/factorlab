"""Pure L5 simulation kernel shared by historical replay and rolling accounts."""
from __future__ import annotations

import math

from factorlab.simulation.errors import SimulationError
from factorlab.simulation.model import (
    KernelState,
    PendingSettlement,
    PositionState,
    SimulationConfig,
    validate_event,
    validate_kernel_state,
    validate_target,
)


def _clone_state(state: KernelState) -> KernelState:
    return KernelState(
        cash=state.cash,
        positions={
            sid: PositionState(pos.quantity, pos.last_price, pos.last_price_at, pos.stale)
            for sid, pos in state.positions.items()
        },
        pending={
            sid: PendingSettlement(
                item.sid,
                item.quantity,
                item.amount_per_share,
                item.amount,
                item.last_price,
                item.detected_at,
            )
            for sid, item in state.pending.items()
        },
        pending_targets=[
            {key: (dict(value) if key == "weights" else value) for key, value in target.items()}
            for target in state.pending_targets
        ],
        delisted=set(state.delisted),
        seq=state.seq,
        last_event_at=state.last_event_at,
        last_nav=state.last_nav,
    )


def add_target(state: KernelState, target: dict) -> KernelState:
    """Return a copy of ``state`` with one validated pending target added."""
    normalized = validate_target(target)
    for existing in state.pending_targets:
        if existing["at"] == normalized["at"]:
            raise SimulationError("DUPLICATE_TARGET_AT", f"target already scheduled at {normalized['at']}")
    new_state = _clone_state(state)
    new_state.pending_targets.append(normalized)
    new_state.pending_targets.sort(key=lambda item: item["at"])
    return new_state


def _limit_locked(limit_map: dict, sid: str, price: float, side: str) -> bool:
    value = limit_map.get(sid)
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if side == "buy":
        return price >= value - 1e-9
    return price <= value + 1e-9


def _run_orders(
    config: SimulationConfig,
    state: KernelState,
    seq: int,
    at: str,
    prices: dict[str, float],
    event: dict | None,
    requests: list[dict],
    *,
    target_at: str | None,
    target_id: str | None,
    flows: list[dict],
) -> tuple[list[dict], list[dict]]:
    fee_rate = config.fee_bps / 10000.0
    slip_rate = config.slippage_bps / 10000.0
    event = event or {}
    halted = set(event.get("halted", ()))
    limit_up = event.get("limit_up", {})
    limit_down = event.get("limit_down", {})
    max_quantity = event.get("max_quantity", {})
    sellable_map = event.get("sellable", {})
    orders: list[dict] = []
    fills: list[dict] = []

    for index, request in enumerate(requests):
        sid = request["sid"]
        side = request["side"]
        quantity = float(request["quantity"])
        requested_quantity = float(request["requested_quantity"])
        order_id = f"o{seq}:{index}"
        order = {
            "order_id": order_id,
            "seq": seq,
            "at": at,
            "sid": sid,
            "side": side,
            "quantity": quantity,
            "requested_quantity": requested_quantity,
            "filled_quantity": 0.0,
            "cancelled_quantity": 0.0,
            "status": "rejected",
            "reason": None,
            "target_at": target_at,
            "target_id": target_id,
        }

        def reject(reason: str) -> None:
            order["status"] = "rejected"
            order["reason"] = reason
            order["cancelled_quantity"] = quantity if quantity > 1e-12 else 0.0

        pre_reason = request.get("pre_reason")
        if pre_reason:
            reject(pre_reason)
            orders.append(order)
            continue
        if sid in state.delisted:
            reject("DELISTED")
            orders.append(order)
            continue
        if sid in halted:
            reject("HALTED")
            orders.append(order)
            continue
        price = prices.get(sid)
        if price is None:
            reject("MISSING_PRICE")
            orders.append(order)
            continue
        if side == "buy" and _limit_locked(limit_up, sid, price, "buy"):
            reject("LIMIT_UP")
            orders.append(order)
            continue
        if side == "sell" and _limit_locked(limit_down, sid, price, "sell"):
            reject("LIMIT_DOWN")
            orders.append(order)
            continue

        fill_quantity = quantity
        partial_reason: str | None = None
        if side == "sell":
            pos = state.positions.get(sid)
            available = pos.quantity if pos else 0.0
            if sid in sellable_map:
                available = min(available, float(sellable_map[sid]))
            if available <= 1e-12:
                reject("SELLABLE_QTY" if pos is not None else "INSUFFICIENT_POSITION")
                orders.append(order)
                continue
            if fill_quantity > available + 1e-12:
                fill_quantity = available
                partial_reason = "SELLABLE_QTY"
        cap = max_quantity.get(sid)
        if cap is not None:
            if cap <= 1e-12:
                reject("NO_LIQUIDITY")
                orders.append(order)
                continue
            if fill_quantity > cap + 1e-12:
                fill_quantity = cap
                partial_reason = partial_reason or "LIQUIDITY"

        if fill_quantity < quantity - 1e-12:
            lot = config.lot_for(sid)
            if quantity >= lot - 1e-12:
                fill_quantity = math.floor(fill_quantity / lot + 1e-9) * lot
            if fill_quantity <= 1e-12:
                reject(partial_reason or "NO_LIQUIDITY")
                orders.append(order)
                continue

        if side == "buy":
            fill_price = price * (1.0 + slip_rate)
            unit_cost = fill_price * (1.0 + fee_rate)
            if unit_cost <= 0 or state.cash <= 0 or fill_quantity * unit_cost > state.cash + 1e-9:
                lot = config.lot_for(sid)
                max_affordable = state.cash / unit_cost if unit_cost > 0 else 0.0
                affordable = math.floor(max_affordable / lot + 1e-9) * lot
                while affordable > 1e-12 and affordable * unit_cost > state.cash + 1e-9:
                    affordable -= lot
                if affordable <= 1e-12:
                    reject("INSUFFICIENT_CASH")
                    orders.append(order)
                    continue
                fill_quantity = min(fill_quantity, float(affordable))
                partial_reason = partial_reason or "INSUFFICIENT_CASH"
        else:
            fill_price = price * (1.0 - slip_rate)
            if fill_price <= 0:
                reject("INVALID_FILL_PRICE")
                orders.append(order)
                continue

        notional = fill_quantity * fill_price
        fee = notional * fee_rate
        slippage = fill_quantity * price * slip_rate
        if side == "buy":
            state.cash -= notional + fee
            flows.append({"seq": seq, "at": at, "kind": "trade", "sid": sid, "amount": -notional})
            if fee != 0.0:
                flows.append({"seq": seq, "at": at, "kind": "fee", "sid": sid, "amount": -fee})
            pos = state.positions.get(sid)
            if pos is None:
                state.positions[sid] = PositionState(fill_quantity, price, at, False)
            else:
                pos.quantity += fill_quantity
                pos.last_price = price
                pos.last_price_at = at
                pos.stale = False
        else:
            state.cash += notional - fee
            flows.append({"seq": seq, "at": at, "kind": "trade", "sid": sid, "amount": notional})
            if fee != 0.0:
                flows.append({"seq": seq, "at": at, "kind": "fee", "sid": sid, "amount": -fee})
            pos = state.positions[sid]
            remaining = pos.quantity - fill_quantity
            if remaining <= 1e-9:
                del state.positions[sid]
            else:
                pos.quantity = remaining
                pos.last_price = price
                pos.last_price_at = at
                pos.stale = False

        fill = {
            "fill_id": f"f{seq}:{index}",
            "order_id": order_id,
            "seq": seq,
            "at": at,
            "sid": sid,
            "side": side,
            "quantity": fill_quantity,
            "price": price,
            "fill_price": fill_price,
            "fee": fee,
            "slippage": slippage,
            "notional": notional,
            "target_at": target_at,
            "target_id": target_id,
        }
        fills.append(fill)
        order["filled_quantity"] = fill_quantity
        cancelled = max(0.0, quantity - fill_quantity)
        if cancelled <= 1e-9:
            order["status"] = "filled"
            order["cancelled_quantity"] = 0.0
            order["reason"] = None
        else:
            order["status"] = "partial"
            order["cancelled_quantity"] = cancelled
            order["reason"] = partial_reason or "PARTIAL"
        orders.append(order)
    return orders, fills


def _rebalance_requests(
    config: SimulationConfig,
    state: KernelState,
    prices: dict[str, float],
    weights: dict[str, float],
    equity: float,
    warnings: list[dict],
) -> list[dict]:
    effective_weights = dict(weights)
    if config.symbols is not None:
        allowed = set(config.symbols)
        for sid in list(effective_weights):
            if sid not in allowed:
                warnings.append({"code": "TARGET_SYMBOL_NOT_ALLOWED", "sid": sid})
                del effective_weights[sid]
    candidates = sorted(set(effective_weights) | set(state.positions))
    requests: list[dict] = []
    tolerance = 1e-9 * max(1.0, equity)
    for sid in candidates:
        target_weight = effective_weights.get(sid, 0.0)
        if sid in state.delisted:
            side = "buy" if target_weight > 0 else "sell"
            requests.append(
                {
                    "sid": sid,
                    "side": side,
                    "quantity": 0.0,
                    "requested_quantity": 0.0,
                    "pre_reason": "DELISTED",
                }
            )
            continue
        pos = state.positions.get(sid)
        current_quantity = pos.quantity if pos is not None else 0.0
        price = prices.get(sid)
        if price is None:
            last_price = pos.last_price if pos is not None else None
            current_value = current_quantity * last_price if last_price is not None else 0.0
            target_value = target_weight * equity
            delta = target_value - current_value
            if abs(delta) <= tolerance:
                continue
            if delta > 0:
                requests.append(
                    {
                        "sid": sid,
                        "side": "buy",
                        "quantity": 0.0,
                        "requested_quantity": 0.0,
                        "pre_reason": "MISSING_PRICE",
                    }
                )
            else:
                sell_quantity = current_quantity
                if target_weight > 0 and last_price is not None and last_price > 0:
                    sell_quantity = min(current_quantity, (-delta) / last_price)
                requests.append(
                    {
                        "sid": sid,
                        "side": "sell",
                        "quantity": sell_quantity,
                        "requested_quantity": sell_quantity,
                        "pre_reason": "MISSING_PRICE",
                    }
                )
            continue
        current_value = current_quantity * price
        target_value = target_weight * equity
        delta = target_value - current_value
        if abs(delta) <= tolerance:
            continue
        lot = config.lot_for(sid)
        if delta > 0:
            requested_quantity = delta / price
            quantity = math.floor(requested_quantity / lot + 1e-9) * lot
            if quantity <= 1e-12:
                requests.append(
                    {
                        "sid": sid,
                        "side": "buy",
                        "quantity": 0.0,
                        "requested_quantity": requested_quantity,
                        "pre_reason": "BELOW_LOT",
                    }
                )
            else:
                requests.append(
                    {
                        "sid": sid,
                        "side": "buy",
                        "quantity": quantity,
                        "requested_quantity": requested_quantity,
                        "pre_reason": None,
                    }
                )
        else:
            if target_weight == 0.0:
                requested_quantity = current_quantity
                quantity = current_quantity
            else:
                requested_quantity = min(current_quantity, (-delta) / price)
                quantity = math.floor(requested_quantity / lot + 1e-9) * lot
            if quantity <= 1e-12:
                requests.append(
                    {
                        "sid": sid,
                        "side": "sell",
                        "quantity": 0.0,
                        "requested_quantity": requested_quantity,
                        "pre_reason": "BELOW_LOT",
                    }
                )
            else:
                requests.append(
                    {
                        "sid": sid,
                        "side": "sell",
                        "quantity": quantity,
                        "requested_quantity": requested_quantity,
                        "pre_reason": None,
                    }
                )
    requests.sort(key=lambda item: (0 if item["side"] == "sell" else 1, item["sid"]))
    return requests


def _snapshots(state: KernelState) -> tuple[dict, dict, list[str], float, float]:
    positions_snapshot = {
        sid: {
            "quantity": pos.quantity,
            "last_price": pos.last_price,
            "last_price_at": pos.last_price_at,
            "stale": pos.stale,
            "market_value": pos.quantity * pos.last_price,
        }
        for sid, pos in sorted(state.positions.items())
    }
    pending_snapshot = {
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
    stale = sorted(sid for sid, pos in state.positions.items() if pos.stale)
    positions_value = sum(pos.quantity * pos.last_price for pos in state.positions.values())
    pending_value = sum(item.value() for item in state.pending.values())
    return positions_snapshot, pending_snapshot, stale, positions_value, pending_value


def step(state: KernelState, config: SimulationConfig, event: dict) -> tuple[KernelState, dict]:
    """Apply one market event; returns a new state and an outcome record."""
    normalized = validate_event(event)
    at = normalized["at"]
    seq = state.seq + 1
    new_state = _clone_state(state)
    prices = normalized["prices"]
    actions: list[dict] = []
    flows: list[dict] = []
    warnings: list[dict] = []

    # Mark prices available at this event before corporate actions (used by pending delistings).
    for sid, pos in new_state.positions.items():
        if sid in prices:
            pos.last_price = prices[sid]
            pos.last_price_at = at
            pos.stale = False

    for sid, ratio in sorted(normalized["splits"].items()):
        pos = new_state.positions.get(sid)
        if pos is not None:
            before = pos.quantity
            pos.quantity = before * ratio
            if sid not in prices:
                # Keep the last known mark economically consistent when no new price arrives.
                pos.last_price = pos.last_price / ratio
            actions.append(
                {
                    "kind": "split",
                    "sid": sid,
                    "ratio": ratio,
                    "quantity_before": before,
                    "quantity_after": pos.quantity,
                    "at": at,
                }
            )

    for sid, per_share in sorted(normalized["dividends"].items()):
        pos = new_state.positions.get(sid)
        if pos is not None and per_share > 0:
            amount = pos.quantity * per_share
            new_state.cash += amount
            flows.append({"seq": seq, "at": at, "kind": "dividend", "sid": sid, "amount": amount})
            actions.append(
                {
                    "kind": "dividend",
                    "sid": sid,
                    "per_share": per_share,
                    "quantity": pos.quantity,
                    "amount": amount,
                    "at": at,
                }
            )

    for sid, spec in sorted(normalized["delistings"].items()):
        if sid in new_state.pending:
            raise SimulationError("INVALID_EVENT", f"duplicate delisting for pending settlement {sid}")
        pos = new_state.positions.pop(sid, None)
        new_state.delisted.add(sid)
        if pos is None:
            continue
        if spec["mode"] == "settled":
            amount = pos.quantity * spec["cash_per_share"]
            new_state.cash += amount
            flows.append({"seq": seq, "at": at, "kind": "delisting", "sid": sid, "amount": amount})
            actions.append(
                {
                    "kind": "delisting_settlement",
                    "sid": sid,
                    "quantity": pos.quantity,
                    "cash_per_share": spec["cash_per_share"],
                    "amount": amount,
                    "at": at,
                }
            )
        else:
            per_share = spec["pending_per_share"]
            amount = pos.quantity * per_share if per_share is not None else None
            new_state.pending[sid] = PendingSettlement(
                sid=sid,
                quantity=pos.quantity,
                amount_per_share=per_share,
                amount=amount,
                last_price=pos.last_price,
                detected_at=at,
            )
            actions.append(
                {
                    "kind": "delisting_pending",
                    "sid": sid,
                    "quantity": pos.quantity,
                    "amount": amount,
                    "amount_per_share": per_share,
                    "resolved": False,
                    "at": at,
                }
            )

    for sid, amount in sorted(normalized["settlements"].items()):
        item = new_state.pending.pop(sid, None)
        if item is None:
            raise SimulationError("INVALID_EVENT", f"settlement without pending receivable for {sid}")
        new_state.cash += amount
        flows.append({"seq": seq, "at": at, "kind": "settlement", "sid": sid, "amount": amount})
        actions.append(
            {
                "kind": "settlement",
                "sid": sid,
                "quantity": item.quantity,
                "amount": amount,
                "at": at,
            }
        )

    due = [item for item in new_state.pending_targets if item["at"] < at]
    effective = due[-1] if due else None
    superseded = due[:-1]
    new_state.pending_targets = [item for item in new_state.pending_targets if item["at"] >= at]

    orders: list[dict] = []
    fills: list[dict] = []
    if effective is not None:
        positions_value = sum(pos.quantity * pos.last_price for pos in new_state.positions.values())
        pending_value = sum(item.value() for item in new_state.pending.values())
        equity = new_state.cash + positions_value + pending_value
        requests = _rebalance_requests(
            config, new_state, prices, effective["weights"], equity, warnings
        )
        orders, fills = _run_orders(
            config,
            new_state,
            seq,
            at,
            prices,
            normalized,
            requests,
            target_at=effective["at"],
            target_id=effective.get("target_id"),
            flows=flows,
        )

    for sid, pos in new_state.positions.items():
        if sid not in prices:
            pos.stale = True
    positions_snapshot, pending_snapshot, stale, positions_value, pending_value = _snapshots(new_state)
    nav = new_state.cash + positions_value + pending_value
    unresolved_pending = any(item.amount is None for item in new_state.pending.values())
    nav_record = {
        "seq": seq,
        "at": at,
        "nav": nav,
        "cash": new_state.cash,
        "positions_value": positions_value,
        "pending_value": pending_value,
        "stale": stale,
        "unresolved_pending": unresolved_pending,
        "benchmark": normalized["benchmark"],
        "gross_exposure": (positions_value / nav) if nav > 0 else None,
        "positions": {sid: pos.quantity for sid, pos in sorted(new_state.positions.items())},
    }
    benchmark_record = {"seq": seq, "at": at, "value": normalized["benchmark"]}

    new_state.seq = seq
    new_state.last_event_at = at
    new_state.last_nav = nav
    validate_kernel_state(new_state)

    outcome = {
        "event_id": normalized.get("event_id", at),
        "seq": seq,
        "at": at,
        "target": (
            {key: (dict(value) if key == "weights" else value) for key, value in effective.items()}
            if effective is not None
            else None
        ),
        "superseded_targets": [
            {key: (dict(value) if key == "weights" else value) for key, value in item.items()}
            for item in superseded
        ],
        "corporate_actions": actions,
        "orders": orders,
        "fills": fills,
        "cash_flows": flows,
        "nav": nav_record,
        "benchmark": benchmark_record,
        "positions": positions_snapshot,
        "pending_settlement": pending_snapshot,
        "cash": new_state.cash,
        "reasons": warnings,
    }
    return new_state, outcome


def liquidate(state: KernelState, config: SimulationConfig, at: str) -> tuple[KernelState, dict | None]:
    """Sell every open position at its last known price (used by stop liquidate_on_stop)."""
    if not state.positions:
        return _clone_state(state), None
    new_state = _clone_state(state)
    seq = new_state.seq + 1
    prices = {sid: pos.last_price for sid, pos in sorted(new_state.positions.items())}
    requests = [
        {
            "sid": sid,
            "side": "sell",
            "quantity": pos.quantity,
            "requested_quantity": pos.quantity,
            "pre_reason": None,
        }
        for sid, pos in sorted(new_state.positions.items())
    ]
    flows: list[dict] = []
    orders, fills = _run_orders(
        config,
        new_state,
        seq,
        at,
        prices,
        None,
        requests,
        target_at=at,
        target_id=None,
        flows=flows,
    )
    positions_snapshot, pending_snapshot, stale, positions_value, pending_value = _snapshots(new_state)
    nav = new_state.cash + positions_value + pending_value
    nav_record = {
        "seq": seq,
        "at": at,
        "nav": nav,
        "cash": new_state.cash,
        "positions_value": positions_value,
        "pending_value": pending_value,
        "stale": stale,
        "unresolved_pending": any(item.amount is None for item in new_state.pending.values()),
        "benchmark": None,
        "gross_exposure": (positions_value / nav) if nav > 0 else None,
        "positions": {sid: pos.quantity for sid, pos in sorted(new_state.positions.items())},
    }
    new_state.seq = seq
    new_state.last_event_at = at
    new_state.last_nav = nav
    validate_kernel_state(new_state)
    outcome = {
        "event_id": f"stop:{seq}",
        "seq": seq,
        "at": at,
        "target": None,
        "superseded_targets": [],
        "corporate_actions": [],
        "orders": orders,
        "fills": fills,
        "cash_flows": flows,
        "nav": nav_record,
        "benchmark": {"seq": seq, "at": at, "value": None},
        "positions": positions_snapshot,
        "pending_settlement": pending_snapshot,
        "cash": new_state.cash,
        "reasons": [],
    }
    return new_state, outcome
