"""Controlled L4 strategy rule operators."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from factorlab.strategy.errors import StrategyError

_OPERATORS = ("top_fixed_weight", "top_equal_weight")
_MAX_COUNT = 32


def _params(
    operator: str,
    params: Mapping[str, Any],
) -> tuple[int, bool, float | None]:
    if operator not in _OPERATORS:
        raise StrategyError("RULE_PARAMS", "unknown rule operator")
    if not isinstance(params, Mapping):
        raise StrategyError("RULE_PARAMS", "params must be a mapping")
    expected = (
        {"count", "weight", "ascending"}
        if operator == "top_fixed_weight"
        else {"count", "ascending"}
    )
    if set(params) != expected:
        raise StrategyError("RULE_PARAMS", "unsupported rule parameters")
    count = params["count"]
    if type(count) is not int or not 1 <= count <= _MAX_COUNT:
        raise StrategyError("RULE_PARAMS", "count must be an integer in [1, 32]")
    ascending = params["ascending"]
    if type(ascending) is not bool:
        raise StrategyError("RULE_PARAMS", "ascending must be a bool")
    weight: float | None = None
    if operator == "top_fixed_weight":
        raw_weight = params["weight"]
        if isinstance(raw_weight, bool) or not isinstance(raw_weight, (int, float)):
            raise StrategyError("RULE_PARAMS", "weight must be a finite number")
        number = float(raw_weight)
        if not math.isfinite(number) or not 0.0 < number <= 1.0:
            raise StrategyError("RULE_PARAMS", "weight must be in (0, 1]")
        weight = number
    return count, ascending, weight


def _scored(visible: Sequence[Mapping[str, Any]]) -> list[tuple[str, float]]:
    scored: list[tuple[str, float]] = []
    seen: set[str] = set()
    for row in visible:
        sid = row.get("sid") if isinstance(row, Mapping) else None
        if not isinstance(sid, str) or not sid:
            raise StrategyError("ARTIFACT_SCHEMA", "visible row requires sid")
        if sid in seen:
            raise StrategyError("KEY_AMBIGUOUS", "duplicate sid in visible cross-section")
        seen.add(sid)
        value = row.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        number = float(value)
        if not math.isfinite(number):
            continue
        scored.append((sid, number))
    return scored


def decide_rule(
    operator: str,
    visible: Sequence[Mapping[str, Any]],
    params: Mapping[str, Any],
) -> dict[str, float]:
    """Return target weights for one visible cross-section; see contract section 2."""
    count, ascending, weight = _params(operator, params)
    scored = _scored(visible)
    scored.sort(key=lambda item: (item[1] if ascending else -item[1], item[0]))
    chosen = scored[:count]
    if not chosen:
        return {}
    if weight is not None:
        if len(chosen) * weight > 1.0 + 1e-12:
            raise StrategyError("INVALID_WEIGHTS", "target weights exceed full portfolio")
        return {sid: float(weight) for sid, _ in chosen}
    per_name = 1.0 / len(chosen)
    return {sid: per_name for sid, _ in chosen}
