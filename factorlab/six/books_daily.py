"""Pure daily-mode gate for books daily events."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone as dt_timezone
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_DAY_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_UTC = dt_timezone.utc


def _parse_day(value: object, field: str) -> date:
    if not isinstance(value, str) or _DAY_PATTERN.fullmatch(value) is None:
        raise ValueError(f"{field} must be YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid calendar day") from exc


def _parse_event_at(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("event_at must be an ISO string")
    if _DAY_PATTERN.fullmatch(value):
        day = _parse_day(value, "event_at")
        return datetime(day.year, day.month, day.day, tzinfo=_UTC)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            "event_at must be a YYYY-MM-DD date or timezone-aware instant"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("event_at instant must be timezone-aware")
    return parsed


def _parse_timezone(value: object) -> ZoneInfo:
    if not isinstance(value, str):
        raise ValueError("timezone must be an IANA name")
    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValueError("timezone must be a valid IANA name") from exc


@lru_cache(maxsize=1)
def _xnys_calendar() -> Any:
    try:
        import exchange_calendars
    except ImportError as exc:
        raise ValueError(
            "exchange_calendars is required to check XNYS sessions"
        ) from exc
    try:
        return exchange_calendars.get_calendar("XNYS")
    except Exception as exc:
        raise ValueError("XNYS trading calendar is unavailable") from exc


def daily_day(
    event_at: str,
    now: datetime,
    last_local_day: str | None,
    timezone: str = "UTC",
    *,
    calendar_name: str = "XNYS",
) -> str | None:
    """Return local YYYY-MM-DD if a daily-mode event may advance now, else None."""
    event_dt = _parse_event_at(event_at)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    tz = _parse_timezone(timezone)
    last_day: str | None = None
    if last_local_day is not None:
        last_day = _parse_day(last_local_day, "last_local_day").isoformat()
    # Resolve before early returns so a missing calendar raises instead of silently blocking.
    if calendar_name == "XNYS":
        calendar = _xnys_calendar()
    elif calendar_name == "WEEKDAYS":
        calendar = None
    else:
        import exchange_calendars
        calendar = exchange_calendars.get_calendar(calendar_name)
    if event_dt.astimezone(_UTC) > now.astimezone(_UTC):
        return None
    local_day = now.astimezone(tz).date().isoformat()
    if last_day is not None and local_day <= last_day:
        return None
    is_session = (calendar.is_session(local_day) if calendar is not None
                  else date.fromisoformat(local_day).weekday() < 5)
    if not is_session:
        return None
    return local_day
