"""L4 decision rule plugins: pure ranking-to-target-weight functions."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from .errors import StrategyError

RuleFn = object


def _params(params: Mapping[str, object], allowed: set[str]) -> None:
    if not isinstance(params, Mapping) or set(params) - allowed:
        raise StrategyError("RULE_PARAMS", "unsupported rule parameters", context={"allowed": sorted(allowed)})


def _max_weight(params: Mapping[str, object]) -> float | None:
    value = params.get("max_weight")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise StrategyError("RULE_PARAMS", "max_weight must be a number")
    number = float(value)
    if not math.isfinite(number) or not 0.0 < number <= 1.0:
        raise StrategyError("RULE_PARAMS", "max_weight must be in (0, 1]")
    return number


def _visible(visible: Sequence[Mapping[str, object]]) -> list[tuple[str, float | None]]:
    out: list[tuple[str, float | None]] = []
    seen: set[str] = set()
    for row in visible:
        sid = row.get("sid")
        if not isinstance(sid, str) or not sid:
            raise StrategyError("ARTIFACT_SCHEMA", "visible row requires sid", context={"field": "sid"})
        if sid in seen:
            raise StrategyError("KEY_AMBIGUOUS", "duplicate sid in visible cross-section", context={"sid": sid})
        seen.add(sid)
        value = row.get("value")
        if value is None:
            out.append((sid, None))
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            out.append((sid, None))
            continue
        number = float(value)
        out.append((sid, number if math.isfinite(number) else None))
    return out


def rank_top_n(visible: Sequence[Mapping[str, object]], params: Mapping[str, object]) -> dict[str, float]:
    """Select the top n finite scores by sid-tiebroken rank; remainder stays cash."""
    _params(params, {"n", "max_weight", "ascending"})
    n = params.get("n")
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        raise StrategyError("RULE_PARAMS", "n must be a positive integer")
    ascending = params.get("ascending", False)
    if not isinstance(ascending, bool):
        raise StrategyError("RULE_PARAMS", "ascending must be a bool")
    max_weight = _max_weight(params)
    scored = [(sid, value) for sid, value in _visible(visible) if value is not None]
    if not scored:
        return {}
    scored.sort(key=lambda item: (item[1] if ascending else -item[1], item[0]))
    chosen = scored[:n]
    per_name = min(1.0 / len(chosen), max_weight if max_weight is not None else 1.0)
    return {sid: per_name for sid, _ in chosen}


def equal_all(visible: Sequence[Mapping[str, object]], params: Mapping[str, object]) -> dict[str, float]:
    """Hold every visible member equally, optionally capped per name."""
    _params(params, {"max_weight"})
    max_weight = _max_weight(params)
    sids = sorted(sid for sid, _ in _visible(visible))
    if not sids:
        return {}
    per_name = min(1.0 / len(sids), max_weight if max_weight is not None else 1.0)
    return {sid: per_name for sid in sids}


DEFAULT_REGISTRY: dict[str, object] = {"rank_top_n": rank_top_n, "equal_all": equal_all}


def register_rule(name: str, rule, *, registry: dict | None = None) -> None:
    if not isinstance(name, str) or not name:
        raise StrategyError("RULE_PARAMS", "rule name must be non-empty text")
    target = DEFAULT_REGISTRY if registry is None else registry
    target[name] = rule


def get_rule(name: str, registry: Mapping[str, object] | None = None):
    source = DEFAULT_REGISTRY if registry is None else registry
    rule = source.get(name)
    if rule is None:
        raise StrategyError("UNKNOWN_RULE", "rule is not registered", context={"rule": name})
    return rule


def validate_weights(
    weights: Mapping[str, object],
    *,
    allowed: set[str] | None = None,
) -> dict[str, float]:
    if not isinstance(weights, Mapping):
        raise StrategyError("INVALID_WEIGHTS", "weights must be a mapping")
    out: dict[str, float] = {}
    total = 0.0
    for sid, value in weights.items():
        if not isinstance(sid, str) or not sid:
            raise StrategyError("INVALID_WEIGHTS", "weight sid must be non-empty text")
        if allowed is not None and sid not in allowed:
            raise StrategyError("INVALID_WEIGHTS", "weight sid is not visible", context={"sid": sid})
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise StrategyError("INVALID_WEIGHTS", "weight must be numeric", context={"sid": sid})
        number = float(value)
        if not math.isfinite(number) or number < 0.0 or number > 1.0:
            raise StrategyError("INVALID_WEIGHTS", "weight out of bounds", context={"sid": sid})
        total += number
        if number > 0.0:
            out[sid] = number
    if total > 1.0 + 1e-9:
        raise StrategyError("INVALID_WEIGHTS", "target weights exceed full portfolio", context={"sum": total})
    return out
