"""Unit tests for the pure financial-report YoY factor operator."""

from __future__ import annotations

import copy
from types import MappingProxyType

import pytest

from factorlab.mining.report_operator import profit_yoy

DECISION = "2025-11-15T00:00:00Z"


def _report(
    period_end: object,
    available_at: object,
    net_profit: object,
    **extra: object,
) -> dict[str, object]:
    row: dict[str, object] = {
        "period_end": period_end,
        "available_at": available_at,
        "net_profit": net_profit,
    }
    row.update(extra)
    return row


def _assert_error(code: str, reports: object, decision_at: object) -> None:
    with pytest.raises(ValueError) as exc_info:
        profit_yoy(reports, decision_at)
    assert str(exc_info.value) == code


def test_basic_yoy_positive_uses_latest_and_prior_year() -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", 200, sid="SYN"),
        _report(
            "2025-09-30",
            "2025-10-25T20:00:00Z",
            250,
            sid="SYN",
            extra_field="ignored",
        ),
    ]
    value, status = profit_yoy(reports, "2025-11-15T00:00:00.000000Z")
    assert status == "OK"
    assert isinstance(value, float)
    assert value == pytest.approx(0.25, rel=1e-12)


def test_basic_yoy_negative_when_profit_declines() -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", 100.0),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 75.0),
    ]
    value, status = profit_yoy(reports, DECISION)
    assert status == "OK"
    assert value == pytest.approx(-0.25, rel=1e-12)


@pytest.mark.parametrize(
    ("latest", "prior", "expected"),
    [
        (0.0, 100.0, -1.0),
        (-50.0, 100.0, -1.5),
        (300.0, 200.0, 0.5),
    ],
)
def test_yoy_formula_supports_zero_negative_and_positive_latest(
    latest: float, prior: float, expected: float
) -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", prior),
        _report("2025-09-30", "2025-10-25T20:00:00Z", latest),
    ]
    value, status = profit_yoy(reports, DECISION)
    assert status == "OK"
    assert value == pytest.approx(expected, rel=1e-12)


def test_latest_period_is_max_period_end_not_max_available_at() -> None:
    reports = [
        _report("2024-12-31", "2025-10-01T00:00:00Z", 500),
        _report("2024-09-30", "2024-10-25T20:00:00Z", 200),
        _report("2025-09-30", "2025-08-01T00:00:00Z", 250),
    ]
    value, status = profit_yoy(reports, DECISION)
    assert status == "OK"
    assert value == pytest.approx(0.25, rel=1e-12)


def test_available_at_equal_to_decision_at_is_visible() -> None:
    decision = "2025-08-10T12:00:00Z"
    reports = [
        _report("2024-06-30", "2024-08-10T12:00:00Z", 100),
        _report("2025-06-30", "2025-08-10T12:00:00Z", 150),
    ]
    value, status = profit_yoy(reports, decision)
    assert status == "OK"
    assert value == pytest.approx(0.5, rel=1e-12)


def test_future_report_and_future_revision_are_invisible() -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", 100),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 120),
        _report("2025-09-30", "2025-12-01T00:00:00Z", 999),
        _report("2025-12-31", "2026-02-01T00:00:00Z", 500),
    ]
    value, status = profit_yoy(reports, DECISION)
    assert status == "OK"
    assert value == pytest.approx(0.2, rel=1e-12)

    value, status = profit_yoy(reports, "2025-12-01T00:00:00Z")
    assert status == "OK"
    assert value == pytest.approx(8.99, rel=1e-12)

    assert profit_yoy(reports, "2026-02-01T00:00:00Z") == (
        None,
        "NO_PRIOR_YEAR_REPORT",
    )


def test_future_only_reports_return_no_visible_report() -> None:
    reports = [
        _report("2025-09-30", "2025-11-15T00:00:00.000001Z", 150),
    ]
    assert profit_yoy(reports, DECISION) == (None, "NO_VISIBLE_REPORT")


def test_empty_reports_return_no_visible_report() -> None:
    assert profit_yoy([], DECISION) == (None, "NO_VISIBLE_REPORT")


def test_revision_selection_uses_latest_visible_available_at() -> None:
    reports = [
        _report("2024-06-30", "2024-08-01T12:00:00Z", 100),
        _report("2025-06-30", "2025-09-01T12:00:00Z", 120),
        _report("2025-06-30", "2025-08-01T12:00:00Z", 100),
    ]
    for decision, expected in (
        ("2025-08-15T00:00:00Z", 0.0),
        ("2025-08-31T23:59:59Z", 0.0),
        ("2025-09-01T12:00:00Z", 0.2),
    ):
        value, status = profit_yoy(reports, decision)
        assert status == "OK", decision
        assert value == pytest.approx(expected, rel=1e-12), decision


