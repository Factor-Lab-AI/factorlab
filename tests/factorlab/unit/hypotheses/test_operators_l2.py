"""Hand-computed unit tests for controlled L2 factor operators."""

from __future__ import annotations

import math

import pytest

from factorlab.six.hypotheses.operators_l2 import compute_factor

S0 = "2025-01-02T21:00:00.000000Z"
S1 = "2025-01-03T21:00:00.000000Z"
S2 = "2025-01-06T21:00:00.000000Z"
S3 = "2025-01-07T21:00:00.000000Z"
S4 = "2025-01-08T21:00:00.000000Z"
S5 = "2025-01-09T21:00:00.000000Z"
SESSIONS = (S0, S1, S2, S3, S4, S5)
CLOSES = (80.0, 90.0, 100.0, 105.0, 107.0, 110.0)
NAME = "hyp_factor_1"


def _bar(sid, index, close, *, open_price=1.0, available_at=None, bar_end=None, **extra):
    at = SESSIONS[index] if bar_end is None else bar_end
    row = {
        "sid": sid,
        "bar_end": at,
        "available_at": at if available_at is None else available_at,
        "open": open_price,
        "close": close,
    }
    row.update(extra)
    return row


def _sessions(indices=range(len(SESSIONS))):
    return [{"bar_end": SESSIONS[i], "available_at": SESSIONS[i]} for i in indices]


def _membership(*sids):
    return [
        {"sid": sid, "start": "2025-01-01", "available_at": S0}
        for sid in sids
    ]


def _bars(sid, closes=CLOSES, *, skip=()):
    return [
        _bar(sid, index, close)
        for index, close in enumerate(closes)
        if index not in skip
    ]


def _dataset(*, sessions=True, closes_a=CLOSES, skip_a=(), closes_b=CLOSES, skip_b=()):
    data = {
        "bars": _bars("A", closes_a, skip=skip_a) + _bars("B", closes_b, skip=skip_b),
        "membership": _membership("A", "B"),
    }
    if sessions:
        data["sessions"] = _sessions()
    return data


def test_price_return_hand_computed_with_calendar_and_direction():
    data = _dataset()
    rows = compute_factor(NAME, "price_return", data, [S5], {"lookback": 3, "direction": 1})
    assert [row["sid"] for row in rows] == ["A", "B"]
    for row in rows:
        assert row["name"] == NAME
        assert row["signal_at"] == S5
        assert row["available_at"] == S5
        assert row["reason"] == "OK"
        assert type(row["value"]) is float
        assert math.isfinite(row["value"])
        # 110 / 100 - 1 = 0.1 by session calendar index (s5 - s2).
        assert row["value"] == pytest.approx(0.1, abs=1e-12)

    rows_two = compute_factor(NAME, "price_return", data, [S5], {"lookback": 2, "direction": 1})
    for row in rows_two:
        # 110 / 105 - 1 = 1/21.
        assert row["value"] == pytest.approx(110.0 / 105.0 - 1.0, abs=1e-12)
    rows_neg = compute_factor(NAME, "price_return", data, [S5], {"lookback": 2, "direction": -1})
    for row in rows_neg:
        assert row["value"] == pytest.approx(-(110.0 / 105.0 - 1.0), abs=1e-12)


