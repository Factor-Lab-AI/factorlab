"""Unit tests for the pure minute-grid algorithm."""
from __future__ import annotations

import copy

import pytest

from factorlab.production.minute_grid import (
    classify_local_time,
    grid_slots,
    parse_sessions,
)

A_SHARE_SESSIONS = [["09:30", "11:30"], ["13:00", "15:00"]]


# --- parse_sessions -------------------------------------------------------


def test_parse_sessions_returns_minute_pairs_for_lists():
    assert parse_sessions([["09:30", "11:30"], ["13:00", "15:00"]]) == (
        (570, 690),
        (780, 900),
    )


def test_parse_sessions_accepts_tuples_and_adjacent_sessions():
    assert parse_sessions((("09:30", "11:30"), ("11:30", "15:00"))) == (
        (570, 690),
        (690, 900),
    )


def test_parse_sessions_accepts_mixed_nested_sequence_types():
    assert parse_sessions((["09:30", "11:30"], ("13:00", "15:00"))) == (
        (570, 690),
        (780, 900),
    )


def test_parse_sessions_single_session_and_midnight_bounds():
    assert parse_sessions([["00:00", "23:59"]]) == ((0, 1439),)
    assert parse_sessions([["08:00", "10:00"]]) == ((480, 600),)


def test_parse_sessions_returns_tuple_of_int_tuples():
    result = parse_sessions([["09:30", "11:30"]])
    assert type(result) is tuple
    assert type(result[0]) is tuple
    assert all(type(part) is int for part in result[0])


@pytest.mark.parametrize(
    "sessions",
    [
        [],
        (),
        [["09:30"]],
        [["09:30", "11:30", "12:00"]],
        [["09:30", "11:30"], None],
        [["09:30", "11:30"], 42],
        "09:30-11:30",
        None,
        123,
    ],
)
def test_parse_sessions_rejects_empty_or_malformed_entries(sessions):
    with pytest.raises(ValueError):
        parse_sessions(sessions)


@pytest.mark.parametrize(
    "bad_time",
    [
        "9:30",
        "24:00",
        "09:60",
        "09:30:00",
        "09-30",
        "0930",
        " 09:30",
        "09:30 ",
        "aa:bb",
        "09:3a",
        "",
    ],
)
def test_parse_sessions_rejects_malformed_hhmm(bad_time):
    for sessions in ([[bad_time, "15:00"]], [["09:30", bad_time]]):
        with pytest.raises(ValueError):
            parse_sessions(sessions)


@pytest.mark.parametrize(
    "sessions",
    [
        [[930, 900]],
        [[None, 900]],
        [[570, 690]],
        [["09:30", 900]],
    ],
)
def test_parse_sessions_rejects_non_string_times(sessions):
    with pytest.raises(ValueError):
        parse_sessions(sessions)


@pytest.mark.parametrize(
    "sessions",
    [
        [["09:30", "09:30"]],
        [["11:30", "09:30"]],
        [["13:00", "15:00"], ["09:30", "11:30"]],
        [["09:30", "12:00"], ["11:30", "15:00"]],
        [["09:30", "11:30"], ["11:00", "15:00"]],
        [["09:30", "11:30"], ["09:30", "11:30"]],
        [["09:30", "11:30"], ["10:00", "10:30"]],
        [["09:30", "11:30"], ["09:30", "10:00"]],
    ],
)
def test_parse_sessions_rejects_empty_inverted_overlapping_or_unsorted(sessions):
    with pytest.raises(ValueError):
        parse_sessions(sessions)


@pytest.mark.parametrize(
    "sessions",
    [
        [],
        [["9:30", "11:30"]],
        [["09:30", "09:30"]],
        [["13:00", "15:00"], ["09:30", "11:30"]],
        [["09:30", "12:00"], ["11:30", "15:00"]],
    ],
)
def test_parse_sessions_error_message_explains_reason_without_paths(sessions):
    with pytest.raises(ValueError) as excinfo:
        parse_sessions(sessions)
    message = str(excinfo.value)
    assert message.strip()
    assert "/" not in message


def test_parse_sessions_does_not_mutate_input():
    sessions = [["09:30", "11:30"], ["13:00", "15:00"]]
    before = copy.deepcopy(sessions)
    parse_sessions(sessions)
    assert sessions == before


# --- grid_slots -----------------------------------------------------------


def test_grid_slots_simple_session_end_of_bar_true():
    assert grid_slots([["08:00", "10:00"]], 30, end_of_bar=True) == (
        510,
        540,
        570,
        600,
    )


