"""Pure causal momentum operator over a market-session grid."""

from __future__ import annotations

import math
from collections.abc import Sequence

from .causal import parse_instant


def momentum_factor(
    sessions: Sequence[str],
    closes: Sequence[float | None],
    signal_at: str,
    *,
    lookback: int = 20,
) -> tuple[float | None, str]:
    """Return ``close[T] / close[T-lookback] - 1`` using consecutive sessions."""
    if isinstance(lookback, bool) or not isinstance(lookback, int) or lookback < 1:
        raise ValueError("INVALID_LOOKBACK")
    if len(sessions) != len(closes):
        raise ValueError("LENGTH_MISMATCH")
    instants = [parse_instant(value) for value in sessions]
    for previous, current in zip(instants, instants[1:]):
        if not previous < current:
            raise ValueError("UNSORTED_SESSIONS")
    signal = parse_instant(signal_at)
    try:
        index = instants.index(signal)
    except ValueError:
        return None, "NO_SIGNAL_BAR"
    if index < lookback:
        return None, "WARMUP"
    window = closes[index - lookback:index + 1]
    values: list[float] = []
    for value in window:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None, "MISSING_INPUT"
        number = float(value)
        if not math.isfinite(number) or number <= 0.0:
            return None, "MISSING_INPUT"
        values.append(number)
    return values[-1] / values[0] - 1.0, "OK"
