"""Pure financial-report YoY factor operator."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timezone

_PERIOD_END_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _parse_period_end(value: object) -> str:
    if not isinstance(value, str) or _PERIOD_END_RE.fullmatch(value) is None:
        raise ValueError("INVALID_PERIOD_END")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError("INVALID_PERIOD_END") from None
    return value


def _parse_instant(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("INVALID_TIMESTAMP")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("INVALID_TIMESTAMP") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("NAIVE_TIMESTAMP")
    return parsed.astimezone(timezone.utc)


def _finite_value(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


def _prior_year_period(period_end: str) -> str:
    current = date.fromisoformat(period_end)
    try:
        prior = current.replace(year=current.year - 1)
    except ValueError:
        prior = date(current.year - 1, 2, 28)
    return prior.isoformat()


def profit_yoy(
    reports: Iterable[Mapping[str, object]],
    decision_at: str,
) -> tuple[float | None, str]:
    """Return year-over-year net-profit growth visible at the decision time."""
    decision = _parse_instant(decision_at)
    visible: dict[str, list[tuple[datetime, float | None]]] = {}
    for report in reports:
        period_end = _parse_period_end(report.get("period_end"))
        available_at = _parse_instant(report.get("available_at"))
        if available_at <= decision:
            value = _finite_value(report.get("net_profit"))
            visible.setdefault(period_end, []).append((available_at, value))
    revisions: dict[str, float | None] = {}
    for period_end, records in visible.items():
        latest_available = max(available_at for available_at, _ in records)
        max_values = [
            value for available_at, value in records if available_at == latest_available
        ]
        if any(value != max_values[0] for value in max_values[1:]):
            raise ValueError("AMBIGUOUS_REVISION")
        revisions[period_end] = max_values[0]
    if not revisions:
        return (None, "NO_VISIBLE_REPORT")
    latest_period = max(revisions)
    latest_value = revisions[latest_period]
    if latest_value is None:
        return (None, "LATEST_VALUE_MISSING")
    prior_period = _prior_year_period(latest_period)
    if prior_period not in revisions:
        return (None, "NO_PRIOR_YEAR_REPORT")
    prior_value = revisions[prior_period]
    if prior_value is None:
        return (None, "PRIOR_VALUE_MISSING")
    if prior_value <= 0:
        return (None, "PRIOR_PROFIT_NONPOSITIVE")
    return (latest_value / prior_value - 1.0, "OK")