def test_price_return_insufficient_history_and_missing_inputs():
    data = _dataset()
    rows_s2 = compute_factor(NAME, "price_return", data, [S2], {"lookback": 3, "direction": 1})
    assert [(r["sid"], r["value"], r["reason"]) for r in rows_s2] == [
        ("A", None, "INSUFFICIENT_HISTORY"),
        ("B", None, "INSUFFICIENT_HISTORY"),
    ]
    # At s2 (index 2) lookback 2 uses s0 and succeeds: 100 / 80 - 1.
    rows_s2_ok = compute_factor(NAME, "price_return", data, [S2], {"lookback": 2, "direction": 1})
    for row in rows_s2_ok:
        assert row["reason"] == "OK"
        assert row["value"] == pytest.approx(100.0 / 80.0 - 1.0, abs=1e-12)

    # Base close invalid variants at s2 for lookback=3 at s5.
    for bad in (None, 0.0, -5.0, float("nan"), float("inf"), True, "100"):
        bars = _bars("A")
        bars[2]["close"] = bad
        dataset = {"bars": bars, "sessions": _sessions(), "membership": _membership("A")}
        rows = compute_factor(NAME, "price_return", dataset, [S5], {"lookback": 3, "direction": 1})
        assert rows == [{
            "name": NAME,
            "sid": "A",
            "signal_at": S5,
            "available_at": S5,
            "value": None,
            "reason": "MISSING_INPUT",
        }]

    # Base bar missing the close key entirely.
    bars = _bars("A")
    del bars[2]["close"]
    dataset = {"bars": bars, "sessions": _sessions(), "membership": _membership("A")}
    rows = compute_factor(NAME, "price_return", dataset, [S5], {"lookback": 3, "direction": 1})
    assert rows[0]["value"] is None and rows[0]["reason"] == "MISSING_INPUT"

    # Current close invalid variants at s5.
    for bad in (None, float("nan"), float("-inf"), False):
        bars = _bars("A")
        bars[5]["close"] = bad
        dataset = {"bars": bars, "sessions": _sessions(), "membership": _membership("A")}
        rows = compute_factor(NAME, "price_return", dataset, [S5], {"lookback": 3, "direction": 1})
        assert rows[0]["value"] is None and rows[0]["reason"] == "MISSING_INPUT"

    # Missing current bar for A at s5: A MISSING_INPUT, B still OK.
    data = _dataset(skip_a=(5,))
    rows = compute_factor(NAME, "price_return", data, [S5], {"lookback": 3, "direction": 1})
    by_sid = {r["sid"]: r for r in rows}
    assert by_sid["A"]["value"] is None and by_sid["A"]["reason"] == "MISSING_INPUT"
    assert by_sid["B"]["reason"] == "OK"
    assert by_sid["B"]["value"] == pytest.approx(0.1, abs=1e-12)

    # Missing base bar row entirely (A has no s2 row).
    data = _dataset(skip_a=(2,))
    rows = compute_factor(NAME, "price_return", data, [S5], {"lookback": 3, "direction": 1})
    by_sid = {r["sid"]: r for r in rows}
    assert by_sid["A"]["value"] is None and by_sid["A"]["reason"] == "MISSING_INPUT"
    assert by_sid["B"]["value"] == pytest.approx(0.1, abs=1e-12)

    # Non-finite result from overflow is rejected as MISSING_INPUT.
    bars = _bars("A")
    bars[2]["close"] = 1e-300
    bars[5]["close"] = 1e308
    dataset = {"bars": bars, "sessions": _sessions(), "membership": _membership("A")}
    rows = compute_factor(NAME, "price_return", dataset, [S5], {"lookback": 3, "direction": 1})
    assert rows[0]["value"] is None and rows[0]["reason"] == "MISSING_INPUT"


def test_price_return_middle_gap_keeps_calendar_slot_and_ignores_future_revisions():
    # Missing s3 for both sids must not shift endpoints: s5 - lookback 3 -> s2.
    data = _dataset(skip_a=(3,), skip_b=(3,))
    rows = compute_factor(NAME, "price_return", data, [S5], {"lookback": 3, "direction": 1})
    for row in rows:
        assert row["reason"] == "OK"
        assert row["value"] == pytest.approx(0.1, abs=1e-12)

    # sessions drive the calendar: with s3 in sessions and no s3 bar, lookback=2 at s5 -> s3 missing.
    data = {
        "bars": _bars("A", skip=(3,)),
        "sessions": _sessions(),
        "membership": _membership("A"),
    }
    rows = compute_factor(NAME, "price_return", data, [S5], {"lookback": 2, "direction": 1})
    assert rows[0]["value"] is None and rows[0]["reason"] == "MISSING_INPUT"

    # Without sessions, the bar calendar has [s0, s1, s2, s4, s5]; lookback=2 at s5 -> s2.
    data_no_sessions = {
        "bars": _bars("A", skip=(3,)),
        "membership": _membership("A"),
    }
    rows = compute_factor(NAME, "price_return", data_no_sessions, [S5], {"lookback": 2, "direction": 1})
    assert rows[0]["reason"] == "OK"
    assert rows[0]["value"] == pytest.approx(0.1, abs=1e-12)


