"""Public projection of the injected simulation controller's status."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from .errors import SixError


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return value


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def _json_safe(value: Any, depth: int = 0) -> Any:
    if depth > 12:
        return None
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        return {
            key: _json_safe(item, depth + 1)
            for key, item in value.items()
            if isinstance(key, str)
        }
    if isinstance(value, (list, tuple)):
        return [_json_safe(item, depth + 1) for item in value]
    return None


def _list_of_mappings(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, (list, tuple)):
        return []
    return [_json_safe(item) for item in value if isinstance(item, Mapping)]


def _positions(value: Any) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    if isinstance(value, Mapping):
        entries = value.items()
    elif isinstance(value, (list, tuple)):
        entries = [
            (item.get("sid"), item) for item in value
            if isinstance(item, Mapping) and isinstance(item.get("sid"), str)
        ]
    else:
        return result
    for sid, holding in entries:
        if not isinstance(sid, str) or not sid or not isinstance(holding, Mapping):
            continue
        result[sid] = {
            "quantity": _number(holding.get("quantity")),
            "last_price": _number(holding.get("last_price")),
            "market_value": _number(holding.get("market_value")),
        }
    return result


def normalize_status(raw: Any) -> dict[str, Any]:
    """Project controller.status() onto the documented public state shape."""
    if not isinstance(raw, Mapping):
        raise SixError("CONTROLLER_INVALID_RESPONSE", "模拟服务返回了无法识别的状态。", 502)
    account_id = _text(raw.get("account_id"))
    state = _text(raw.get("state"))
    revision = _integer(raw.get("revision"))
    seq = _integer(raw.get("seq"))
    last_event_at = _text(raw.get("last_event_at"))
    initial_cash = _number(raw.get("initial_cash"))
    cash = _number(raw.get("cash"))
    nav = _number(raw.get("nav"))
    total_return = _number(raw.get("total_return"))
    positions = _positions(raw.get("positions"))
    fills = _list_of_mappings(raw.get("fills"))
    orders = _list_of_mappings(raw.get("orders"))
    nav_history = _list_of_mappings(raw.get("nav_history"))
    tasks = _list_of_mappings(raw.get("tasks"))
    config_raw = raw.get("config")
    config = _json_safe(config_raw) if isinstance(config_raw, Mapping) else None
    strategy_sha = _text(raw.get("strategy_sha"))
    refs_raw = raw.get("refs")
    refs = _json_safe(refs_raw) if refs_raw is not None else None
    decision_raw = raw.get("decision")
    decision = _json_safe(decision_raw) if decision_raw is not None else None
    target_raw = raw.get("target_id")
    target_id = _json_safe(target_raw) if target_raw is not None else None
    active = bool(
        account_id
        or any(value is not None for value in (revision, seq, initial_cash, cash, nav, total_return))
        or strategy_sha or refs is not None or decision is not None or target_id is not None
        or positions or fills or orders or nav_history or tasks
    )
    return {
        "active": active,
        "account_id": account_id,
        "state": state,
        "revision": revision,
        "seq": seq,
        "last_event_at": last_event_at,
        "initial_cash": initial_cash,
        "cash": cash,
        "nav": nav,
        "total_return": total_return,
        "positions": positions,
        "fills": fills,
        "orders": orders,
        "nav_history": nav_history,
        "config": config,
        "strategy_sha": strategy_sha,
        "refs": refs,
        "decision": decision,
        "target_id": target_id,
        "tasks": tasks,
    }
