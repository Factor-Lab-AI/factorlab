"""L3 out-of-sample metrics for security ranking and market timing outputs."""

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
    xs = [pair[0] for pair in pairs]
    ys = [pair[1] for pair in pairs]
    if len(set(xs)) < 2 or len(set(ys)) < 2:
        return None, "CONSTANT"
    value = _pearson(average_ranks(xs), average_ranks(ys))
    if not math.isfinite(value):
        return None, "CONSTANT"
    return value, "OK"


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _known_at(labels: Mapping[tuple[str, str], Mapping[str, Any]]) -> str | None:
    moments = []
    for row in labels.values():
        known = row.get("label_known_at")
        if known:
            moments.append(parse_instant(known))
    return format_instant(max(moments)) if moments else None


def _maps(
    predictions: Iterable[Mapping[str, Any]],
    labels: Iterable[Mapping[str, Any]],
    expected_keys: Iterable[tuple[str, str]],
):
    prediction_map: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in predictions:
        key = (row["sid"], row["signal_at"])
        if key in prediction_map:
            raise ValueError("DUPLICATE_KEY")
        prediction_map[key] = row
    label_map: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in labels:
        key = (row["sid"], row["signal_at"])
        if key in label_map:
            raise ValueError("DUPLICATE_KEY")
        label_map[key] = row
    expected = sorted(set(expected_keys))
    return prediction_map, label_map, expected


def security_fold_metrics(
    predictions: Iterable[Mapping[str, Any]],
    labels: Iterable[Mapping[str, Any]],
    *,
    expected_keys: Iterable[tuple[str, str]],
) -> dict[str, Any]:
    """Per-fold OOS security-score metrics with member-key coverage."""
    prediction_map, label_map, expected = _maps(predictions, labels, expected_keys)
    prediction_valid = 0
    label_valid = 0
    paired_total = 0
    paired_by_day: dict[str, list[tuple[str, float, float]]] = {}
    for key in expected:
        sid, signal_at = key
        prediction_row = prediction_map.get(key)
        label_row = label_map.get(key)
        prediction_value = _finite(prediction_row.get("score")) if prediction_row else None
        label_value = _finite(label_row.get("value")) if label_row else None
        if prediction_value is not None:
            prediction_valid += 1
        if label_value is not None:
            label_valid += 1
        if prediction_value is not None and label_value is not None:
            paired_total += 1
            paired_by_day.setdefault(signal_at, []).append((sid, prediction_value, label_value))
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
        value, reason = rank_ic([pair[1] for pair in pairs], [pair[2] for pair in pairs])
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
        "prediction_valid": prediction_valid,
        "label_valid": label_valid,
        "paired": paired_total,
        "prediction_coverage": prediction_valid / expected_count if expected_count else None,
        "pair_coverage": paired_total / expected_count if expected_count else None,
        "signal_days": len(signal_days),
        "ic_days": len(day_ics),
        "mean_rank_ic": mean_ic,
        "rank_ic_std": ic_std,
        "day_reasons": dict(sorted(day_reasons.items())),
        "known_at": _known_at(label_map),
    }


def market_fold_metrics(
    predictions: Iterable[Mapping[str, Any]],
    labels: Iterable[Mapping[str, Any]],
    *,
    expected_keys: Iterable[tuple[str, str]],
) -> dict[str, Any]:
    """Per-fold OOS market-timing metrics against equal-weight realized returns."""
    prediction_map, label_map, expected = _maps(predictions, labels, expected_keys)
    expected_keys_list = list(expected)
    expected_count = len(expected_keys_list)
    signal_days = sorted({key[1] for key in expected_keys_list}, key=parse_instant)
    scores_by_day: dict[str, float] = {}
    for row in prediction_map.values():
        score = _finite(row.get("score"))
        if score is None:
            continue
        signal_at = row["signal_at"]
        if signal_at in scores_by_day and scores_by_day[signal_at] != score:
            raise ValueError("AMBIGUOUS_PREDICTION")
        scores_by_day[signal_at] = score
    labels_by_day: dict[str, list[float]] = {}
    for key in expected_keys_list:
        label_row = label_map.get(key)
        value = _finite(label_row.get("value")) if label_row else None
        if value is not None:
            labels_by_day.setdefault(key[1], []).append(value)
    market_returns = {
        day: sum(values) / len(values) for day, values in labels_by_day.items() if values
    }
    score_pairs = []
    return_pairs = []
    day_reasons: dict[str, int] = {}
    for day in signal_days:
        if day not in scores_by_day:
            day_reasons["UNPREDICTED_DAY"] = day_reasons.get("UNPREDICTED_DAY", 0) + 1
        if day not in market_returns:
            day_reasons["UNLABELED_DAY"] = day_reasons.get("UNLABELED_DAY", 0) + 1
        if day in scores_by_day and day in market_returns:
            score_pairs.append(scores_by_day[day])
            return_pairs.append(market_returns[day])
    paired = len(score_pairs)
    if paired >= 2:
        market_ic, reason = rank_ic(score_pairs, return_pairs)
        if reason != "OK":
            day_reasons[reason] = day_reasons.get(reason, 0) + 1
    else:
        market_ic = None
        if paired == 1:
            day_reasons["LOW_NAMES"] = day_reasons.get("LOW_NAMES", 0) + 1
        elif signal_days:
            day_reasons["NO_VALID_PAIR"] = day_reasons.get("NO_VALID_PAIR", 0) + 1
    signal_day_count = len(signal_days)
    prediction_valid_days = sum(1 for day in signal_days if day in scores_by_day)
    return {
        "expected": expected_count,
        "prediction_valid": prediction_valid_days,
        "label_valid": len(market_returns),
        "paired": paired,
        "prediction_coverage": (
            prediction_valid_days / signal_day_count if signal_day_count else None
        ),
        "pair_coverage": paired / signal_day_count if signal_day_count else None,
        "signal_days": signal_day_count,
        "ic_days": paired,
        "market_ic": market_ic,
        "day_reasons": dict(sorted(day_reasons.items())),
        "known_at": _known_at(label_map),
    }
