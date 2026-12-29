"""Unit tests for L3 OOS security-ranking and market-timing metrics."""
from __future__ import annotations

import pytest

from factorlab.training.metrics import market_fold_metrics, rank_ic, security_fold_metrics


def test_security_fold_metrics_hand_computed_and_known_time():
    d1, d2 = "2025-01-02T21:00:00.000000Z", "2025-01-03T21:00:00.000000Z"
    predictions = [
        {"sid": "S1", "signal_at": d1, "score": 1.0},
        {"sid": "S2", "signal_at": d1, "score": 2.0},
        {"sid": "S3", "signal_at": d1, "score": 3.0},
        {"sid": "S1", "signal_at": d2, "score": 3.0},
        {"sid": "S2", "signal_at": d2, "score": 2.0},
        {"sid": "S3", "signal_at": d2, "score": 1.0},
    ]
    labels = [
        {"sid": "S1", "signal_at": d1, "value": 0.1, "label_known_at": "2025-01-04T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S2", "signal_at": d1, "value": 0.2, "label_known_at": "2025-01-04T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S3", "signal_at": d1, "value": 0.3, "label_known_at": "2025-01-04T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S1", "signal_at": d2, "value": 0.1, "label_known_at": "2025-01-06T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S2", "signal_at": d2, "value": 0.2, "label_known_at": "2025-01-06T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S3", "signal_at": d2, "value": 0.3, "label_known_at": "2025-01-06T21:00:00.000000Z", "reason": "OK"},
    ]
    expected = [("S1", d1), ("S2", d1), ("S3", d1), ("S1", d2), ("S2", d2), ("S3", d2)]
    result = security_fold_metrics(predictions, labels, expected_keys=expected)
    assert result["expected"] == 6
    assert result["prediction_valid"] == 6
    assert result["label_valid"] == 6
    assert result["paired"] == 6
    assert result["ic_days"] == 2 and result["signal_days"] == 2
    assert result["mean_rank_ic"] == pytest.approx(0.0)
    assert result["rank_ic_std"] == pytest.approx(1.0)
    assert result["prediction_coverage"] == pytest.approx(1.0)
    assert result["pair_coverage"] == pytest.approx(1.0)
    assert result["known_at"] == "2025-01-06T21:00:00.000000Z"


def test_security_fold_metrics_skips_constant_short_and_unlabeled_days():
    d1, d2, d3 = ("2025-01-02T21:00:00.000000Z", "2025-01-03T21:00:00.000000Z",
                  "2025-01-06T21:00:00.000000Z")
    predictions = [
        {"sid": "S1", "signal_at": d1, "score": 1.0},
        {"sid": "S2", "signal_at": d1, "score": 1.0},
        {"sid": "S1", "signal_at": d2, "score": 1.0},
        {"sid": "S2", "signal_at": d2, "score": 2.0},
        {"sid": "S1", "signal_at": d3, "score": 1.0},
        {"sid": "S2", "signal_at": d3, "score": 2.0},
        {"sid": "S3", "signal_at": d3, "score": 3.0},
    ]
    labels = [
        {"sid": "S1", "signal_at": d1, "value": 0.1, "label_known_at": "2025-01-04T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S2", "signal_at": d1, "value": 0.2, "label_known_at": "2025-01-04T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S1", "signal_at": d2, "value": 0.1, "label_known_at": "2025-01-04T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S2", "signal_at": d2, "value": None, "label_known_at": "2025-01-04T21:00:00.000000Z", "reason": "UNMATURED"},
        {"sid": "S1", "signal_at": d3, "value": None, "label_known_at": "2025-01-07T21:00:00.000000Z", "reason": "UNMATURED"},
        {"sid": "S2", "signal_at": d3, "value": None, "label_known_at": "2025-01-07T21:00:00.000000Z", "reason": "UNMATURED"},
        {"sid": "S3", "signal_at": d3, "value": None, "label_known_at": "2025-01-07T21:00:00.000000Z", "reason": "UNMATURED"},
    ]
    expected = [(f"S{i}", d) for d in (d1, d2, d3) for i in (1, 2, 3)]
    result = security_fold_metrics(predictions, labels, expected_keys=expected)
    assert result["ic_days"] == 0
    assert result["mean_rank_ic"] is None
    assert result["day_reasons"] == {"CONSTANT": 1, "LOW_NAMES": 1, "NO_VALID_PAIR": 1}
    assert result["known_at"] == "2025-01-07T21:00:00.000000Z"


def test_market_fold_metrics_correlates_timing_scores_with_equal_weight_returns():
    d1, d2, d3 = ("2025-01-02T21:00:00.000000Z", "2025-01-03T21:00:00.000000Z",
                  "2025-01-06T21:00:00.000000Z")
    predictions = [
        {"sid": "DEMO", "signal_at": d1, "score": 0.01},
        {"sid": "DEMO", "signal_at": d2, "score": 0.02},
        {"sid": "DEMO", "signal_at": d3, "score": 0.03},
    ]
    labels = [
        {"sid": "S1", "signal_at": d1, "value": 0.01, "label_known_at": "2025-01-04T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S2", "signal_at": d1, "value": 0.03, "label_known_at": "2025-01-04T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S1", "signal_at": d2, "value": 0.05, "label_known_at": "2025-01-06T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S2", "signal_at": d2, "value": None, "label_known_at": "2025-01-06T21:00:00.000000Z", "reason": "UNMATURED"},
        {"sid": "S1", "signal_at": d3, "value": 0.09, "label_known_at": "2025-01-07T21:00:00.000000Z", "reason": "OK"},
        {"sid": "S2", "signal_at": d3, "value": 0.11, "label_known_at": "2025-01-07T21:00:00.000000Z", "reason": "OK"},
    ]
    expected = [(f"S{i}", d) for d in (d1, d2, d3) for i in (1, 2)]
    result = market_fold_metrics(predictions, labels, expected_keys=expected)
    # Realized market returns: 0.02, 0.05, 0.10 -> scores 0.01,0.02,0.03 are perfectly rank aligned.
    assert result["signal_days"] == 3
    assert result["ic_days"] == 3
    assert result["market_ic"] == pytest.approx(1.0, abs=1e-12)
    assert result["prediction_valid"] == 3
    assert result["label_valid"] == 3
    assert result["paired"] == 3
    assert result["known_at"] == "2025-01-07T21:00:00.000000Z"


def test_market_fold_metrics_degenerate_and_rank_ic_validation():
    assert rank_ic([1, 2], [1, 2]) == (pytest.approx(1.0), "OK")
    assert rank_ic([1], [1]) == (None, "LOW_NAMES")
    assert rank_ic([1, 1], [1, 2]) == (None, "CONSTANT")
    result = market_fold_metrics([], [], expected_keys=[])
    assert result["market_ic"] is None
    assert result["ic_days"] == 0
    assert result["known_at"] is None
