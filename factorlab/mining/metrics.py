"""Layer-local L2 cross-sectional Rank IC and fold metrics."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .causal import format_instant, parse_instant


def average_ranks(values: Sequence[float]) -> list[float]:
    """One-based average ranks with ties sharing their mean rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        stop = start + 1
        while stop < len(order) and values[order[stop]] == values[order[start]]:
            stop += 1
        rank = (start + 1 + stop) / 2.0
        for position in range(start, stop):
            ranks[order[position]] = rank
        start = stop
    return ranks


def _pearson(left: Sequence[float], right: Sequence[float]) -> float:
    mean_left = sum(left) / len(left)
    mean_right = sum(right) / len(right)
    dl = [value - mean_left for value in left]
    dr = [value - mean_right for value in right]
    denom = math.sqrt(sum(v * v for v in dl) * sum(v * v for v in dr))
    if denom <= 0 or not math.isfinite(denom):
        return float("nan")
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(dl, dr)) / denom))


def rank_ic(
    factor_values: Sequence[float | None],
    label_values: Sequence[float | None],
) -> tuple[float | None, str]:
    """Spearman rank correlation on finite pairs, with explicit empty reasons."""
    if len(factor_values) != len(label_values):
        return None, "LENGTH_MISMATCH"
    pairs: list[tuple[float, float]] = []
    for raw_x, raw_y in zip(factor_values, label_values):
        if raw_x is None or raw_y is None:
            continue
        if isinstance(raw_x, bool) or isinstance(raw_y, bool):
            continue
        if not isinstance(raw_x, (int, float)) or not isinstance(raw_y, (int, float)):
            continue
        x, y = float(raw_x), float(raw_y)
        if math.isfinite(x) and math.isfinite(y):
            pairs.append((x, y))
    if len(pairs) < 2:
        return None, "LOW_NAMES"
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    if len(set(xs)) < 2 or len(set(ys)) < 2:
        return None, "CONSTANT"
    value = _pearson(average_ranks(xs), average_ranks(ys))
    if not math.isfinite(value):
        return None, "CONSTANT"
    return value, "OK"


def _finite_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def fold_factor_metrics(
    factor_rows: Iterable[Mapping[str, Any]],
    label_rows: Iterable[Mapping[str, Any]],
    *,
    expected_keys: Iterable[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Compute fold-level coverage, per-day Rank IC and the metric-known time."""
    factors: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in factor_rows:
        key = (row["sid"], row["signal_at"])
        if key in factors:
            raise ValueError("DUPLICATE_KEY")
        factors[key] = row
    labels: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in label_rows:
        key = (row["sid"], row["signal_at"])
        if key in labels:
            raise ValueError("DUPLICATE_KEY")
        labels[key] = row
    if expected_keys is None:
        expected = sorted(factors)
    else:
        expected = sorted(set(expected_keys))
    factor_valid = 0
    label_valid = 0
    paired_total = 0
    paired_by_day: dict[str, list[tuple[str, float, float]]] = {}
    known_instants = []
    for key in expected:
        sid, signal_at = key
        factor_value = _finite_number(factors[key].get("value")) if key in factors else None
        label_row = labels.get(key)
        label_value = _finite_number(label_row.get("value")) if label_row is not None else None
        if factor_value is not None:
            factor_valid += 1
        if label_value is not None:
            label_valid += 1
        if label_row is not None and label_row.get("label_known_at"):
            known_instants.append(parse_instant(label_row["label_known_at"]))
        if factor_value is not None and label_value is not None:
            paired_total += 1
            paired_by_day.setdefault(signal_at, []).append((sid, factor_value, label_value))
    day_reasons: dict[str, int] = {}
    day_ics: list[float] = []
    signal_days = sorted({key[1] for key in expected}, key=parse_instant)
    for day in signal_days:
        pairs = sorted(paired_by_day.get(day, []), key=lambda item: item[0])
        if len(pairs) == 0:
            day_reasons["NO_VALID_PAIR"] = day_reasons.get("NO_VALID_PAIR", 0) + 1
            continue
        if len(pairs) < 2:
            day_reasons["LOW_NAMES"] = day_reasons.get("LOW_NAMES", 0) + 1
            continue
        value, reason = rank_ic([p[1] for p in pairs], [p[2] for p in pairs])
        if reason != "OK" or value is None:
            day_reasons[reason] = day_reasons.get(reason, 0) + 1
            continue
        day_ics.append(value)
    expected_count = len(expected)
    if day_ics:
        mean_ic = sum(day_ics) / len(day_ics)
        variance = sum((value - mean_ic) ** 2 for value in day_ics) / len(day_ics)
        ic_std = math.sqrt(variance)
    else:
        mean_ic = None
        ic_std = None
    return {
        "expected": expected_count,
        "factor_valid": factor_valid,
        "label_valid": label_valid,
        "paired": paired_total,
        "factor_coverage": factor_valid / expected_count if expected_count else None,
        "pair_coverage": paired_total / expected_count if expected_count else None,
        "signal_days": len(signal_days),
        "ic_days": len(day_ics),
        "mean_rank_ic": mean_ic,
        "rank_ic_std": ic_std,
        "day_reasons": dict(sorted(day_reasons.items())),
        "known_at": format_instant(max(known_instants)) if known_instants else None,
    }
