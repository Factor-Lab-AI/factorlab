"""Parse and validate declared refresh plans for L1 products."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .errors import ProductionError

_REFRESH = re.compile(r"^session_close\+([1-9]\d*)([mhd])$")
_UNIT_MINUTES = {"m": 1, "h": 60, "d": 1440}


@dataclass(frozen=True, slots=True)
class RefreshPlan:
    """A parsed refresh schedule relative to a trading session close."""

    expression: str
    base: str
    offset_minutes: int

    def scheduled_at(self, session_close: datetime) -> datetime:
        """Return the scheduled refresh instant after an aware session close."""
        if session_close.tzinfo is None or session_close.utcoffset() is None:
            raise ValueError("session_close must be timezone-aware")
        return session_close + timedelta(minutes=self.offset_minutes)


def parse_refresh(value: object) -> RefreshPlan:
    """Validate a recipe refresh expression and return its parsed plan."""
    if not isinstance(value, str):
        raise ProductionError(
            "INVALID_REFRESH", "refresh must be a session_close+N(m|h|d) string",
            field="product.refresh",
        )
    text = value.strip()
    match = _REFRESH.fullmatch(text)
    if not match:
        raise ProductionError(
            "INVALID_REFRESH", "refresh must be a session_close+N(m|h|d) string",
            field="product.refresh",
        )
    amount, unit = int(match.group(1)), match.group(2)
    return RefreshPlan(
        expression=text,
        base="session_close",
        offset_minutes=amount * _UNIT_MINUTES[unit],
    )