def test_price_return_ignores_future_rows_and_filters_membership():
    bars = _bars("A")
    # Future revision of s5 close after signal must not affect S5.
    bars.append(_bar("A", 5, 999.0, available_at="2025-01-09T21:00:00.000001Z"))
    # Future bar/session row after S5 must not enter the visible calendar as of S5.
    bars.append(_bar(
        "A",
        5,
        110.0,
        bar_end="2025-01-10T21:00:00.000000Z",
        available_at="2025-01-10T21:00:00.000000Z",
    ))
    membership = _membership("A")
    membership.append({
        "sid": "C",
        "start": "2025-01-01",
        "available_at": "2025-01-09T21:00:00.000001Z",
    })
    membership.append({
        "sid": "D",
        "start": "2025-01-01",
        "end_excl": "2025-01-05",
        "available_at": S0,
    })
    data = {"bars": bars, "sessions": _sessions(), "membership": membership}
    rows = compute_factor(NAME, "price_return", data, [S5], {"lookback": 3, "direction": 1})
    assert [r["sid"] for r in rows] == ["A"]
    assert rows[0]["value"] == pytest.approx(0.1, abs=1e-12)

    # Earlier signal S3 must not see the future revision: s3 close remains 105.
    rows_s3 = compute_factor(NAME, "price_return", data, [S3], {"lookback": 2, "direction": 1})
    assert [r["sid"] for r in rows_s3] == ["A"]
    assert rows_s3[0]["value"] == pytest.approx(105.0 / 90.0 - 1.0, abs=1e-12)


def test_price_return_non_session_signals_and_empty_calendar_do_not_raise():
    data = _dataset()
    other = "2025-01-10T21:00:00.000000Z"
    rows = compute_factor(NAME, "price_return", data, [other], {"lookback": 1, "direction": 1})
    assert [(r["sid"], r["signal_at"], r["value"], r["reason"]) for r in rows] == [
        ("A", other, None, "INSUFFICIENT_HISTORY"),
        ("B", other, None, "INSUFFICIENT_HISTORY"),
    ]

    empty_calendar = {"bars": [], "membership": _membership("A", "B")}
    rows = compute_factor(NAME, "price_return", empty_calendar, [S5], {"lookback": 1, "direction": 1})
    assert [(r["sid"], r["value"], r["reason"]) for r in rows] == [
        ("A", None, "INSUFFICIENT_HISTORY"),
        ("B", None, "INSUFFICIENT_HISTORY"),
    ]

    assert compute_factor(NAME, "price_return", data, [], {"lookback": 1, "direction": 1}) == []

    # Signal order is preserved; rows within each signal are sorted by sid ascending.
    rows = compute_factor(NAME, "price_return", data, [S5, S3], {"lookback": 2, "direction": 1})
    assert [(r["signal_at"], r["sid"]) for r in rows] == [
        (S5, "A"),
        (S5, "B"),
        (S3, "A"),
        (S3, "B"),
    ]
    assert rows[0]["value"] == pytest.approx(110.0 / 105.0 - 1.0, abs=1e-12)
    assert rows[2]["value"] == pytest.approx(105.0 / 90.0 - 1.0, abs=1e-12)


def test_intraday_return_hand_computed_and_uses_visible_current_bar():
    bars = [
        _bar("A", 2, 55.0, open_price=50.0),
        _bar("B", 2, 20.0, open_price=25.0),
    ]
    data = {"bars": bars, "membership": _membership("A", "B")}
    rows = compute_factor(NAME, "intraday_return", data, [S2], {"direction": 1})
    assert [(r["sid"], r["reason"]) for r in rows] == [("A", "OK"), ("B", "OK")]
    assert rows[0]["value"] == pytest.approx(55.0 / 50.0 - 1.0, abs=1e-12)
    assert rows[1]["value"] == pytest.approx(20.0 / 25.0 - 1.0, abs=1e-12)
    assert rows[0]["available_at"] == S2 and rows[0]["signal_at"] == S2

    rows = compute_factor(NAME, "intraday_return", data, [S2], {"direction": -1})
    assert rows[0]["value"] == pytest.approx(-(55.0 / 50.0 - 1.0), abs=1e-12)
    assert rows[1]["value"] == pytest.approx(-(20.0 / 25.0 - 1.0), abs=1e-12)

    # Future revision at the same bar_end must be ignored.
    future = _bar("A", 2, 90.0, open_price=50.0, available_at="2025-01-06T21:00:00.000001Z")
    data_future = {"bars": bars + [future], "membership": _membership("A", "B")}
    rows = compute_factor(NAME, "intraday_return", data_future, [S2], {"direction": 1})
    assert rows[0]["value"] == pytest.approx(0.1, abs=1e-12)


