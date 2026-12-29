"""Pure local-time minute-grid helpers for session-aligned bar timestamps."""
from __future__ import annotations

from collections.abc import Sequence


def _parse_hhmm(value: object) -> int:
    if not isinstance(value, str):
        raise ValueError("session time must be a string in strict HH:MM format")
    if len(value) != 5 or value[2] != ":" or any(
        char < "0" or char > "9" for char in (value[0], value[1], value[3], value[4])
    ):
        raise ValueError(
            "session time must use strict HH:MM format with two-digit hour and minute"
        )
    hour = int(value[:2])
    minute = int(value[3:])
    if hour > 23 or minute > 59:
        raise ValueError("session time is outside 00:00-23:59")
    return hour * 60 + minute


def _require_int_in_range(name: str, value: object, maximum: int) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= maximum
    ):
        raise ValueError(f"{name} must be an integer between 0 and {maximum}")


def parse_sessions(sessions: Sequence[Sequence[str]]) -> tuple[tuple[int, int], ...]:
    """Parse and validate HH:MM sessions into ordered minute ranges."""
    if (
        isinstance(sessions, (str, bytes))
        or not isinstance(sessions, Sequence)
        or len(sessions) == 0
    ):
        raise ValueError("sessions must be a non-empty sequence of [start, end] pairs")

    ranges: list[tuple[int, int]] = []
    previous_start = -1
    previous_end = -1
    for index, item in enumerate(sessions):
        if (
            isinstance(item, (str, bytes))
            or not isinstance(item, Sequence)
            or len(item) != 2
        ):
            raise ValueError(
                f"session entry {index} must contain exactly two HH:MM strings"
            )
        raw_start, raw_end = item[0], item[1]
        start = _parse_hhmm(raw_start)
        end = _parse_hhmm(raw_end)
        if start >= end:
            raise ValueError(f"session {index} start time must be before end time")
        if start < previous_start:
            raise ValueError("sessions must be ordered by start time")
        if start < previous_end:
            raise ValueError("sessions must not overlap")
        ranges.append((start, end))
        previous_start = start
        previous_end = end
    return tuple(ranges)


def grid_slots(
    sessions: Sequence[Sequence[str]], interval_minutes: int, *, end_of_bar: bool
) -> tuple[int, ...]:
    """Return sorted session grid slots in minutes since local midnight."""
    ranges = parse_sessions(sessions)
    if (
        isinstance(interval_minutes, bool)
        or not isinstance(interval_minutes, int)
        or interval_minutes <= 0
    ):
        raise ValueError("interval_minutes must be a positive integer")
    for start, end in ranges:
        if (end - start) % interval_minutes != 0:
            raise ValueError(
                f"session length {end - start} is not divisible by interval_minutes {interval_minutes}"
            )

    slots: list[int] = []
    for start, end in ranges:
        if end_of_bar:
            tick = start + interval_minutes
            while tick <= end:
                slots.append(tick)
                tick += interval_minutes
        else:
            tick = start
            while tick < end:
                slots.append(tick)
                tick += interval_minutes
    return tuple(sorted(set(slots)))


def classify_local_time(
    hour: int,
    minute: int,
    *,
    seconds: int = 0,
    microsecond: int = 0,
    sessions: Sequence[Sequence[str]],
    interval_minutes: int,
    end_of_bar: bool,
) -> str:
    """Classify a local wall-clock time against the session grid."""
    _require_int_in_range("hour", hour, 23)
    _require_int_in_range("minute", minute, 59)
    _require_int_in_range("seconds", seconds, 59)
    _require_int_in_range("microsecond", microsecond, 999_999)

    slots = grid_slots(sessions, interval_minutes, end_of_bar=end_of_bar)
    if seconds != 0 or microsecond != 0:
        return "SUBSECOND"
    return "ok" if hour * 60 + minute in slots else "OFF_GRID"
