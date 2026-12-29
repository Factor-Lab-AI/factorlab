"""Pure as-of helpers for timestamp, revision, membership and price visibility."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any

__all__ = (
    "format_instant",
    "members_as_of",
    "parse_instant",
    "select_latest",
    "session_grid",
    "visible_bars",
)

_DATE_ONLY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def parse_instant(value: object) -> datetime:
    """Parse a timezone-aware ISO instant; naive or malformed values are rejected."""
    if not isinstance(value, str) or not value:
        raise ValueError("INVALID_INSTANT")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        raise ValueError("INVALID_INSTANT") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("NAIVE_INSTANT")
    return parsed.astimezone(UTC)


def format_instant(value: datetime) -> str:
    """Format an aware datetime as fixed-width UTC microseconds."""
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError("NAIVE_INSTANT")
    return (
        value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    )


def _is_date_only(value: object) -> bool:
    if not isinstance(value, str) or _DATE_ONLY.fullmatch(value) is None:
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def select_latest(
    rows: Iterable[Mapping[str, Any]],
    *,
    key_fields: Sequence[str],
    known_col: str = "available_at",
    as_of: str,
) -> list[dict[str, Any]]:
    """Pick each logical key's latest revision visible by ``as_of`` (inclusive)."""
    cutoff = parse_instant(as_of)
    if not key_fields:
        raise ValueError("INVALID_KEY")
    best: dict[tuple, tuple[datetime, dict[str, Any]]] = {}
    for row in rows:
        for field in (*key_fields, known_col):
            if field not in row:
                raise ValueError("MISSING_FIELD")
        key = tuple(row[field] for field in key_fields)
        available = parse_instant(row[known_col])
        if available > cutoff:
            continue
        copy = dict(row)
        current = best.get(key)
        if current is None or available > current[0]:
            best[key] = (available, copy)
        elif available == current[0] and copy != current[1]:
            raise ValueError("AMBIGUOUS_REVISION")
    return [
        best[key][1]
        for key in sorted(best, key=lambda item: tuple(str(part) for part in item))
    ]


def _membership_active(row: Mapping[str, Any], signal_dt: datetime) -> bool:
    if "start" not in row:
        raise ValueError("MISSING_FIELD")
    start = row["start"]
    if _is_date_only(start):
        if not start <= signal_dt.date().isoformat():
            return False
    elif parse_instant(start) > signal_dt:
        return False
    end = row.get("end_excl")
    if end is None or end == "":
        return True
    if _is_date_only(end):
        return signal_dt.date().isoformat() < end
    return signal_dt < parse_instant(end)


def members_as_of(
    membership_rows: Iterable[Mapping[str, Any]],
    signal_at: str,
) -> set[str]:
    """Return sids whose as-of revision is an active member at ``signal_at``."""
    signal_dt = parse_instant(signal_at)
    latest = select_latest(
        membership_rows,
        key_fields=("sid", "start"),
        known_col="available_at",
        as_of=signal_at,
    )
    return {row["sid"] for row in latest if _membership_active(row, signal_dt)}


def session_grid(
    bar_rows: Iterable[Mapping[str, Any]],
    as_of: str,
) -> list[str]:
    """Distinct visible market sessions (bar_end values) in ascending time order."""
    cutoff = parse_instant(as_of)
    seen: dict[datetime, str] = {}
    for row in bar_rows:
        if "bar_end" not in row or "available_at" not in row:
            raise ValueError("MISSING_FIELD")
        if parse_instant(row["available_at"]) <= cutoff:
            seen.setdefault(parse_instant(row["bar_end"]), row["bar_end"])
    return [seen[key] for key in sorted(seen)]


def visible_bars(
    bar_rows: Iterable[Mapping[str, Any]],
    as_of: str,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Map ``sid -> bar_end -> latest visible revision`` as of ``as_of``."""
    latest = select_latest(
        bar_rows,
        key_fields=("sid", "bar_end"),
        known_col="available_at",
        as_of=as_of,
    )
    result: dict[str, dict[str, dict[str, Any]]] = {}
    for row in latest:
        result.setdefault(row["sid"], {})[row["bar_end"]] = row
    return result
