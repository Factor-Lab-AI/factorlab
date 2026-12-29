"""Unit tests for L3 causal helpers and maturity-aware forward labels."""
from __future__ import annotations

import pytest

from factorlab.training.causal import (
    format_instant,
    members_as_of,
    parse_instant,
    select_latest,
    session_grid,
)
from factorlab.training.labels import forward_label


def _ts(day: int, hour: int = 21) -> str:
    return f"2025-01-{day:02d}T{hour:02d}:00:00.000000Z"


def _bar(sid, day, open_, available_day=None, available_hour=21):
    end = _ts(day)
    avail = _ts(available_day if available_day is not None else day, available_hour)
    return {"sid": sid, "bar_end": end, "available_at": avail, "open": open_,
            "close": open_, "volume": 100.0}


def _membership(sid="S1", start="2024-06-01T00:00:00.000000Z", end_excl=None,
                available_at="2024-06-01T00:00:00.000000Z"):
    return {"sid": sid, "start": start, "end_excl": end_excl, "available_at": available_at}


def test_causal_helpers_handle_instants_revisions_and_membership():
    assert format_instant(parse_instant("2025-01-02T21:00:00Z")) == "2025-01-02T21:00:00.000000Z"
    rows = [
        {"sid": "S1", "bar_end": _ts(2), "available_at": _ts(2), "close": 10.0},
        {"sid": "S1", "bar_end": _ts(2), "available_at": _ts(3), "close": 11.0},
    ]
    assert select_latest(rows, key_fields=("sid", "bar_end"), as_of=_ts(2))[0]["close"] == 10.0
    assert select_latest(rows, key_fields=("sid", "bar_end"), as_of=_ts(3))[0]["close"] == 11.0
    assert session_grid(rows, _ts(2)) == [_ts(2)]
    members = [
        _membership("S1"),
        {"sid": "S2", "start": "2024-06-01T00:00:00.000000Z",
         "end_excl": "2025-01-03T00:00:00.000000Z",
         "available_at": "2024-06-01T00:00:00.000000Z"},
    ]
    assert members_as_of(members, _ts(2)) == {"S1", "S2"}
    assert members_as_of(members, _ts(3)) == {"S1"}


def test_forward_label_uses_next_open_and_maturity_cutoff():
    bars = [_bar("S1", 1, 90.0), _bar("S1", 2, 100.0), _bar("S1", 3, 105.0), _bar("S1", 4, 110.0)]
    result = forward_label("S1", _ts(1), bars, [_membership()], horizon=1, known_as_of=_ts(3))
    assert result.reason == "OK"
    assert result.value == pytest.approx(0.05, abs=1e-12)
    assert result.entry_at == _ts(2) and result.exit_at == _ts(3)
    assert result.label_known_at == _ts(3)
    early = forward_label("S1", _ts(1), bars, [_membership()], horizon=1, known_as_of=_ts(2, 23))
    assert (early.value, early.reason) == (None, "UNMATURED")


def test_forward_label_marks_missing_legs_and_revision_maturity():
    bars = [
        _bar("S1", 1, 100.0),
        _bar("S1", 2, 100.0),
        _bar("S1", 3, 105.0),
        {"sid": "S1", "bar_end": _ts(3), "available_at": _ts(4, 1),
         "open": 110.0, "close": 110.0, "volume": 100.0},
        _bar("S1", 4, 120.0),
    ]
    before = forward_label("S1", _ts(1), bars, [_membership()], horizon=1, known_as_of=_ts(3, 23))
    after = forward_label("S1", _ts(1), bars, [_membership()], horizon=1, known_as_of=_ts(4, 1))
    assert before.value == pytest.approx(0.05, abs=1e-12)
    assert after.value == pytest.approx(0.10, abs=1e-12)
    assert after.label_known_at == _ts(4, 1)
    missing_bars = [b for b in bars if not (b["sid"] == "S1" and b["bar_end"] == _ts(2))]
    missing_bars.append(_bar("S2", 2, 50.0))
    missing = forward_label("S1", _ts(1), missing_bars,
                            [_membership()], horizon=1, known_as_of=_ts(4))
    assert (missing.value, missing.reason) == (None, "MISSING_ENTRY")
    no_exit = forward_label("S1", _ts(1), [_bar("S1", 1, 100.0), _bar("S1", 2, 100.0), _bar("S1", 3, None)],
                            [_membership()], horizon=1, known_as_of=_ts(4))
    assert (no_exit.value, no_exit.reason) == (None, "MISSING_EXIT")
    not_member = forward_label("S1", _ts(2), bars, [_membership(end_excl="2025-01-02T00:00:00.000000Z")],
                               horizon=1, known_as_of=_ts(4))
    assert (not_member.value, not_member.reason) == (None, "NOT_MEMBER")
    with pytest.raises(ValueError) as exc:
        forward_label("S1", _ts(1), bars, [_membership()], horizon=0)
    assert str(exc.value) == "INVALID_HORIZON"