def test_grid_slots_simple_session_end_of_bar_false():
    assert grid_slots([["08:00", "10:00"]], 30, end_of_bar=False) == (
        480,
        510,
        540,
        570,
    )


def test_grid_slots_ashare_1m_end_of_bar_true():
    slots = grid_slots(A_SHARE_SESSIONS, 1, end_of_bar=True)
    assert len(slots) == 240
    assert slots[0] == 571
    assert slots[119] == 690
    assert slots[120] == 781
    assert slots[-1] == 900
    assert 570 not in slots
    assert 691 not in slots
    assert 780 not in slots
    assert 690 in slots
    assert 781 in slots


def test_grid_slots_ashare_1m_end_of_bar_false():
    slots = grid_slots(A_SHARE_SESSIONS, 1, end_of_bar=False)
    assert len(slots) == 240
    assert slots[0] == 570
    assert slots[119] == 689
    assert slots[120] == 780
    assert slots[-1] == 899
    assert 690 not in slots
    assert 900 not in slots


@pytest.mark.parametrize(
    ("interval", "end_of_bar", "expected"),
    [
        (5, True, (48, 575, 690, 785, 900)),
        (5, False, (48, 570, 685, 780, 895)),
        (15, True, (16, 585, 690, 795, 900)),
        (15, False, (16, 570, 675, 780, 885)),
    ],
)
def test_grid_slots_ashare_interval_counts_and_boundaries(
    interval, end_of_bar, expected
):
    slots = grid_slots(A_SHARE_SESSIONS, interval, end_of_bar=end_of_bar)
    count, first, seg1_last, seg2_first, last = expected
    per_segment = count // 2
    assert len(slots) == count
    assert slots[0] == first
    assert slots[per_segment - 1] == seg1_last
    assert slots[per_segment] == seg2_first
    assert slots[-1] == last


def test_grid_slots_15m_full_grid_does_not_span_lunch_break():
    assert grid_slots(A_SHARE_SESSIONS, 15, end_of_bar=True) == (
        585,
        600,
        615,
        630,
        645,
        660,
        675,
        690,
        795,
        810,
        825,
        840,
        855,
        870,
        885,
        900,
    )
    assert grid_slots(A_SHARE_SESSIONS, 15, end_of_bar=False) == (
        570,
        585,
        600,
        615,
        630,
        645,
        660,
        675,
        780,
        795,
        810,
        825,
        840,
        855,
        870,
        885,
    )


def test_grid_slots_adjacent_sessions_are_independent_and_deduplicated():
    sessions = [["09:30", "10:00"], ["10:00", "10:30"]]
    assert grid_slots(sessions, 15, end_of_bar=True) == (585, 600, 615, 630)
    assert grid_slots(sessions, 15, end_of_bar=False) == (570, 585, 600, 615)
    assert grid_slots(sessions, 30, end_of_bar=True) == (600, 630)
    assert grid_slots(sessions, 30, end_of_bar=False) == (570, 600)


def test_grid_slots_interval_equal_to_segment_length():
    assert grid_slots(A_SHARE_SESSIONS, 120, end_of_bar=True) == (690, 900)
    assert grid_slots(A_SHARE_SESSIONS, 120, end_of_bar=False) == (570, 780)


@pytest.mark.parametrize("end_of_bar", [True, False])
def test_grid_slots_returns_sorted_unique_tuple_of_ints(end_of_bar):
    slots = grid_slots(A_SHARE_SESSIONS, 5, end_of_bar=end_of_bar)
    assert type(slots) is tuple
    assert all(type(slot) is int for slot in slots)
    assert list(slots) == sorted(slots)
    assert len(slots) == len(set(slots))


@pytest.mark.parametrize("bad_interval", [0, -1, -5, True, False, 1.0, 5.0, "5", None])
def test_grid_slots_rejects_invalid_interval(bad_interval):
    with pytest.raises(ValueError):
        grid_slots([["08:00", "10:00"]], bad_interval, end_of_bar=True)


@pytest.mark.parametrize("interval", [7, 9, 45, 90, 180])
def test_grid_slots_rejects_interval_not_dividing_segment_length(interval):
    with pytest.raises(ValueError):
        grid_slots([["08:00", "10:00"]], interval, end_of_bar=True)


def test_grid_slots_rejects_when_any_segment_is_not_divisible():
    with pytest.raises(ValueError):
        grid_slots([["08:00", "09:00"], ["09:30", "10:20"]], 15, end_of_bar=False)


