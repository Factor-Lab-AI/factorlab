"""Coerce and validate L1 cell values against declared column specs."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from .recipe import ColumnSpec

TYPES = ("text", "int64", "float64", "instant", "blob")
_INT_RE = re.compile(r"^[+-]?\d+$")


def parse_instant(value: object) -> datetime:
    """Parse a timezone-aware ISO instant into an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    dt = datetime.fromisoformat(value.strip())
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("instant requires a timezone")
    return dt.astimezone(timezone.utc)


def normalize_instant(value: object) -> str:
    """Return the canonical fixed-width UTC microsecond text form."""
    dt = parse_instant(value)
    return dt.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _missing(value: object) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def coerce_value(value: object, spec: ColumnSpec) -> tuple[bool, object, str | None]:
    """Coerce one source value to the declared type with range checks.

    Returns ``(ok, coerced, reason)``; reason is ``None`` when ok.
    """
    if _missing(value):
        if spec.nullable:
            return True, None, None
        return False, None, "NULL_VALUE"

    kind = spec.type
    if kind == "text":
        if not isinstance(value, str):
            return False, None, "TYPE_ERROR"
        return True, value, None

    if kind == "int64":
        if isinstance(value, bool):
            return False, None, "TYPE_ERROR"
        if isinstance(value, int):
            number = value
        elif isinstance(value, float):
            if not math.isfinite(value):
                return False, None, "NON_FINITE"
            if not value.is_integer():
                return False, None, "TYPE_ERROR"
            number = int(value)
        elif isinstance(value, str):
            text = value.strip()
            if not _INT_RE.fullmatch(text):
                return False, None, "TYPE_ERROR"
            number = int(text)
        else:
            return False, None, "TYPE_ERROR"
        if not -(2 ** 63) <= number < 2 ** 63:
            return False, None, "RANGE_ERROR"
        if spec.min_value is not None and number < spec.min_value:
            return False, None, "RANGE_ERROR"
        if spec.max_value is not None and number > spec.max_value:
            return False, None, "RANGE_ERROR"
        return True, number, None

    if kind == "float64":
        if isinstance(value, bool):
            return False, None, "TYPE_ERROR"
        if isinstance(value, (int, float)):
            number = float(value)
        elif isinstance(value, str):
            try:
                number = float(value.strip())
            except ValueError:
                return False, None, "TYPE_ERROR"
        else:
            return False, None, "TYPE_ERROR"
        if not math.isfinite(number):
            return False, None, "NON_FINITE"
        if spec.min_value is not None and number < spec.min_value:
            return False, None, "RANGE_ERROR"
        if spec.max_value is not None and number > spec.max_value:
            return False, None, "RANGE_ERROR"
        return True, number, None

    if kind == "instant":
        try:
            return True, normalize_instant(value), None
        except (TypeError, ValueError, OverflowError):
            return False, None, "TYPE_ERROR"

    if kind == "blob":
        if isinstance(value, (bytes, bytearray, memoryview)):
            return True, bytes(value), None
        return False, None, "TYPE_ERROR"

    raise ValueError(f"unsupported column type: {kind}")