def test_missing_prior_year_report_returns_code() -> None:
    reports = [
        _report("2025-09-30", "2025-10-25T20:00:00Z", 150),
    ]
    assert profit_yoy(reports, DECISION) == (None, "NO_PRIOR_YEAR_REPORT")


def test_prior_year_requires_exact_month_and_day() -> None:
    reports = [
        _report("2024-09-29", "2024-10-25T20:00:00Z", 100),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 150),
    ]
    assert profit_yoy(reports, DECISION) == (None, "NO_PRIOR_YEAR_REPORT")


def test_future_prior_year_report_is_not_visible() -> None:
    reports = [
        _report("2024-09-30", "2025-12-01T00:00:00Z", 100),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 150),
    ]
    assert profit_yoy(reports, DECISION) == (None, "NO_PRIOR_YEAR_REPORT")


@pytest.mark.parametrize(
    "missing",
    [None, float("nan"), float("inf"), float("-inf")],
    ids=["none", "nan", "pos_inf", "neg_inf"],
)
def test_latest_missing_or_non_finite_returns_latest_value_missing(
    missing: object,
) -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", 100),
        _report("2025-09-30", "2025-10-25T20:00:00Z", missing),
    ]
    assert profit_yoy(reports, DECISION) == (None, "LATEST_VALUE_MISSING")


@pytest.mark.parametrize(
    "missing",
    [None, float("nan"), float("inf"), float("-inf")],
    ids=["none", "nan", "pos_inf", "neg_inf"],
)
def test_prior_missing_or_non_finite_returns_prior_value_missing(
    missing: object,
) -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", missing),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 150),
    ]
    assert profit_yoy(reports, DECISION) == (None, "PRIOR_VALUE_MISSING")


@pytest.mark.parametrize(
    "prior",
    [0.0, -1.0, -100.5],
    ids=["zero", "minus_one", "minus_100_5"],
)
def test_prior_nonpositive_returns_code(prior: float) -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", prior),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 150),
    ]
    assert profit_yoy(reports, DECISION) == (None, "PRIOR_PROFIT_NONPOSITIVE")


def test_feb29_latest_period_uses_feb28_of_prior_year() -> None:
    reports = [
        _report("2023-02-28", "2023-03-20T00:00:00Z", 80),
        _report("2024-02-29", "2024-03-20T00:00:00Z", 100),
    ]
    value, status = profit_yoy(reports, "2024-05-01T00:00:00Z")
    assert status == "OK"
    assert value == pytest.approx(0.25, rel=1e-12)


def test_feb29_does_not_fall_back_to_feb27() -> None:
    reports = [
        _report("2023-02-27", "2023-03-20T00:00:00Z", 80),
        _report("2024-02-29", "2024-03-20T00:00:00Z", 100),
    ]
    assert profit_yoy(reports, "2024-05-01T00:00:00Z") == (
        None,
        "NO_PRIOR_YEAR_REPORT",
    )


def test_conflicting_revision_at_same_max_available_at_raises() -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", 100),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 150),
        _report("2025-09-30", "2025-10-26T04:00:00+08:00", 151),
    ]
    _assert_error("AMBIGUOUS_REVISION", reports, DECISION)


def test_identical_revision_at_same_max_available_at_is_accepted() -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", 100),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 150),
        _report("2025-09-30", "2025-10-26T04:00:00+08:00", 150.0),
    ]
    value, status = profit_yoy(reports, DECISION)
    assert status == "OK"
    assert value == pytest.approx(0.5, rel=1e-12)


def test_matching_missing_values_at_same_max_available_at_are_not_ambiguous() -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", 100),
        _report("2025-09-30", "2025-10-25T20:00:00Z", None),
        _report("2025-09-30", "2025-10-25T20:00:00Z", float("nan")),
    ]
    assert profit_yoy(reports, DECISION) == (None, "LATEST_VALUE_MISSING")


def test_conflict_at_superseded_timestamp_is_ignored() -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", 100),
        _report("2025-09-30", "2025-08-01T00:00:00Z", 110),
        _report("2025-09-30", "2025-08-01T00:00:00Z", 111),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 150),
    ]
    value, status = profit_yoy(reports, DECISION)
    assert status == "OK"
    assert value == pytest.approx(0.5, rel=1e-12)


