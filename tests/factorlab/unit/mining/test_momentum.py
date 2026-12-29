"""Unit tests for the causal MOM operator over a market-session grid."""
from __future__ import annotations

import math

import pytest

from factorlab.mining.momentum import momentum_factor


def _sessions(count: int, start_day: int = 1) -> list[str]:
    return [f"2025-01-{start_day + i:02d}T21:00:00.000000Z" for i in range(count)]


def test_mom_20_matches_hand_computed_ratio():
    sessions = _sessions(21)
    closes = [100.0 * (1.0 + 0.005 * i) for i in range(21)]
    closes[-1] = 110.0
    value, reason = momentum_factor(sessions, closes, sessions[-1], lookback=20)
    assert reason == "OK"
    assert value == pytest.approx(0.10, abs=1e-12)


def test_mom_requires_lookback_plus_one_sessions():
    sessions = _sessions(20)
    closes = [100.0] * 20
    value, reason = momentum_factor(sessions, closes, sessions[-1], lookback=20)
    assert (value, reason) == (None, "WARMUP")


def test_middle_missing_close_keeps_value_empty():
    sessions = _sessions(21)
    closes = [100.0 + i for i in range(21)]
    closes[10] = None
    value, reason = momentum_factor(sessions, closes, sessions[-1], lookback=20)
    assert (value, reason) == (None, "MISSING_INPUT")


def test_non_finite_or_non_positive_close_is_missing():
    sessions = _sessions(4)
    for bad in (None, float("nan"), float("inf"), 0.0, -1.0):
        closes = [100.0] * 4
        closes[2] = bad
        assert momentum_factor(sessions, closes, sessions[-1], lookback=3) == (None, "MISSING_INPUT")


def test_signal_not_in_sessions_returns_no_signal_bar():
    sessions = _sessions(4)
    value, reason = momentum_factor(sessions, [100.0] * 4, "2025-03-01T21:00:00.000000Z", lookback=3)
    assert (value, reason) == (None, "NO_SIGNAL_BAR")


def test_future_sessions_after_signal_do_not_affect_value_or_reason():
    sessions = _sessions(6)
    closes = [100.0, 101.0, 103.0, 106.0, 200.0, 1.0]
    value, reason = momentum_factor(sessions, closes, sessions[3], lookback=3)
    assert reason == "OK"
    assert value == pytest.approx(0.06, abs=1e-12)


def test_constant_window_is_zero_not_missing():
    sessions = _sessions(3)
    assert momentum_factor(sessions, [50.0, 50.0, 50.0], sessions[-1], lookback=2) == (0.0, "OK")


def test_validation_rejects_bad_arguments():
    sessions = _sessions(2)
    with pytest.raises(ValueError) as exc:
        momentum_factor(sessions, [1.0], sessions[-1], lookback=1)
    assert str(exc.value) == "LENGTH_MISMATCH"
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError) as exc:
            momentum_factor(sessions, [1.0, 2.0], sessions[-1], lookback=bad)
        assert str(exc.value) == "INVALID_LOOKBACK"
    with pytest.raises(ValueError) as exc:
        momentum_factor(list(reversed(sessions)), [1.0, 2.0], sessions[-1], lookback=1)
    assert str(exc.value) == "UNSORTED_SESSIONS"
    assert math.isfinite(1.0)
