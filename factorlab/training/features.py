"""Causal feature assembly for L3 from F factor values and D1 raw bars."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .causal import parse_instant, visible_bars

_D1_FIELDS = {"open", "close", "volume"}


def parse_feature_tokens(features: Sequence[str]) -> tuple[str, ...]:
    """Validate ordered feature tokens: ``factor:<name>`` or ``d1:open|close|volume``."""
    if isinstance(features, (str, bytes)) or not isinstance(features, Sequence) or not features:
        raise ValueError("EMPTY_FEATURES")
    tokens: list[str] = []
    seen: set[str] = set()
    for raw in features:
        if not isinstance(raw, str):
            raise ValueError("UNKNOWN_FEATURE")
        if raw in seen:
            raise ValueError("DUPLICATE_FEATURE")
        if raw.startswith("factor:") and len(raw) > len("factor:"):
            pass
        elif raw.startswith("d1:") and raw[len("d1:"):] in _D1_FIELDS:
            pass
        else:
            raise ValueError("UNKNOWN_FEATURE")
        seen.add(raw)
        tokens.append(raw)
    return tuple(tokens)


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def feature_values(
    tokens: Sequence[str],
    *,
    sid: str,
    signal_at: str,
    factor_rows: Iterable[Mapping[str, Any]],
    bar_rows: Iterable[Mapping[str, Any]],
) -> dict[str, float | None]:
    """Compute each feature at one (sid, signal_at) using only visible revisions."""
    checked = parse_feature_tokens(tokens)
    signal_dt = parse_instant(signal_at)
    factor_list = list(factor_rows)
    bar_panel = visible_bars(list(bar_rows), signal_at).get(sid, {})
    bar_rows_for_sid: dict[str, Any] = {}
    for bar_end, row in bar_panel.items():
        moment = parse_instant(bar_end)
        if moment <= signal_dt:
            bar_rows_for_sid[bar_end] = (moment, row)
    result: dict[str, float | None] = {}
    for token in checked:
        if token.startswith("factor:"):
            name = token[len("factor:"):]
            best_dt = None
            best_value: float | None = None
            found = False
            for row in factor_list:
                if row.get("sid") != sid or row.get("name") != name:
                    continue
                available = parse_instant(row.get("available_at"))
                observed = parse_instant(row.get("signal_at"))
                if available > signal_dt or observed > signal_dt:
                    continue
                order = (observed, available)
                value = _finite(row.get("value"))
                if not found or order > best_dt:
                    best_dt, best_value, found = order, value, True
                elif order == best_dt and value != best_value:
                    raise ValueError("AMBIGUOUS_REVISION")
            result[token] = best_value if found else None
        else:
            field = token[len("d1:"):]
            if not bar_rows_for_sid:
                result[token] = None
                continue
            latest_end = max(bar_rows_for_sid, key=lambda end: bar_rows_for_sid[end][0])
            result[token] = _finite(bar_rows_for_sid[latest_end][1].get(field))
    return result