def test_intraday_return_missing_inputs_and_non_session_signal():
    for mutate in (
        lambda bar: bar.pop("open"),
        lambda bar: bar.pop("close"),
        lambda bar: bar.update(open=0.0),
        lambda bar: bar.update(open=-1.0),
        lambda bar: bar.update(open=None),
        lambda bar: bar.update(close=float("nan")),
        lambda bar: bar.update(open=True),
    ):
        bar = _bar("A", 2, 55.0, open_price=50.0)
        mutate(bar)
        data = {
            "bars": [bar, _bar("B", 2, 20.0, open_price=25.0)],
            "membership": _membership("A", "B"),
        }
        rows = compute_factor(NAME, "intraday_return", data, [S2], {"direction": 1})
        by_sid = {r["sid"]: r for r in rows}
        assert by_sid["A"]["value"] is None and by_sid["A"]["reason"] == "MISSING_INPUT"
        assert by_sid["B"]["reason"] == "OK"

    # B has no row at S2 at all.
    data = {"bars": [_bar("A", 2, 55.0, open_price=50.0)], "membership": _membership("A", "B")}
    rows = compute_factor(NAME, "intraday_return", data, [S2], {"direction": 1})
    by_sid = {r["sid"]: r for r in rows}
    assert by_sid["B"]["value"] is None and by_sid["B"]["reason"] == "MISSING_INPUT"

    # Overflow to a non-finite result is rejected as MISSING_INPUT.
    data = {"bars": [_bar("A", 2, 1e308, open_price=1e-300)], "membership": _membership("A")}
    rows = compute_factor(NAME, "intraday_return", data, [S2], {"direction": 1})
    assert rows[0]["value"] is None and rows[0]["reason"] == "MISSING_INPUT"

    # A non-session time has no visible bar at that time.
    other = "2025-01-10T21:00:00.000000Z"
    data = {"bars": [_bar("A", 2, 55.0, open_price=50.0)], "membership": _membership("A")}
    rows = compute_factor(NAME, "intraday_return", data, [other], {"direction": 1})
    assert rows[0]["value"] is None and rows[0]["reason"] == "MISSING_INPUT"


def test_return_spread_hand_computed_and_history_window():
    data = _dataset()
    expected = (110.0 / 105.0 - 1.0) - (110.0 / 90.0 - 1.0)
    rows = compute_factor(
        NAME, "return_spread", data, [S5], {"short": 2, "long": 4, "direction": 1}
    )
    assert [r["sid"] for r in rows] == ["A", "B"]
    for row in rows:
        assert row["reason"] == "OK"
        assert row["value"] == pytest.approx(expected, abs=1e-12)

    rows_neg = compute_factor(
        NAME, "return_spread", data, [S5], {"short": 2, "long": 4, "direction": -1}
    )
    for row in rows_neg:
        assert row["value"] == pytest.approx(-expected, abs=1e-12)

    # index < long is insufficient history; index == long succeeds.
    for at in (S2, S3):
        rows = compute_factor(
            NAME, "return_spread", data, [at], {"short": 2, "long": 4, "direction": 1}
        )
        assert [(r["sid"], r["value"], r["reason"]) for r in rows] == [
            ("A", None, "INSUFFICIENT_HISTORY"),
            ("B", None, "INSUFFICIENT_HISTORY"),
        ]
    rows_s4 = compute_factor(
        NAME, "return_spread", data, [S4], {"short": 2, "long": 4, "direction": 1}
    )
    expected_s4 = (107.0 / 100.0 - 1.0) - (107.0 / 80.0 - 1.0)
    for row in rows_s4:
        assert row["reason"] == "OK"
        assert row["value"] == pytest.approx(expected_s4, abs=1e-12)

    # Intermediate session s4 missing does not affect endpoints s5/s3/s1.
    data_gap = _dataset(skip_a=(4,))
    rows = compute_factor(
        NAME, "return_spread", data_gap, [S5], {"short": 2, "long": 4, "direction": 1}
    )
    by_sid = {r["sid"]: r for r in rows}
    assert by_sid["A"]["reason"] == "OK"
    assert by_sid["A"]["value"] == pytest.approx(expected, abs=1e-12)
    assert by_sid["B"]["value"] == pytest.approx(expected, abs=1e-12)


