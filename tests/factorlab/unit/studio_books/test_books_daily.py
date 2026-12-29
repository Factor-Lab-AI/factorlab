"""Unit tests for the pure daily-mode gate."""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone, tzinfo

import pytest

from factorlab.six.books_daily import daily_day

UTC = timezone.utc


class _NaiveInfo(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None


def test_event_at_equal_now_is_due() -> None:
    now = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    assert daily_day("2026-01-02T00:00:00Z", now, None) == "2026-01-02"


def test_past_event_is_due() -> None:
    now = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
    assert daily_day("2026-01-02T00:00:00Z", now, None) == "2026-01-02"


def test_past_event_with_offset_is_due() -> None:
    now = datetime(2026, 1, 2, 4, 0, tzinfo=UTC)
    assert daily_day("2026-01-01T22:00:00-05:00", now, None) == "2026-01-02"


def test_boundary_uses_utc_instants_across_offsets() -> None:
    now = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    assert daily_day("2026-01-02T02:00:00+02:00", now, None) == "2026-01-02"


def test_future_event_is_not_due() -> None:
    now = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    assert daily_day("2026-01-02T00:00:01Z", now, None) is None


def test_future_event_returns_none_even_when_last_local_day_differs() -> None:
    now = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    assert daily_day("2026-01-02T00:00:01Z", now, "2026-01-01") is None


def test_date_only_event_is_midnight_utc() -> None:
    tz = "Asia/Shanghai"
    before = datetime(2026, 1, 1, 23, 59, 59, tzinfo=UTC)
    at = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    assert daily_day("2026-01-02", before, None, tz) is None
    assert daily_day("2026-01-02", at, None, tz) == "2026-01-02"


def test_same_real_local_day_blocked_across_repeated_calls() -> None:
    tz = "Asia/Shanghai"
    event = "2026-01-02T00:00:00Z"
    first = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    assert daily_day(event, first, None, tz) == "2026-01-02"
    for now in (
        datetime(2026, 1, 2, 0, 0, tzinfo=UTC),
        datetime(2026, 1, 2, 8, 30, tzinfo=UTC),
        datetime(2026, 1, 2, 15, 59, 59, tzinfo=UTC),
    ):
        assert daily_day(event, now, "2026-01-02", tz) is None


def test_next_local_day_allowed() -> None:
    tz = "Asia/Shanghai"
    now = datetime(2026, 1, 4, 16, 0, tzinfo=UTC)
    assert daily_day("2026-01-02T00:00:00Z", now, "2026-01-02", tz) == "2026-01-05"
    assert daily_day("2026-01-02T00:00:00Z", now, "2026-01-05", tz) is None


def test_timezone_rollover_uses_local_day() -> None:
    now = datetime(2026, 1, 3, 2, 0, tzinfo=UTC)
    event = "2026-01-02T00:00:00Z"
    assert daily_day(event, now, None, "America/New_York") == "2026-01-02"
    assert daily_day(event, now, "2026-01-01", "America/New_York") == "2026-01-02"
    assert daily_day(event, now, "2026-01-02", "America/New_York") is None
    assert daily_day(event, now, "2026-01-02", "UTC") is None


def test_dst_local_date_rollover_session_vs_non_session() -> None:
    event = "2026-03-06T00:00:00Z"
    sunday = datetime(2026, 3, 9, 3, 30, tzinfo=UTC)
    assert daily_day(event, sunday, "2026-03-06", "America/New_York") is None
    assert daily_day(event, sunday, "2026-03-06", "UTC") == "2026-03-09"
    monday = datetime(2026, 3, 9, 4, 15, tzinfo=UTC)
    assert daily_day(event, monday, "2026-03-06", "America/New_York") == "2026-03-09"


def test_now_with_offset_compared_and_reported_in_utc() -> None:
    now = datetime(2026, 1, 3, 7, 0, tzinfo=timezone(timedelta(hours=8)))
    assert daily_day("2026-01-02T23:00:00Z", now, None) == "2026-01-02"
    assert daily_day("2026-01-02T23:00:01Z", now, None) is None


def test_equal_instant_with_offset_now_is_due() -> None:
    now = datetime(2026, 1, 2, 8, 0, tzinfo=timezone(timedelta(hours=8)))
    assert daily_day("2026-01-02T00:00:00Z", now, None) == "2026-01-02"


def test_same_local_day_as_last_returns_none() -> None:
    now = datetime(2026, 1, 2, 10, 0, tzinfo=UTC)
    assert daily_day("2026-01-02T00:00:00Z", now, "2026-01-02") is None


def test_repeated_calls_are_pure() -> None:
    now = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
    expected = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
    first = daily_day("2026-01-02T00:00:00Z", now, None, "Asia/Shanghai")
    second = daily_day("2026-01-02T00:00:00Z", now, None, "Asia/Shanghai")
    assert first == second == "2026-01-02"
    assert now == expected


@pytest.mark.parametrize(
    "day", ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"]
)
def test_original_books_daily_clocks_stay_positive(day: str) -> None:
    now = datetime.fromisoformat(f"{day}T15:00:00+00:00")
    assert daily_day(f"{day}T15:00:00Z", now, None) == day


@pytest.mark.parametrize("day", ["2026-01-03", "2026-01-04"])
def test_weekend_with_due_event_returns_none(day: str) -> None:
    now = datetime.fromisoformat(f"{day}T15:00:00+00:00")
    assert daily_day("2026-01-02T00:00:00Z", now, "2026-01-02", "UTC") is None


@pytest.mark.parametrize(
    ("day", "event_at", "last"),
    [
        ("2025-01-20", "2025-01-17T00:00:00Z", "2025-01-17"),
        ("2025-01-09", "2025-01-08T00:00:00Z", "2025-01-08"),
    ],
)
def test_xnys_holiday_with_due_event_returns_none(
    day: str, event_at: str, last: str
) -> None:
    now = datetime.fromisoformat(f"{day}T15:00:00+00:00")
    assert daily_day(event_at, now, last, "UTC") is None


@pytest.mark.parametrize(
    ("day", "last"),
    [
        ("2026-01-05", "2026-01-02"),
        ("2025-01-21", "2025-01-17"),
    ],
)
def test_next_xnys_session_after_closure_advances(day: str, last: str) -> None:
    now = datetime.fromisoformat(f"{day}T15:00:00+00:00")
    event = f"{last}T00:00:00Z"
    assert daily_day(event, now, last, "UTC") == day
    assert daily_day(event, now, day, "UTC") is None


def test_clock_rollback_never_readvances_consumed_day() -> None:
    event = "2025-03-01T00:00:00Z"
    day_10 = datetime(2025, 3, 10, 15, 0, tzinfo=UTC)
    day_11 = datetime(2025, 3, 11, 15, 0, tzinfo=UTC)
    first = daily_day(event, day_10, None, "UTC")
    assert first == "2025-03-10"
    second = daily_day(event, day_11, first, "UTC")
    assert second == "2025-03-11"
    rollback = daily_day(event, day_10, second, "UTC")
    assert rollback is None
    assert daily_day(event, day_11, second, "UTC") is None


def test_future_last_local_day_blocks_earlier_session() -> None:
    event = "2025-03-01T00:00:00Z"
    now = datetime(2025, 3, 10, 15, 0, tzinfo=UTC)
    assert daily_day(event, now, "2025-03-11", "UTC") is None


@pytest.mark.parametrize(
    "event_at",
    [
        None,
        123,
        1.5,
        float("nan"),
        float("inf"),
        "",
        "not-a-date",
        "nan",
        "inf",
        "2026-1-1",
        "2026-02-30",
        "2026-13-01",
        "2026-01-01T00:00:00",
        "2026-01-01T00:00:00+25:00",
        "2026-01-01T25:00:00Z",
        datetime(2026, 1, 1, tzinfo=UTC),
        date(2026, 1, 1),
    ],
)
def test_invalid_event_at_raises_value_error(event_at: object) -> None:
    now = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        daily_day(event_at, now, None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 1, 1, 0, 0),
        datetime(2026, 1, 1, 0, 0, tzinfo=_NaiveInfo()),
        date(2026, 1, 1),
        "2026-01-01T00:00:00Z",
        None,
        1767225600,
    ],
)
def test_invalid_now_raises_value_error(now: object) -> None:
    with pytest.raises(ValueError):
        daily_day("2026-01-01T00:00:00Z", now, None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "tz",
    [None, 123, "", "Mars/Olympus", "UTC+8", "America/New_York/Extra", b"UTC"],
)
def test_invalid_timezone_raises_value_error(tz: object) -> None:
    now = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        daily_day("2026-01-01T00:00:00Z", now, None, tz)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "last",
    [
        "",
        "2026-1-1",
        "not-a-date",
        "2026-02-30",
        "2026-01-01T00:00:00Z",
        20260101,
        date(2026, 1, 1),
        datetime(2026, 1, 1, tzinfo=UTC),
        ["2026-01-01"],
    ],
)
def test_invalid_last_local_day_raises_value_error(last: object) -> None:
    now = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        daily_day("2026-01-01T00:00:00Z", now, last)  # type: ignore[arg-type]


