"""Unit tests for L2 forward labels with maturity and availability cutoffs."""
from __future__ import annotations

import pytest

from factorlab.mining.labels import forward_label


def _ts(day: int, hour: int = 21) -> str:
    return f"2025-01-{day:02d}T{hour:02d}:00:00.000000Z"


def _bar(sid, day, open_, available_day=None, available_hour=21, close=None):
    end = _ts(day)
    avail = _ts(available_day if available_day is not None else day, available_hour)
    return {
        "sid": sid,
        "bar_end": end,
        "available_at": avail,
        "open": open_,
        "close": open_ if close is None else close,
        "volume": 100.0,
    }


def _membership(sid="S1", start="2024-06-01", end_excl=None, available_at="2024-06-01T00:00:00.000000Z"):
    return {"sid": sid, "start": start, "end_excl": end_excl, "available_at": available_at}


def test_forward_label_uses_next_session_open_and_exit_open():
    bars = [
        _bar("S1", 1, 90.0), _bar("S1", 2, 100.0), _bar("S1", 3, 105.0), _bar("S1", 4, 110.0),
    ]
    result = forward_label("S1", _ts(1), bars, [_membership()], horizon=1,
                           known_as_of=_ts(4))
    assert result.reason == "OK"
    assert result.value == pytest.approx(0.05, abs=1e-12)
    assert result.entry_at == _ts(2)
    assert result.exit_at == _ts(3)
    assert result.label_known_at == _ts(3)


def test_horizon_two_uses_entry_plus_two_sessions():
    bars = [_bar("S1", d, 100.0 + d) for d in range(1, 6)]
    result = forward_label("S1", _ts(1), bars, [_membership()], horizon=2,
                           known_as_of=_ts(5))
    assert result.reason == "OK"
    assert result.value == pytest.approx(104.0 / 102.0 - 1.0, abs=1e-12)
    assert result.entry_at == _ts(2) and result.exit_at == _ts(4)


def test_signal_just_after_close_still_enters_next_session():
    bars = [_bar("S1", d, 100.0 + d) for d in range(1, 5)]
    result = forward_label("S1", _ts(1, 22), bars, [_membership()], horizon=1,
                           known_as_of=_ts(4))
    assert result.reason == "OK"
    assert result.entry_at == _ts(2) and result.exit_at == _ts(3)


def test_not_member_at_signal_is_rejected_even_with_late_membership_revision():
    bars = [_bar("S1", d, 100.0 + d) for d in range(1, 5)]
    membership = [
        {"sid": "S1", "start": "2025-01-01", "end_excl": "2025-01-02",
         "available_at": "2025-01-01T00:00:00.000000Z"},
        {"sid": "S1", "start": "2025-01-01", "end_excl": "2025-02-01",
         "available_at": "2025-01-05T00:00:00.000000Z"},
    ]
    result = forward_label("S1", _ts(2), bars, membership, horizon=1, known_as_of=_ts(4))
    assert (result.value, result.reason) == (None, "NOT_MEMBER")


def test_missing_entry_or_exit_price_is_reported_separately():
    bars = [
        _bar("S1", 1, 100.0),
        {"sid": "S1", "bar_end": _ts(2), "available_at": _ts(2), "open": None,
         "close": 100.0, "volume": 100.0},
        _bar("S1", 3, 105.0),
        _bar("S1", 4, 110.0),
    ]
    missing_entry = forward_label("S1", _ts(1), bars, [_membership()], horizon=1, known_as_of=_ts(4))
    assert (missing_entry.value, missing_entry.reason) == (None, "MISSING_ENTRY")
    bars2 = [_bar("S1", 1, 100.0), _bar("S1", 2, 100.0), _bar("S1", 3, None), _bar("S1", 4, 110.0)]
    missing_exit = forward_label("S1", _ts(1), bars2, [_membership()], horizon=1, known_as_of=_ts(4))
    assert (missing_exit.value, missing_exit.reason) == (None, "MISSING_EXIT")


def test_horizon_beyond_known_cutoff_is_unmatured_not_missing():
    bars = [_bar("S1", d, 100.0 + d) for d in range(1, 5)]
    # Exit session for day-1 signal is day 3, known at day-3 close.
    result = forward_label("S1", _ts(1), bars, [_membership()], horizon=1,
                           known_as_of=_ts(2, 23))
    assert (result.value, result.reason) == (None, "UNMATURED")
    # Another security proves day 3 was a session but S1's exit row is only known later.
    bars_late = bars + [
        {"sid": "S1", "bar_end": _ts(3), "available_at": _ts(4, 1),
         "open": 105.0, "close": 105.0, "volume": 100.0},
        _bar("S2", 3, 50.0),
    ]
    # Replace the visible day-3 S1 row with a late-known revision only.
    bars_late = [b for b in bars_late if not (b["sid"] == "S1" and b["bar_end"] == _ts(3) and b["available_at"] == _ts(3))]
    result = forward_label("S1", _ts(1), bars_late, [_membership(), _membership("S2")],
                           horizon=1, known_as_of=_ts(3, 23))
    assert (result.value, result.reason) == (None, "UNMATURED")


def test_revision_visible_at_cutoff_changes_label_and_known_time():
    bars = [
        _bar("S1", 1, 100.0),
        _bar("S1", 2, 100.0),
        _bar("S1", 3, 105.0),
        {"sid": "S1", "bar_end": _ts(3), "available_at": _ts(4, 1),
         "open": 110.0, "close": 110.0, "volume": 100.0},
        _bar("S1", 4, 120.0),
    ]
    before = forward_label("S1", _ts(1), bars, [_membership()], horizon=1, known_as_of=_ts(3, 23))
    assert before.reason == "OK"
    assert before.value == pytest.approx(0.05, abs=1e-12)
    after = forward_label("S1", _ts(1), bars, [_membership()], horizon=1, known_as_of=_ts(4, 1))
    assert after.reason == "OK"
    assert after.value == pytest.approx(0.10, abs=1e-12)
    assert after.label_known_at == _ts(4, 1)


def test_validation_requires_positive_integer_horizon():
    bars = [_bar("S1", d, 100.0) for d in range(1, 4)]
    for bad in (0, -2, True, 1.5):
        with pytest.raises(ValueError) as exc:
            forward_label("S1", _ts(1), bars, [_membership()], horizon=bad)
        assert str(exc.value) == "INVALID_HORIZON"