def test_return_spread_missing_endpoints_and_sessions_calendar():
    # Missing short endpoint s3 for A.
    data = _dataset(skip_a=(3,))
    rows = compute_factor(NAME, "return_spread", data, [S5], {"short": 2, "long": 4, "direction": 1})
    by_sid = {r["sid"]: r for r in rows}
    assert by_sid["A"]["value"] is None and by_sid["A"]["reason"] == "MISSING_INPUT"
    assert by_sid["B"]["reason"] == "OK"

    # Missing long endpoint s1 for A.
    data = _dataset(skip_a=(1,))
    rows = compute_factor(NAME, "return_spread", data, [S5], {"short": 2, "long": 4, "direction": 1})
    by_sid = {r["sid"]: r for r in rows}
    assert by_sid["A"]["value"] is None and by_sid["A"]["reason"] == "MISSING_INPUT"
    assert by_sid["B"]["reason"] == "OK"

    # Missing current bar at s5 for A.
    data = _dataset(skip_a=(5,))
    rows = compute_factor(NAME, "return_spread", data, [S5], {"short": 2, "long": 4, "direction": 1})
    by_sid = {r["sid"]: r for r in rows}
    assert by_sid["A"]["value"] is None and by_sid["A"]["reason"] == "MISSING_INPUT"
    assert by_sid["B"]["reason"] == "OK"

    # Invalid endpoint prices: non-number/non-finite/zero/negative bases, invalid current.
    for index, bad in (
        (3, None),
        (3, 0.0),
        (3, -1.0),
        (1, float("nan")),
        (1, float("inf")),
        (1, True),
        (5, None),
        (5, float("nan")),
    ):
        bars = _bars("A")
        bars[index]["close"] = bad
        dataset = {"bars": bars, "sessions": _sessions(), "membership": _membership("A")}
        rows = compute_factor(
            NAME, "return_spread", dataset, [S5], {"short": 2, "long": 4, "direction": 1}
        )
        assert rows[0]["value"] is None and rows[0]["reason"] == "MISSING_INPUT"

    # Missing bar row entirely at s1 and at s3.
    for skipped in (1, 3):
        dataset = {
            "bars": _bars("A", skip=(skipped,)),
            "sessions": _sessions(),
            "membership": _membership("A"),
        }
        rows = compute_factor(
            NAME, "return_spread", dataset, [S5], {"short": 2, "long": 4, "direction": 1}
        )
        assert rows[0]["value"] is None and rows[0]["reason"] == "MISSING_INPUT"

    # Overflow guard.
    bars = _bars("A")
    bars[3]["close"] = 1e-300
    bars[5]["close"] = 1e308
    dataset = {"bars": bars, "sessions": _sessions(), "membership": _membership("A")}
    rows = compute_factor(
        NAME, "return_spread", dataset, [S5], {"short": 2, "long": 4, "direction": 1}
    )
    assert rows[0]["value"] is None and rows[0]["reason"] == "MISSING_INPUT"

    # sessions defines the calendar when only s0,s1,s3,s5 bars exist:
    # short=2 -> s3, long=4 -> s1: both endpoints available.
    bars = [_bar("A", index, CLOSES[index]) for index in (0, 1, 3, 5)]
    dataset = {"bars": bars, "sessions": _sessions(), "membership": _membership("A")}
    rows = compute_factor(
        NAME, "return_spread", dataset, [S5], {"short": 2, "long": 4, "direction": 1}
    )
    expected = (110.0 / 105.0 - 1.0) - (110.0 / 90.0 - 1.0)
    assert rows[0]["reason"] == "OK"
    assert rows[0]["value"] == pytest.approx(expected, abs=1e-12)

    # Non-session signal -> INSUFFICIENT_HISTORY without raising.
    other = "2025-01-10T21:00:00.000000Z"
    data = _dataset()
    rows = compute_factor(
        NAME, "return_spread", data, [other], {"short": 2, "long": 4, "direction": 1}
    )
    assert [(r["sid"], r["value"], r["reason"]) for r in rows] == [
        ("A", None, "INSUFFICIENT_HISTORY"),
        ("B", None, "INSUFFICIENT_HISTORY"),
    ]