def test_validation_happens_even_when_not_due_or_blocked() -> None:
    future_now = datetime(2025, 12, 31, 0, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        daily_day("2026-01-01T00:00:00Z", future_now, None, "Mars/Olympus")
    blocked_now = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        daily_day("2026-01-02T00:00:00Z", blocked_now, "bad-day")


def test_missing_exchange_calendars_raises_value_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import factorlab.six.books_daily as books_daily

    monkeypatch.setitem(sys.modules, "exchange_calendars", None)
    books_daily._xnys_calendar.cache_clear()
    try:
        now = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
        with pytest.raises(ValueError):
            daily_day("2026-01-02T00:00:00Z", now, None)
    finally:
        books_daily._xnys_calendar.cache_clear()


def test_broken_exchange_calendar_raises_value_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import exchange_calendars

    import factorlab.six.books_daily as books_daily

    def _fail(*args: object, **kwargs: object) -> object:
        raise RuntimeError("broken calendar")

    monkeypatch.setattr(exchange_calendars, "get_calendar", _fail)
    books_daily._xnys_calendar.cache_clear()
    try:
        now = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
        with pytest.raises(ValueError):
            daily_day("2026-01-02T00:00:00Z", now, None)
    finally:
        books_daily._xnys_calendar.cache_clear()
