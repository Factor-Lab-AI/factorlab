"""Pure-math performance metrics for simulated NAV/return series."""

from __future__ import annotations

import math
from collections.abc import Sequence

INSUFFICIENT_OBSERVATIONS = "INSUFFICIENT_OBSERVATIONS"
ZERO_VARIANCE = "ZERO_VARIANCE"
NON_FINITE = "NON_FINITE"
INVALID_PERIODS = "INVALID_PERIODS"


def _is_valid_level(value: float) -> bool:
    return math.isfinite(value) and value > 0


def _all_finite(values: Sequence[float]) -> bool:
    return all(math.isfinite(value) for value in values)


def total_return(values: Sequence[float]) -> float | None:
    """Return the cumulative simple return from the first to the last value."""
    if len(values) == 0:
        return None
    first = values[0]
    last = values[-1]
    if not _is_valid_level(first) or not _is_valid_level(last):
        return None
    result = last / first - 1
    if not math.isfinite(result):
        return None
    return result


def max_drawdown(values: Sequence[float]) -> float | None:
    """Return the maximum peak-to-trough drawdown as a non-negative decimal."""
    if len(values) == 0:
        return None
    for value in values:
        if not _is_valid_level(value):
            return None
    peak = values[0]
    worst = 0.0
    for value in values:
        if value > peak:
            peak = value
        drawdown = (peak - value) / peak
        if drawdown > worst:
            worst = drawdown
    if not math.isfinite(worst):
        return None
    return worst


def returns_from_navs(values: Sequence[float]) -> list[float]:
    """Return adjacent simple returns derived from a NAV series."""
    if len(values) < 2:
        return []
    for value in values:
        if not _is_valid_level(value):
            return []
    result: list[float] = []
    for prev, curr in zip(values, values[1:]):
        ret = curr / prev - 1
        if not math.isfinite(ret):
            return []
        result.append(ret)
    return result


def sharpe_ratio(
    returns: Sequence[float],
    *,
    periods_per_year: float = 252.0,
    risk_free_per_period: float = 0.0,
) -> tuple[float | None, str | None]:
    """Return the annualized Sharpe ratio and a reason code on failure."""
    n = len(returns)
    if n < 2:
        return None, INSUFFICIENT_OBSERVATIONS
    if not math.isfinite(risk_free_per_period) or not _all_finite(returns):
        return None, NON_FINITE
    if not math.isfinite(periods_per_year):
        return None, NON_FINITE
    if periods_per_year <= 0:
        return None, INVALID_PERIODS

    excess = [value - risk_free_per_period for value in returns]
    mean_excess = sum(excess) / n
    variance = sum((value - mean_excess) ** 2 for value in excess) / (n - 1)
    std = math.sqrt(variance)
    if std <= 1e-15:
        return None, ZERO_VARIANCE

    result = (mean_excess / std) * math.sqrt(periods_per_year)
    if not math.isfinite(result):
        return None, NON_FINITE
    return result, None


def excess_return(
    strategy_return: float | None, benchmark_return: float | None
) -> float | None:
    """Return the cumulative return difference between strategy and benchmark."""
    if strategy_return is None or benchmark_return is None:
        return None
    if not math.isfinite(strategy_return) or not math.isfinite(benchmark_return):
        return None
    result = strategy_return - benchmark_return
    if not math.isfinite(result):
        return None
    return result


def regression_alpha(
    strategy_returns: Sequence[float],
    benchmark_returns: Sequence[float],
    *,
    risk_free_per_period: float = 0.0,
) -> tuple[float | None, str | None]:
    """Return the OLS intercept (alpha) of strategy vs. benchmark excess returns."""
    n = len(strategy_returns)
    if n != len(benchmark_returns) or n < 2:
        return None, INSUFFICIENT_OBSERVATIONS
    if not math.isfinite(risk_free_per_period):
        return None, NON_FINITE
    if not _all_finite(strategy_returns) or not _all_finite(benchmark_returns):
        return None, NON_FINITE

    y = [value - risk_free_per_period for value in strategy_returns]
    x = [value - risk_free_per_period for value in benchmark_returns]
    mean_x = sum(x) / n
    mean_y = sum(y) / n

    var_x = sum((xi - mean_x) ** 2 for xi in x)
    if var_x <= 1e-15:
        return None, ZERO_VARIANCE

    cov_xy = sum((xi - mean_x) * (yi - mean_y) for xi, yi in zip(x, y))
    beta = cov_xy / var_x
    alpha = mean_y - beta * mean_x
    if not math.isfinite(alpha):
        return None, NON_FINITE
    return alpha, None