def test_conflict_in_non_latest_visible_period_raises() -> None:
    reports = [
        _report("2024-09-30", "2024-10-25T20:00:00Z", 100),
        _report("2024-09-30", "2024-10-25T20:00:00Z", 101),
        _report("2025-09-30", "2025-10-25T20:00:00Z", 150),
    ]
    _assert_error("AMBIGUOUS_REVISION", reports, DECISION)


@pytest.mark.parametrize(
    "bad_period_end",
    [
        "2025-13-01",
        "2025-02-30",
        "2025-2-03",
        "2025/09/30",
        "20250930",
        "2025-09-30T00:00:00Z",
        "",
        None,
        20250930,
    ],
    ids=[
        "month_13",
        "feb_30",
        "single_digit_month",
        "slashes",
        "compact",
        "iso_datetime",
        "empty",
        "none",
        "integer",
    ],
)
def test_invalid_period_end_raises(bad_period_end: object) -> None:
    reports = [_report(bad_period_end, "2025-10-25T20:00:00Z", 150)]
    _assert_error("INVALID_PERIOD_END", reports, DECISION)


@pytest.mark.parametrize(
    "naive",
    [
        "2025-11-15T00:00:00",
        "2025-11-15 00:00:00.123456",
    ],
)
def test_naive_decision_at_raises(naive: str) -> None:
    _assert_error("NAIVE_TIMESTAMP", [], naive)


@pytest.mark.parametrize(
    "bad_decision",
    [
        "not-a-timestamp",
        "",
        "2025-13-15T00:00:00Z",
        "2025-11-15T25:00:00Z",
        "2025-11-15T00:00:00+25:00",
        None,
    ],
    ids=["garbage", "empty", "month_13", "hour_25", "offset_25", "none"],
)
def test_invalid_decision_at_raises(bad_decision: object) -> None:
    _assert_error("INVALID_TIMESTAMP", [], bad_decision)


def test_invalid_available_at_raises() -> None:
    _assert_error(
        "NAIVE_TIMESTAMP",
        [_report("2025-09-30", "2025-10-25T20:00:00", 150)],
        DECISION,
    )
    _assert_error(
        "INVALID_TIMESTAMP",
        [_report("2025-09-30", "not-a-timestamp", 150)],
        DECISION,
    )
    _assert_error(
        "INVALID_TIMESTAMP",
        [_report("2025-09-30", None, 150)],
        DECISION,
    )


def test_offset_and_utc_timestamps_compare_by_instant() -> None:
    reports = [
        _report("2024-12-31", "2025-02-20T08:00:00+08:00", 100),
        _report("2025-12-31", "2025-03-01T08:00:00+08:00", 160),
        _report("2025-12-31", "2025-03-01T00:00:00.000001Z", 200),
    ]
    value, status = profit_yoy(reports, "2025-03-01T00:00:00Z")
    assert status == "OK"
    assert value == pytest.approx(0.6, rel=1e-12)


def test_timestamp_comparison_is_not_lexicographic() -> None:
    reports = [
        _report("2024-12-31", "2025-02-20T00:00:00Z", 100),
        _report("2025-12-31", "2025-03-01T07:30:00+08:00", 140),
        _report("2025-12-31", "2025-02-28T23:59:00-05:00", 300),
    ]
    value, status = profit_yoy(reports, "2025-03-01T00:00:00Z")
    assert status == "OK"
    assert value == pytest.approx(0.4, rel=1e-12)


def test_reports_and_mappings_are_not_mutated() -> None:
    reports = [
        _report(
            "2025-09-30",
            "2025-10-25T20:00:00Z",
            150,
            sid="SYN",
            extras={"tags": ["x"]},
        ),
        _report("2024-09-30", "2024-10-25T20:00:00Z", 100, sid="SYN"),
        _report("2025-09-30", "2025-09-01T00:00:00Z", 140, sid="SYN"),
    ]
    original_objects = list(reports)
    snapshot = copy.deepcopy(reports)
    value, status = profit_yoy(reports, DECISION)
    assert status == "OK"
    assert value == pytest.approx(0.5, rel=1e-12)
    assert reports == snapshot
    assert all(
        current is original for current, original in zip(reports, original_objects)
    )


def test_accepts_general_iterable_of_read_only_mappings() -> None:
    reports = (
        MappingProxyType(_report("2024-09-30", "2024-10-25T20:00:00Z", 100)),
        MappingProxyType(_report("2025-09-30", "2025-10-25T20:00:00Z", 125)),
    )
    value, status = profit_yoy((report for report in reports), DECISION)
    assert status == "OK"
    assert value == pytest.approx(0.25, rel=1e-12)