@pytest.mark.parametrize(
    ("operator", "params"),
    [
        ("price_return", {}),
        ("price_return", {"lookback": 3}),
        ("price_return", {"direction": 1}),
        ("price_return", {"lookback": 3, "direction": 1, "extra": 0}),
        ("price_return", {"lookback": 0, "direction": 1}),
        ("price_return", {"lookback": 121, "direction": 1}),
        ("price_return", {"lookback": True, "direction": 1}),
        ("price_return", {"lookback": 3.0, "direction": 1}),
        ("price_return", {"lookback": "3", "direction": 1}),
        ("price_return", {"lookback": 3, "direction": 0}),
        ("price_return", {"lookback": 3, "direction": 2}),
        ("price_return", {"lookback": 3, "direction": True}),
        ("price_return", {"lookback": 3, "direction": 1.0}),
        ("intraday_return", {}),
        ("intraday_return", {"direction": 1, "extra": 1}),
        ("intraday_return", {"direction": 0}),
        ("intraday_return", {"direction": True}),
        ("intraday_return", {"direction": 1.0}),
        ("return_spread", {}),
        ("return_spread", {"short": 2, "long": 4}),
        ("return_spread", {"short": 2, "long": 4, "direction": 1, "extra": 0}),
        ("return_spread", {"short": 0, "long": 4, "direction": 1}),
        ("return_spread", {"short": 4, "long": 4, "direction": 1}),
        ("return_spread", {"short": 5, "long": 4, "direction": 1}),
        ("return_spread", {"short": 2, "long": 121, "direction": 1}),
        ("return_spread", {"short": 2, "long": 4.0, "direction": 1}),
        ("return_spread", {"short": True, "long": 4, "direction": 1}),
        ("return_spread", {"short": 2, "long": 4, "direction": 0}),
        ("return_spread", {"short": 2, "long": 4, "direction": -2}),
        ("return_spread", {"short": 2, "long": 4, "direction": 1.0}),
    ],
)
def test_param_mismatch_rejected(operator, params):
    data = {"bars": [], "membership": []}
    with pytest.raises(ValueError) as info:
        compute_factor(NAME, operator, data, [], params)
    assert str(info.value) == "PARAM_MISMATCH"


def test_unknown_operator_and_non_mapping_params_rejected():
    with pytest.raises(ValueError) as info:
        compute_factor(
            NAME,
            "momentum",
            {"bars": [], "membership": []},
            [],
            {"lookback": 1, "direction": 1},
        )
    assert str(info.value) == "UNKNOWN_OPERATOR"
    with pytest.raises(ValueError) as info:
        compute_factor(
            NAME,
            "price_return",
            {"bars": [], "membership": []},
            [],
            ["not", "mapping"],
        )
    assert str(info.value) == "PARAM_MISMATCH"


def test_boundary_params_accepted():
    data = {"bars": [], "membership": []}
    assert compute_factor(NAME, "price_return", data, [], {"lookback": 1, "direction": -1}) == []
    assert compute_factor(NAME, "price_return", data, [], {"lookback": 120, "direction": 1}) == []
    assert compute_factor(NAME, "intraday_return", data, [], {"direction": -1}) == []
    assert compute_factor(
        NAME, "return_spread", data, [], {"short": 1, "long": 120, "direction": 1}
    ) == []
