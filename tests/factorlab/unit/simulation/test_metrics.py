"""Unit tests for factorlab.simulation.metrics (pure-math, stdlib-only).

All expected values are synthetic and hand-derived/analytic; this file never
calls production functions to compute expected results.
"""

from __future__ import annotations

import math

from factorlab.simulation.metrics import (
    INSUFFICIENT_OBSERVATIONS,
    INVALID_PERIODS,
    NON_FINITE,
    ZERO_VARIANCE,
    excess_return,
    max_drawdown,
    regression_alpha,
    returns_from_navs,
    sharpe_ratio,
    total_return,
)

NAN = float("nan")
INF = float("inf")
NEG_INF = float("-inf")


def isclose(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)


# ---------------------------------------------------------------------------
# total_return
# ---------------------------------------------------------------------------


class TestTotalReturn:
    def test_normal_case(self) -> None:
        result = total_return([100.0, 110.0, 99.0])
        assert result is not None
        assert isclose(result, -0.01)

    def test_empty_sequence_returns_none(self) -> None:
        assert total_return([]) is None

    def test_single_valid_value_returns_zero(self) -> None:
        result = total_return([50.0])
        assert result is not None
        assert isclose(result, 0.0)

    def test_single_invalid_value_returns_none(self) -> None:
        assert total_return([0.0]) is None

    def test_single_non_finite_value_returns_none(self) -> None:
        assert total_return([INF]) is None

    def test_first_value_non_positive_returns_none(self) -> None:
        assert total_return([0.0, 110.0, 99.0]) is None

    def test_first_value_negative_returns_none(self) -> None:
        assert total_return([-5.0, 110.0, 99.0]) is None

    def test_last_value_non_positive_returns_none(self) -> None:
        assert total_return([100.0, 110.0, -5.0]) is None

    def test_first_value_non_finite_returns_none(self) -> None:
        assert total_return([NAN, 110.0, 99.0]) is None

    def test_last_value_non_finite_returns_none(self) -> None:
        assert total_return([100.0, 110.0, INF]) is None

    def test_middle_values_are_not_validated(self) -> None:
        # Contract only validates first/last; a bogus middle value does not
        # change the result.
        result = total_return([100.0, -50.0, 110.0])
        assert result is not None
        assert isclose(result, 0.10)

    def test_result_is_always_finite(self) -> None:
        result = total_return([NAN, 110.0, 99.0])
        assert result is None


# ---------------------------------------------------------------------------
# max_drawdown
# ---------------------------------------------------------------------------


class TestMaxDrawdown:
    def test_normal_case_simple_drawdown(self) -> None:
        result = max_drawdown([100.0, 110.0, 99.0])
        assert result is not None
        assert isclose(result, 0.1)

    def test_drawdown_persists_after_recovery_above_old_peak(self) -> None:
        result = max_drawdown([100.0, 110.0, 99.0, 120.0])
        assert result is not None
        assert isclose(result, 0.1)

    def test_no_drawdown_returns_zero(self) -> None:
        result = max_drawdown([100.0, 100.0])
        assert result is not None
        assert isclose(result, 0.0)

    def test_empty_sequence_returns_none(self) -> None:
        assert max_drawdown([]) is None

    def test_single_value_returns_zero(self) -> None:
        result = max_drawdown([100.0])
        assert result is not None
        assert isclose(result, 0.0)

    def test_any_non_positive_value_returns_none(self) -> None:
        assert max_drawdown([100.0, 0.0, 99.0]) is None

    def test_any_negative_value_returns_none(self) -> None:
        assert max_drawdown([100.0, -1.0, 99.0]) is None

    def test_any_non_finite_value_returns_none(self) -> None:
        assert max_drawdown([100.0, NAN, 99.0]) is None

    def test_any_inf_value_returns_none(self) -> None:
        assert max_drawdown([100.0, INF, 99.0]) is None

    def test_result_is_non_negative_and_finite(self) -> None:
        result = max_drawdown([100.0, 50.0, 200.0])
        assert result is not None
        assert math.isfinite(result)
        assert result >= 0.0
        assert isclose(result, 0.5)


# ---------------------------------------------------------------------------
# returns_from_navs
# ---------------------------------------------------------------------------