@pytest.mark.parametrize(
    "bad_sessions",
    [
        [],
        [["9:30", "11:30"]],
        [["09:30", "09:30"]],
        [["13:00", "15:00"], ["09:30", "11:30"]],
        [["09:30", "12:00"], ["11:30", "15:00"]],
    ],
)
def test_grid_slots_validates_sessions(bad_sessions):
    with pytest.raises(ValueError):
        grid_slots(bad_sessions, 30, end_of_bar=True)


def test_grid_slots_end_of_bar_is_keyword_only():
    with pytest.raises(TypeError):
        grid_slots([["08:00", "10:00"]], 30, True)  # type: ignore[misc]


def test_grid_slots_does_not_mutate_sessions():
    sessions = [["09:30", "11:30"], ["13:00", "15:00"]]
    before = copy.deepcopy(sessions)
    grid_slots(sessions, 5, end_of_bar=True)
    grid_slots(sessions, 5, end_of_bar=False)
    assert sessions == before


# --- classify_local_time --------------------------------------------------


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (9, 30, "OFF_GRID"),
        (9, 31, "ok"),
        (11, 29, "ok"),
        (11, 30, "ok"),
        (11, 31, "OFF_GRID"),
        (12, 0, "OFF_GRID"),
        (13, 0, "OFF_GRID"),
        (13, 1, "ok"),
        (14, 59, "ok"),
        (15, 0, "ok"),
        (15, 1, "OFF_GRID"),
        (0, 0, "OFF_GRID"),
        (23, 59, "OFF_GRID"),
    ],
)
def test_classify_local_time_ashare_1m_end_of_bar_true(hour, minute, expected):
    assert (
        classify_local_time(
            hour,
            minute,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=1,
            end_of_bar=True,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (9, 30, "ok"),
        (9, 31, "ok"),
        (11, 29, "ok"),
        (11, 30, "OFF_GRID"),
        (11, 31, "OFF_GRID"),
        (12, 0, "OFF_GRID"),
        (13, 0, "ok"),
        (13, 1, "ok"),
        (14, 59, "ok"),
        (15, 0, "OFF_GRID"),
        (15, 1, "OFF_GRID"),
        (0, 0, "OFF_GRID"),
    ],
)
def test_classify_local_time_ashare_1m_end_of_bar_false(hour, minute, expected):
    assert (
        classify_local_time(
            hour,
            minute,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=1,
            end_of_bar=False,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("end_of_bar", "hour", "minute", "expected"),
    [
        (True, 8, 0, "OFF_GRID"),
        (True, 8, 30, "ok"),
        (True, 9, 0, "ok"),
        (True, 9, 30, "ok"),
        (True, 10, 0, "ok"),
        (True, 10, 1, "OFF_GRID"),
        (True, 7, 59, "OFF_GRID"),
        (False, 8, 0, "ok"),
        (False, 8, 30, "ok"),
        (False, 9, 30, "ok"),
        (False, 10, 0, "OFF_GRID"),
        (False, 7, 59, "OFF_GRID"),
    ],
)
def test_classify_local_time_simple_session_30m(end_of_bar, hour, minute, expected):
    assert (
        classify_local_time(
            hour,
            minute,
            sessions=[["08:00", "10:00"]],
            interval_minutes=30,
            end_of_bar=end_of_bar,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("interval", "end_of_bar", "hour", "minute", "expected"),
    [
        (5, True, 9, 35, "ok"),
        (5, True, 9, 34, "OFF_GRID"),
        (5, True, 11, 30, "ok"),
        (5, True, 13, 5, "ok"),
        (5, True, 13, 0, "OFF_GRID"),
        (5, True, 15, 0, "ok"),
        (5, False, 9, 30, "ok"),
        (5, False, 11, 25, "ok"),
        (5, False, 11, 30, "OFF_GRID"),
        (5, False, 13, 0, "ok"),
        (5, False, 14, 55, "ok"),
        (5, False, 15, 0, "OFF_GRID"),
        (15, True, 9, 45, "ok"),
        (15, True, 9, 44, "OFF_GRID"),
        (15, True, 13, 15, "ok"),
        (15, True, 13, 0, "OFF_GRID"),
        (15, True, 15, 0, "ok"),
        (15, False, 9, 30, "ok"),
        (15, False, 11, 15, "ok"),
        (15, False, 11, 30, "OFF_GRID"),
        (15, False, 13, 0, "ok"),
        (15, False, 14, 45, "ok"),
        (15, False, 15, 0, "OFF_GRID"),
    ],
)
def test_classify_local_time_interval_and_end_of_bar_boundaries(
    interval, end_of_bar, hour, minute, expected
):
    assert (
        classify_local_time(
            hour,
            minute,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=interval,
            end_of_bar=end_of_bar,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("hour", "minute", "seconds", "microsecond"),
    [
        (9, 31, 1, 0),
        (9, 31, 0, 1),
        (9, 31, 59, 999999),
        (9, 30, 1, 0),
        (12, 0, 0, 1),
    ],
)
def test_classify_local_time_returns_subsecond_when_fraction_present(
    hour, minute, seconds, microsecond
):
    assert (
        classify_local_time(
            hour,
            minute,
            seconds=seconds,
            microsecond=microsecond,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=1,
            end_of_bar=True,
        )
        == "SUBSECOND"
    )


@pytest.mark.parametrize("hour", [-1, 24, 25, True, False, 9.0, "9", None])
def test_classify_local_time_rejects_invalid_hour(hour):
    with pytest.raises(ValueError):
        classify_local_time(
            hour,
            30,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=1,
            end_of_bar=True,
        )


@pytest.mark.parametrize("minute", [-1, 60, True, False, 30.0, "30", None])
def test_classify_local_time_rejects_invalid_minute(minute):
    with pytest.raises(ValueError):
        classify_local_time(
            9,
            minute,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=1,
            end_of_bar=True,
        )


@pytest.mark.parametrize("seconds", [-1, 60, True, False, 0.0, "0", None])
def test_classify_local_time_rejects_invalid_seconds(seconds):
    with pytest.raises(ValueError):
        classify_local_time(
            9,
            31,
            seconds=seconds,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=1,
            end_of_bar=True,
        )


@pytest.mark.parametrize("microsecond", [-1, 1_000_000, True, False, 0.0, "0", None])
def test_classify_local_time_rejects_invalid_microsecond(microsecond):
    with pytest.raises(ValueError):
        classify_local_time(
            9,
            31,
            microsecond=microsecond,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=1,
            end_of_bar=True,
        )


def test_classify_local_time_accepts_extreme_valid_clock_fields():
    assert (
        classify_local_time(
            0,
            0,
            seconds=0,
            microsecond=0,
            sessions=[["00:00", "01:00"]],
            interval_minutes=1,
            end_of_bar=False,
        )
        == "ok"
    )
    assert (
        classify_local_time(
            23,
            59,
            seconds=0,
            microsecond=0,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=1,
            end_of_bar=True,
        )
        == "OFF_GRID"
    )
    assert (
        classify_local_time(
            23,
            59,
            seconds=59,
            microsecond=999999,
            sessions=A_SHARE_SESSIONS,
            interval_minutes=1,
            end_of_bar=True,
        )
        == "SUBSECOND"
    )


@pytest.mark.parametrize(
    ("sessions", "interval_minutes"),
    [
        ([], 5),
        ([["9:30", "11:30"]], 5),
        ([["09:30", "09:30"]], 5),
        (A_SHARE_SESSIONS, 0),
        (A_SHARE_SESSIONS, -5),
        (A_SHARE_SESSIONS, True),
        (A_SHARE_SESSIONS, "5"),
        (A_SHARE_SESSIONS, 7),
    ],
)
def test_classify_local_time_rejects_invalid_grid_config(
    sessions, interval_minutes
):
    with pytest.raises(ValueError):
        classify_local_time(
            9,
            31,
            sessions=sessions,
            interval_minutes=interval_minutes,
            end_of_bar=True,
        )
    with pytest.raises(ValueError):
        classify_local_time(
            9,
            31,
            seconds=1,
            sessions=sessions,
            interval_minutes=interval_minutes,
            end_of_bar=True,
        )


def test_classify_local_time_does_not_mutate_sessions_and_returns_str():
    sessions = [["09:30", "11:30"], ["13:00", "15:00"]]
    before = copy.deepcopy(sessions)
    result = classify_local_time(
        9,
        31,
        sessions=sessions,
        interval_minutes=1,
        end_of_bar=True,
    )
    assert result == "ok"
    assert type(result) is str
    assert sessions == before


def test_classify_local_time_session_options_are_keyword_only():
    with pytest.raises(TypeError):
        classify_local_time(
            9, 31, A_SHARE_SESSIONS, 1, True  # type: ignore[misc]
        )
