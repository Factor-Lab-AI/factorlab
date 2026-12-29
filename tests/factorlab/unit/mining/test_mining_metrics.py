"""Unit tests for L2 Rank IC and fold factor metrics."""
from __future__ import annotations

import pytest

from factorlab.mining.metrics import fold_factor_metrics, rank_ic


def test_rank_ic_hand_computed_including_ties():
    assert rank_ic([1, 2, 3, 4], [10, 20, 30, 40])[0] == pytest.approx(1.0)
    assert rank_ic([1, 2, 3, 4], [40, 30, 20, 10])[0] == pytest.approx(-1.0)
    # Average ranks for x ties: [1.5, 1.5, 3, 4] vs [1, 2, 3, 4] -> rho = 0.948683298...
    value, reason = rank_ic([1, 1, 2, 3], [1, 2, 3, 4])
    assert reason == "OK"
    assert value == pytest.approx(0.9486832980505138, abs=1e-12)


def test_rank_ic_returns_none_with_reason_for_degenerate_input():
    assert rank_ic([1.0], [2.0]) == (None, "LOW_NAMES")
    assert rank_ic([1, 1, 1], [1, 2, 3]) == (None, "CONSTANT")
    assert rank_ic([1, 2, 3], [5, 5, 5]) == (None, "CONSTANT")
    assert rank_ic([1, None, 3], [1, 2, None]) == (None, "LOW_NAMES")
    assert rank_ic([1, 2, 3], [1, 2]) == (None, "LENGTH_MISMATCH")


def _frow(sid, when, value, reason="OK"):
    return {"sid": sid, "signal_at": when, "value": value, "reason": reason}


def _lrow(sid, when, value, known="2025-01-05T21:00:00.000000Z", reason="OK"):
    return {"sid": sid, "signal_at": when, "value": value, "label_known_at": known, "reason": reason}


def test_fold_metrics_hand_computed_ic_and_coverage_with_expected_denominator():
    day1 = "2025-01-02T21:00:00.000000Z"
    day2 = "2025-01-03T21:00:00.000000Z"
    factors = [
        _frow("S1", day1, 1.0), _frow("S2", day1, 2.0), _frow("S3", day1, 3.0), _frow("S4", day1, None, "MISSING_INPUT"),
        _frow("S1", day2, 3.0), _frow("S2", day2, 2.0), _frow("S3", day2, 1.0),
    ]
    labels = [
        _lrow("S1", day1, 10.0, "2025-01-04T21:00:00.000000Z"),
        _lrow("S2", day1, 20.0, "2025-01-04T21:00:00.000000Z"),
        _lrow("S3", day1, 30.0, "2025-01-04T21:00:00.000000Z"),
        _lrow("S4", day1, 40.0, "2025-01-04T21:00:00.000000Z"),
        _lrow("S1", day2, 10.0, "2025-01-06T21:00:00.000000Z"),
        _lrow("S2", day2, 20.0, "2025-01-06T21:00:00.000000Z"),
        _lrow("S3", day2, 30.0, "2025-01-06T21:00:00.000000Z"),
        _lrow("S4", day2, None, "2025-01-06T21:00:00.000000Z", "MISSING_EXIT"),
    ]
    expected = [(f"S{i}", day) for i in (1, 2, 3, 4) for day in (day1, day2)]
    result = fold_factor_metrics(factors, labels, expected_keys=expected)
    assert result["expected"] == 8
    assert result["factor_valid"] == 6
    assert result["label_valid"] == 7
    assert result["paired"] == 6
    assert result["factor_coverage"] == pytest.approx(6 / 8)
    assert result["pair_coverage"] == pytest.approx(6 / 8)
    assert result["ic_days"] == 2
    assert result["signal_days"] == 2
    assert result["mean_rank_ic"] == pytest.approx(0.5 * (1.0 + -1.0))
    assert result["rank_ic_std"] == pytest.approx(1.0)
    assert result["known_at"] == "2025-01-06T21:00:00.000000Z"


def test_constant_and_short_days_are_skipped_with_reason_counts():
    day1 = "2025-01-02T21:00:00.000000Z"
    day2 = "2025-01-03T21:00:00.000000Z"
    day3 = "2025-01-06T21:00:00.000000Z"
    factors = [
        _frow("S1", day1, 1.0), _frow("S2", day1, 1.0), _frow("S3", day1, 1.0),
        _frow("S1", day2, 1.0), _frow("S2", day2, 2.0),
        _frow("S1", day3, 1.0), _frow("S2", day3, 2.0), _frow("S3", day3, 3.0),
    ]
    labels = [
        _lrow("S1", day1, 3.0), _lrow("S2", day1, 2.0), _lrow("S3", day1, 1.0),
        _lrow("S1", day2, 1.0), _lrow("S2", day2, None, reason="UNMATURED"),
        _lrow("S1", day3, None, reason="UNMATURED"), _lrow("S2", day3, None, reason="UNMATURED"),
        _lrow("S3", day3, None, reason="UNMATURED"),
    ]
    expected = [(f"S{i}", d) for i in (1, 2, 3) for d in (day1, day2, day3)]
    result = fold_factor_metrics(factors, labels, expected_keys=expected)
    assert result["ic_days"] == 0
    assert result["mean_rank_ic"] is None
    assert result["day_reasons"] == {"CONSTANT": 1, "LOW_NAMES": 1, "NO_VALID_PAIR": 1}
    assert result["known_at"] == "2025-01-05T21:00:00.000000Z"


def test_empty_fold_metrics_are_safe():
    result = fold_factor_metrics([], [], expected_keys=[])
    assert result["expected"] == 0
    assert result["mean_rank_ic"] is None
    assert result["known_at"] is None
    assert result["factor_coverage"] is None