class TestReturnsFromNavs:
    def test_normal_case(self) -> None:
        result = returns_from_navs([100.0, 110.0, 99.0])
        assert len(result) == 2
        assert isclose(result[0], 0.1)
        assert isclose(result[1], -0.1)

    def test_empty_sequence_returns_empty_list(self) -> None:
        assert returns_from_navs([]) == []

    def test_single_value_returns_empty_list(self) -> None:
        assert returns_from_navs([100.0]) == []

    def test_any_non_positive_value_returns_empty_list(self) -> None:
        assert returns_from_navs([100.0, 0.0, 99.0]) == []

    def test_any_negative_value_returns_empty_list(self) -> None:
        assert returns_from_navs([100.0, -10.0, 99.0]) == []

    def test_any_non_finite_value_returns_empty_list(self) -> None:
        assert returns_from_navs([100.0, NAN, 99.0]) == []

    def test_any_inf_value_returns_empty_list(self) -> None:
        assert returns_from_navs([100.0, INF, 99.0]) == []

    def test_exact_two_values(self) -> None:
        result = returns_from_navs([100.0, 105.0])
        assert len(result) == 1
        assert isclose(result[0], 0.05)

    def test_result_never_non_finite(self) -> None:
        for value in returns_from_navs([100.0, NEG_INF, 99.0]):
            assert math.isfinite(value)


# ---------------------------------------------------------------------------
# sharpe_ratio
# ---------------------------------------------------------------------------


class TestSharpeRatio:
    def test_normal_case_zero_risk_free(self) -> None:
        returns = [0.01, 0.03]
        mean_excess = (0.01 + 0.03) / 2
        deviations = [(r - mean_excess) ** 2 for r in returns]
        variance = sum(deviations) / (len(returns) - 1)
        std = math.sqrt(variance)
        expected = (mean_excess / std) * math.sqrt(252.0)

        result, reason = sharpe_ratio(returns, periods_per_year=252.0)
        assert reason is None
        assert result is not None
        assert isclose(result, expected)
        assert isclose(expected, 22.449944320643651)

    def test_normal_case_nonzero_risk_free(self) -> None:
        returns = [0.02, 0.04]
        rf = 0.01
        excess = [r - rf for r in returns]
        mean_excess = sum(excess) / len(excess)
        deviations = [(e - mean_excess) ** 2 for e in excess]
        variance = sum(deviations) / (len(excess) - 1)
        std = math.sqrt(variance)
        expected = (mean_excess / std) * math.sqrt(252.0)

        result, reason = sharpe_ratio(
            returns, periods_per_year=252.0, risk_free_per_period=rf
        )
        assert reason is None
        assert result is not None
        assert isclose(result, expected)

    def test_insufficient_observations_empty(self) -> None:
        result, reason = sharpe_ratio([])
        assert result is None
        assert reason == INSUFFICIENT_OBSERVATIONS

    def test_insufficient_observations_single(self) -> None:
        result, reason = sharpe_ratio([0.01])
        assert result is None
        assert reason == INSUFFICIENT_OBSERVATIONS

    def test_zero_variance(self) -> None:
        result, reason = sharpe_ratio([0.01, 0.01, 0.01])
        assert result is None
        assert reason == ZERO_VARIANCE

    def test_non_finite_return_value(self) -> None:
        result, reason = sharpe_ratio([0.01, NAN, 0.02])
        assert result is None
        assert reason == NON_FINITE

    def test_non_finite_inf_return_value(self) -> None:
        result, reason = sharpe_ratio([0.01, INF, 0.02])
        assert result is None
        assert reason == NON_FINITE

    def test_non_finite_risk_free(self) -> None:
        result, reason = sharpe_ratio([0.01, 0.02], risk_free_per_period=NAN)
        assert result is None
        assert reason == NON_FINITE

    def test_non_finite_periods_per_year(self) -> None:
        result, reason = sharpe_ratio([0.01, 0.02], periods_per_year=NAN)
        assert result is None
        assert reason == NON_FINITE

    def test_invalid_periods_per_year_zero(self) -> None:
        result, reason = sharpe_ratio([0.01, 0.02], periods_per_year=0.0)
        assert result is None
        assert reason == INVALID_PERIODS

    def test_invalid_periods_per_year_negative(self) -> None:
        result, reason = sharpe_ratio([0.01, 0.02], periods_per_year=-10.0)
        assert result is None
        assert reason == INVALID_PERIODS

    def test_precedence_insufficient_before_non_finite(self) -> None:
        # n < 2 must be checked first, even if the lone value is non-finite.
        result, reason = sharpe_ratio([NAN])
        assert result is None
        assert reason == INSUFFICIENT_OBSERVATIONS

    def test_precedence_non_finite_before_invalid_periods(self) -> None:
        # A non-finite return must win over an invalid periods_per_year.
        result, reason = sharpe_ratio(
            [NAN, 0.02], periods_per_year=-5.0
        )
        assert result is None
        assert reason == NON_FINITE


