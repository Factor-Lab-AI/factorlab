"""Controlled L2 factor operators over visible daily data."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from factorlab.io.causal import (
    members_as_of,
    parse_instant,
    session_grid,
    visible_bars,
)

_OPERATORS = ("price_return", "intraday_return", "return_spread")


def _is_strict_int(value: object) -> bool:
    return type(value) is int


def _direction(value: object) -> int:
    if not _is_strict_int(value) or value not in (1, -1):
        raise ValueError("PARAM_MISMATCH")
    return value


def _validate_params(operator: str, params: Mapping[str, Any]) -> dict[str, int]:
    if operator not in _OPERATORS:
        raise ValueError("UNKNOWN_OPERATOR")
    if not isinstance(params, Mapping):
        raise ValueError("PARAM_MISMATCH")
    keys = set(params)
    if operator == "price_return":
        if keys != {"lookback", "direction"}:
            raise ValueError("PARAM_MISMATCH")
        lookback = params["lookback"]
        if not _is_strict_int(lookback) or not 1 <= lookback <= 120:
            raise ValueError("PARAM_MISMATCH")
        return {"lookback": lookback, "direction": _direction(params["direction"])}
    if operator == "intraday_return":
        if keys != {"direction"}:
            raise ValueError("PARAM_MISMATCH")
        return {"direction": _direction(params["direction"])}
    if keys != {"short", "long", "direction"}:
        raise ValueError("PARAM_MISMATCH")
    short = params["short"]
    long = params["long"]
    if not _is_strict_int(short) or not _is_strict_int(long):
        raise ValueError("PARAM_MISMATCH")
    if not 1 <= short < long <= 120:
        raise ValueError("PARAM_MISMATCH")
    return {"short": short, "long": long, "direction": _direction(params["direction"])}


def _finite_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _result_row(
    name: str,
    sid: str,
    signal_at: str,
    value: float | None,
    reason: str,
) -> dict[str, Any]:
    return {
        "name": name,
        "sid": sid,
        "signal_at": signal_at,
        "available_at": signal_at,
        "value": value,
        "reason": reason,
    }


def _visible_by_instant(
    bars: Sequence[Mapping[str, Any]],
    signal_at: str,
) -> dict[str, dict[datetime, Mapping[str, Any]]]:
    visible = visible_bars(bars, signal_at)
    return {
        sid: {
            parse_instant(bar_end): row
            for bar_end, row in sessions.items()
        }
        for sid, sessions in visible.items()
    }


def _price_return_value(
    bars: Mapping[datetime, Mapping[str, Any]],
    at_dt: datetime,
    base_dt: datetime,
    direction: int,
) -> tuple[float | None, str]:
    current = bars.get(at_dt)
    base = bars.get(base_dt)
    if current is None or base is None:
        return None, "MISSING_INPUT"
    close_at = _finite_number(current.get("close"))
    close_base = _finite_number(base.get("close"))
    if close_at is None or close_base is None or close_base <= 0.0:
        return None, "MISSING_INPUT"
    value = direction * (close_at / close_base - 1.0)
    if not math.isfinite(value):
        return None, "MISSING_INPUT"
    return float(value), "OK"


def _intraday_value(
    bar: Mapping[str, Any] | None,
    direction: int,
) -> tuple[float | None, str]:
    if bar is None:
        return None, "MISSING_INPUT"
    open_price = _finite_number(bar.get("open"))
    close_price = _finite_number(bar.get("close"))
    if open_price is None or close_price is None or open_price <= 0.0:
        return None, "MISSING_INPUT"
    value = direction * (close_price / open_price - 1.0)
    if not math.isfinite(value):
        return None, "MISSING_INPUT"
    return float(value), "OK"


def _spread_value(
    bars: Mapping[datetime, Mapping[str, Any]],
    at_dt: datetime,
    short_dt: datetime,
    long_dt: datetime,
    direction: int,
) -> tuple[float | None, str]:
    current = bars.get(at_dt)
    short_bar = bars.get(short_dt)
    long_bar = bars.get(long_dt)
    if current is None or short_bar is None or long_bar is None:
        return None, "MISSING_INPUT"
    close_at = _finite_number(current.get("close"))
    close_short = _finite_number(short_bar.get("close"))
    close_long = _finite_number(long_bar.get("close"))
    if (
        close_at is None
        or close_short is None
        or close_long is None
        or close_short <= 0.0
        or close_long <= 0.0
    ):
        return None, "MISSING_INPUT"
    value = direction * (
        (close_at / close_short - 1.0) - (close_at / close_long - 1.0)
    )
    if not math.isfinite(value):
        return None, "MISSING_INPUT"
    return float(value), "OK"


def compute_factor(
    name: str,
    operator: str,
    data: Mapping[str, Sequence[Mapping[str, Any]]],
    signals: Sequence[str],
    params: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Compute controlled L2 factor rows; see generator contract section 2."""
    checked = _validate_params(operator, params)
    direction = checked["direction"]
    bars_rows = data.get("bars", ())
    membership_rows = data.get("membership", ())
    calendar_rows = data.get("sessions", bars_rows)
    rows: list[dict[str, Any]] = []
    for signal_at in signals:
        signal_dt = parse_instant(signal_at)
        visible = _visible_by_instant(bars_rows, signal_at)
        members = sorted(members_as_of(membership_rows, signal_at))
        if operator == "intraday_return":
            for sid in members:
                bar = visible.get(sid, {}).get(signal_dt)
                value, reason = _intraday_value(bar, direction)
                rows.append(_result_row(name, sid, signal_at, value, reason))
            continue
        grid = session_grid(calendar_rows, signal_at)
        grid_times = [parse_instant(session) for session in grid]
        index = grid_times.index(signal_dt) if signal_dt in grid_times else None
        if operator == "price_return":
            lookback = checked["lookback"]
            for sid in members:
                if index is None or index < lookback:
                    value, reason = None, "INSUFFICIENT_HISTORY"
                else:
                    value, reason = _price_return_value(
                        visible.get(sid, {}),
                        grid_times[index],
                        grid_times[index - lookback],
                        direction,
                    )
                rows.append(_result_row(name, sid, signal_at, value, reason))
        else:
            short = checked["short"]
            long = checked["long"]
            for sid in members:
                if index is None or index < long:
                    value, reason = None, "INSUFFICIENT_HISTORY"
                else:
                    value, reason = _spread_value(
                        visible.get(sid, {}),
                        grid_times[index],
                        grid_times[index - short],
                        grid_times[index - long],
                        direction,
                    )
                rows.append(_result_row(name, sid, signal_at, value, reason))
    return rows
