"""Unit tests for L2 causal time/revision helpers."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from factorlab.mining.causal import (
    format_instant,
    members_as_of,
    parse_instant,
    select_latest,
    session_grid,
    visible_bars,
)


def _bar(sid, bar_end, available_at, close, **extra):
    row = {
        "sid": sid,
        "bar_end": bar_end,
        "available_at": available_at,
        "close": close,
        "open": close,
        "volume": 100.0,
    }
    row.update(extra)
    return row


def test_parse_and_format_instant_are_utc_microseconds():
    parsed = parse_instant("2025-01-02T21:00:00Z")
    assert parsed == datetime(2025, 1, 2, 21, 0, tzinfo=timezone.utc)
    assert format_instant(parsed) == "2025-01-02T21:00:00.000000Z"
    offset = parse_instant("2025-01-03T05:00:00+08:00")
    assert format_instant(offset) == "2025-01-02T21:00:00.000000Z"


@pytest.mark.parametrize("bad", ["2025-01-02T21:00:00", "2025-01-02", "", None, 12])
def test_parse_instant_rejects_naive_or_invalid(bad):
    with pytest.raises(ValueError) as exc:
        parse_instant(bad)
    assert str(exc.value) in {"NAIVE_INSTANT", "INVALID_INSTANT"}


def test_select_latest_keeps_latest_visible_revision_per_logical_key():
    rows = [
        _bar("S1", "2025-01-02T21:00:00.000000Z", "2025-01-02T21:00:00.000000Z", 10.0),
        _bar("S1", "2025-01-02T21:00:00.000000Z", "2025-01-04T01:00:00.000000Z", 11.0),
        _bar("S1", "2025-01-03T21:00:00.000000Z", "2025-01-03T21:00:00.000000Z", 12.0),
        _bar("S2", "2025-01-02T21:00:00.000000Z", "2025-01-02T21:00:00.000000Z", 20.0),
    ]
    original = [dict(row) for row in rows]
    before = select_latest(rows, key_fields=("sid", "bar_end"), as_of="2025-01-03T21:00:00.000000Z")
    assert [(r["sid"], r["bar_end"], r["close"]) for r in before] == [
        ("S1", "2025-01-02T21:00:00.000000Z", 10.0),
        ("S1", "2025-01-03T21:00:00.000000Z", 12.0),
        ("S2", "2025-01-02T21:00:00.000000Z", 20.0),
    ]
    after = select_latest(rows, key_fields=("sid", "bar_end"), as_of="2025-01-04T01:00:00.000000Z")
    assert next(r for r in after if (r["sid"], r["bar_end"]) == ("S1", "2025-01-02T21:00:00.000000Z"))["close"] == 11.0
    assert rows == original


def test_select_latest_is_inclusive_at_as_of():
    rows = [
        _bar("S1", "2025-01-02T21:00:00.000000Z", "2025-01-02T21:00:00.000000Z", 10.0),
        _bar("S1", "2025-01-02T21:00:00.000000Z", "2025-01-02T22:00:00.000000Z", 11.0),
    ]
    picked = select_latest(rows, key_fields=("sid", "bar_end"), as_of="2025-01-02T22:00:00.000000Z")
    assert picked[0]["close"] == 11.0


def test_select_latest_rejects_ambiguous_identical_timestamp_revision():
    rows = [
        _bar("S1", "2025-01-02T21:00:00.000000Z", "2025-01-02T21:00:00.000000Z", 10.0),
        _bar("S1", "2025-01-02T21:00:00.000000Z", "2025-01-02T21:00:00.000000Z", 11.0),
    ]
    with pytest.raises(ValueError) as exc:
        select_latest(rows, key_fields=("sid", "bar_end"), as_of="2025-01-02T21:00:00.000000Z")
    assert str(exc.value) == "AMBIGUOUS_REVISION"


def test_select_latest_accepts_identical_duplicate_rows():
    row = _bar("S1", "2025-01-02T21:00:00.000000Z", "2025-01-02T21:00:00.000000Z", 10.0)
    assert select_latest([row, dict(row)], key_fields=("sid", "bar_end"), as_of="2025-01-02T21:00:00.000000Z") == [row]


def test_members_as_of_handles_date_only_half_open_and_prewindow_intervals():
    rows = [
        {"sid": "S1", "start": "2024-06-01", "end_excl": None, "available_at": "2024-06-01T00:00:00.000000Z"},
        {"sid": "S2", "start": "2024-06-01", "end_excl": "2025-01-03", "available_at": "2024-06-01T00:00:00.000000Z"},
        {"sid": "S3", "start": "2025-01-04", "end_excl": None, "available_at": "2025-01-04T00:00:00.000000Z"},
    ]
    assert members_as_of(rows, "2025-01-02T21:00:00.000000Z") == {"S1", "S2"}
    assert members_as_of(rows, "2025-01-03T21:00:00.000000Z") == {"S1"}
    assert members_as_of(rows, "2025-01-04T21:00:00.000000Z") == {"S1", "S3"}


def test_members_as_of_honours_availability_and_revisions():
    rows = [
        {"sid": "S1", "start": "2024-06-01", "end_excl": "2025-02-01", "available_at": "2024-06-01T00:00:00.000000Z"},
        {"sid": "S1", "start": "2024-06-01", "end_excl": "2025-01-02", "available_at": "2025-01-05T00:00:00.000000Z"},
        {"sid": "S2", "start": "2024-06-01", "end_excl": None, "available_at": "2025-01-10T00:00:00.000000Z"},
    ]
    assert members_as_of(rows, "2025-01-02T21:00:00.000000Z") == {"S1"}
    assert members_as_of(rows, "2025-01-05T00:00:00.000000Z") == set()
    assert members_as_of(rows, "2025-01-10T00:00:00.000000Z") == {"S2"}


def test_members_as_of_supports_instant_bounds_right_open():
    rows = [
        {"sid": "S1", "start": "2025-01-02T20:00:00.000000Z", "end_excl": "2025-01-02T21:00:00.000000Z",
         "available_at": "2024-01-01T00:00:00.000000Z"},
    ]
    assert members_as_of(rows, "2025-01-02T20:00:00.000000Z") == {"S1"}
    assert members_as_of(rows, "2025-01-02T21:00:00.000000Z") == set()


def test_session_grid_and_visible_bars_respect_as_of_revisions():
    rows = [
        _bar("S1", "2025-01-03T21:00:00.000000Z", "2025-01-03T21:00:00.000000Z", 10.0),
        _bar("S1", "2025-01-02T21:00:00.000000Z", "2025-01-02T21:00:00.000000Z", 9.0),
        _bar("S1", "2025-01-02T21:00:00.000000Z", "2025-01-04T01:00:00.000000Z", 9.5),
        _bar("S2", "2025-01-02T21:00:00.000000Z", "2025-01-02T21:00:00.000000Z", 20.0),
    ]
    assert session_grid(rows, "2025-01-03T21:00:00.000000Z") == [
        "2025-01-02T21:00:00.000000Z",
        "2025-01-03T21:00:00.000000Z",
    ]
    before = visible_bars(rows, "2025-01-03T21:00:00.000000Z")
    assert before["S1"]["2025-01-02T21:00:00.000000Z"]["close"] == 9.0
    after = visible_bars(rows, "2025-01-04T01:00:00.000000Z")
    assert after["S1"]["2025-01-02T21:00:00.000000Z"]["close"] == 9.5
    assert after["S2"]["2025-01-02T21:00:00.000000Z"]["close"] == 20.0