# ---------------------------------------------------------------------------
# excess_return
# ---------------------------------------------------------------------------


class TestExcessReturn:
    def test_normal_case(self) -> None:
        result = excess_return(-0.01, 0.01)
        assert result is not None
        assert isclose(result, -0.02)

    def test_strategy_none_returns_none(self) -> None:
        assert excess_return(None, 0.01) is None

    def test_benchmark_none_returns_none(self) -> None:
        assert excess_return(-0.01, None) is None

    def test_both_none_returns_none(self) -> None:
        assert excess_return(None, None) is None

    def test_strategy_non_finite_returns_none(self) -> None:
        assert excess_return(NAN, 0.01) is None

    def test_benchmark_non_finite_returns_none(self) -> None:
        assert excess_return(-0.01, INF) is None

    def test_zero_case(self) -> None:
        result = excess_return(0.05, 0.05)
        assert result is not None
        assert isclose(result, 0.0)


# ---------------------------------------------------------------------------
# regression_alpha
# ---------------------------------------------------------------------------


class TestRegressionAlpha:
    def test_normal_case_zero_risk_free(self) -> None:
        strategy = [0.025, 0.04, 0.055]
        benchmark = [0.01, 0.02, 0.03]

        result, reason = regression_alpha(strategy, benchmark)
        assert reason is None
        assert result is not None
        assert isclose(result, 0.01)

    def test_normal_case_nonzero_risk_free(self) -> None:
        strategy = [0.025, 0.04, 0.055]
        benchmark = [0.01, 0.02, 0.03]
        rf = 0.005
        # Hand-derived: shifting both series by rf leaves deviations (and
        # thus beta) unchanged, but shifts the means used for alpha.
        x = [b - rf for b in benchmark]
        y = [s - rf for s in strategy]
        mx = sum(x) / len(x)
        my = sum(y) / len(y)
        cov = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
        var_x = sum((xi - mx) ** 2 for xi in x)
        beta = cov / var_x
        expected_alpha = my - beta * mx

        result, reason = regression_alpha(
            strategy, benchmark, risk_free_per_period=rf
        )
        assert reason is None
        assert result is not None
        assert isclose(expected_alpha, 0.0125)
        assert isclose(result, expected_alpha)

    def test_insufficient_observations_unequal_lengths(self) -> None:
        result, reason = regression_alpha([0.01, 0.02, 0.03], [0.01, 0.02])
        assert result is None
        assert reason == INSUFFICIENT_OBSERVATIONS

    def test_insufficient_observations_too_short(self) -> None:
        result, reason = regression_alpha([0.01], [0.02])
        assert result is None
        assert reason == INSUFFICIENT_OBSERVATIONS

    def test_insufficient_observations_empty(self) -> None:
        result, reason = regression_alpha([], [])
        assert result is None
        assert reason == INSUFFICIENT_OBSERVATIONS

    def test_zero_variance_in_benchmark(self) -> None:
        strategy = [0.01, 0.02, 0.03]
        benchmark = [0.02, 0.02, 0.02]
        result, reason = regression_alpha(strategy, benchmark)
        assert result is None
        assert reason == ZERO_VARIANCE

    def test_non_finite_strategy_value(self) -> None:
        result, reason = regression_alpha([0.01, NAN, 0.03], [0.01, 0.02, 0.03])
        assert result is None
        assert reason == NON_FINITE

    def test_non_finite_benchmark_value(self) -> None:
        result, reason = regression_alpha([0.01, 0.02, 0.03], [0.01, INF, 0.03])
        assert result is None
        assert reason == NON_FINITE

    def test_non_finite_risk_free(self) -> None:
        result, reason = regression_alpha(
            [0.01, 0.02, 0.03], [0.01, 0.02, 0.03], risk_free_per_period=NAN
        )
        assert result is None
        assert reason == NON_FINITE

    def test_precedence_length_before_non_finite(self) -> None:
        # Unequal lengths must be reported even if a value is non-finite.
        result, reason = regression_alpha([0.01, NAN], [0.02])
        assert result is None
        assert reason == INSUFFICIENT_OBSERVATIONS
