"""Unit tests for L1 calibration, isolation, timeout/clock and grid checks."""
from __future__ import annotations

import json

import pytest

from factorlab.production.calibrate import calibrate_table, check_calibration
from factorlab.production.errors import ProductionError
from factorlab.production.recipe import load_recipe
from factorlab.production.sources import read_source


def _daily_recipe(*, calibration=None, expected_symbols=None, close_nullable=True,
                  timezone="UTC", extra_table=None,
                  expected_sessions=("2026-01-05", "2026-01-06"), warmup_days=None):
    raw = {
        "product": {
            "name": "demo",
            "version": "v1",
            "start": "2026-01-05",
            "end_excl": "2026-01-07",
            "timezone": timezone,
            "calendar": "XNYS",
        },
        "tables": [
            {
                "name": "bars",
                "source": "prices",
                "frequency": "1d",
                "key": ["sid", "bar_end", "available_at"],
                "columns": {
                    "sid": "text",
                    "bar_end": "instant",
                    "available_at": "instant",
                    "close": {"type": "float64", "nullable": close_nullable, "min": 0},
                },
                "mapping": {"close": "px"},
                "clock": {"event": "bar_end", "known": "available_at"},
            }
        ],
    }
    if calibration is not None:
        raw["product"]["calibration"] = calibration
    if expected_symbols is not None:
        raw["tables"][0]["expected_symbols"] = expected_symbols
    if expected_sessions is not None:
        raw["tables"][0]["expected_sessions"] = list(expected_sessions)
    if warmup_days is not None:
        raw["tables"][0]["warmup_days"] = warmup_days
    if extra_table is not None:
        raw["tables"].append(extra_table)
    return load_recipe(raw)


def _bar(sid, day, close="10", hour=21, *, available="21:30"):
    return {
        "sid": sid,
        "bar_end": f"{day}T{hour:02d}:00:00Z",
        "available_at": f"{day}T{available}:00Z",
        "px": close,
    }


def _calibrate(recipe, rows):
    table = recipe.tables[0]
    snapshot = read_source(table.source, rows)
    return calibrate_table(table, snapshot, recipe.product)


def _minute_recipe(*, bar_semantics="end", expected_symbols=None,
                   expected_sessions=("2026-01-05",)):
    raw = {
        "product": {
            "name": "cn_minute",
            "version": "v1",
            "start": "2026-01-05",
            "end_excl": "2026-01-06",
            "timezone": "Asia/Shanghai",
            "calendar": "XSHG",
        },
        "tables": [
            {
                "name": "bars",
                "source": "minutes",
                "frequency": "1m",
                "bar_semantics": bar_semantics,
                "sessions": [["09:30", "11:30"], ["13:00", "15:00"]],
                "key": ["sid", "bar_end", "available_at"],
                "columns": {
                    "sid": "text",
                    "bar_end": {"type": "instant", "semantic": "bar_end"},
                    "available_at": {"type": "instant", "semantic": "first_usable"},
                    "close": {"type": "float64", "unit": "CNY/share", "min": 0},
                },
            }
        ],
    }
    if expected_symbols is not None:
        raw["tables"][0]["expected_symbols"] = expected_symbols
    if expected_sessions is not None:
        raw["tables"][0]["expected_sessions"] = list(expected_sessions)
    return load_recipe(raw)


def _minute_row(sid, local_hhmm, day="2026-01-05", close="1", *, seconds=0):
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    hour, minute = map(int, local_hhmm.split(":"))
    dt = datetime(2026, 1, 5, hour, minute, seconds, tzinfo=ZoneInfo("Asia/Shanghai"))
    end = dt.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    return {"sid": sid, "bar_end": end, "available_at": end, "close": close}


def test_daily_calibration_maps_filters_window_and_counts_coverage():
    recipe = _daily_recipe()
    rows = [
        _bar("A", "2026-01-05", "10.5"),
        _bar("B", "2026-01-05", "20"),
        _bar("A", "2026-01-06", "11"),
        _bar("B", "2026-01-06", ""),
        _bar("A", "2026-01-07", "99"),
        _bar("B", "2026-01-04", "99"),
    ]
    result = _calibrate(recipe, rows)
    assert result.issues == ()
    assert len(result.rows) == 4
    assert [(r["sid"], r["bar_end"], r["close"]) for r in result.rows] == [
        ("A", "2026-01-05T21:00:00.000000Z", 10.5),
        ("A", "2026-01-06T21:00:00.000000Z", 11.0),
        ("B", "2026-01-05T21:00:00.000000Z", 20.0),
        ("B", "2026-01-06T21:00:00.000000Z", None),
    ]
    assert result.summary == {
        "table": "bars",
        "source": "prices",
        "frequency": "1d",
        "source_rows": 6,
        "out_of_window": 2,
        "in_window": 4,
        "expected": 4,
        "actual": 4,
        "missing": 0,
        "quarantined": 0,
        "status": "pass",
        "scope": "expected_sessions",
    }
    assert result.coverage == {
        "expected": 4,
        "valid": 4,
        "missing": 0,
        "quarantined": 0,
        "scope": "expected_sessions",
        "detail": "calibration",
    }


def test_daily_expected_uses_declared_symbols_and_reports_missing():
    recipe = _daily_recipe(expected_symbols=["A", "B", "C"])
    rows = [_bar("A", "2026-01-05"), _bar("A", "2026-01-06")]
    result = _calibrate(recipe, rows)
    assert result.summary["expected"] == 3 * 2
    assert result.summary["actual"] == 2
    assert result.summary["missing"] == 4
    assert result.summary["scope"] == "expected_sessions"


def test_row_anomalies_are_quarantined_with_field_key_value_and_for_table():
    recipe = _daily_recipe(close_nullable=False, expected_sessions=["2026-01-05"])
    rows = [
        _bar("A", "2026-01-05", "10"),
        _bar("B", "2026-01-05", "bad"),
        _bar("C", "2026-01-05", "-1"),
        _bar("D", "2026-01-05", ""),
        _bar("E", "2026-01-05", "nan"),
        {"sid": None, "bar_end": "2026-01-05T21:00:00Z",
         "available_at": "2026-01-05T21:30:00Z", "px": "10"},
    ]
    result = _calibrate(recipe, rows)
    assert len(result.rows) == 1 and result.rows[0]["sid"] == "A"
    assert result.summary["actual"] == 1
    assert result.summary["quarantined"] == 5
    assert result.summary["in_window"] == 6
    assert result.summary["expected"] == 5
    assert result.summary["missing"] == 4

    by_row = {issue["row_index"]: issue for issue in result.issues}
    assert set(by_row) == {1, 2, 3, 4, 5}
    assert len(result.issues) == 5

    issue = by_row[1]
    assert issue["table_name"] == "bars"
    assert issue["row_index"] == 1
    assert issue["reason"] == "TYPE_ERROR"
    assert issue["field"] == "close"
    assert issue["value"] == "bad"
    assert json.loads(issue["key"]) == {
        "sid": "B",
        "bar_end": "2026-01-05T21:00:00Z",
        "available_at": "2026-01-05T21:30:00Z",
    }

    issue = by_row[2]
    assert issue["reason"] == "RANGE_ERROR"
    assert issue["field"] == "close"
    assert "min=0" in issue["detail"]
    assert json.loads(issue["key"])["sid"] == "C"

    issue = by_row[3]
    assert issue["reason"] == "NULL_VALUE"
    assert issue["field"] == "close"
    assert issue["detail"]

    issue = by_row[4]
    assert issue["reason"] == "NON_FINITE"
    assert issue["field"] == "close"

    issue = by_row[5]
    assert issue["reason"] == "NULL_VALUE"
    assert issue["field"] == "sid"
    assert json.loads(issue["key"]) == {
        "sid": None,
        "bar_end": "2026-01-05T21:00:00Z",
        "available_at": "2026-01-05T21:30:00Z",
    }


def test_missing_event_time_row_is_quarantined_and_not_in_window():
    recipe = _daily_recipe()
    rows = [
        _bar("A", "2026-01-05"),
        {"sid": "B", "bar_end": "", "available_at": "2026-01-05T21:30:00Z", "px": "10"},
        {"sid": "C", "bar_end": "2026-01-05T21:00:00", "available_at": "2026-01-05T21:30:00Z",
         "px": "10"},
    ]
    result = _calibrate(recipe, rows)
    assert result.summary["actual"] == 1
    assert result.summary["in_window"] == 1
    assert result.summary["quarantined"] == 2
    assert result.summary["out_of_window"] == 0
    assert {i["reason"] for i in result.issues} == {"NULL_VALUE", "TYPE_ERROR"}
    assert all(i["field"] == "bar_end" for i in result.issues)


def test_instant_offsets_are_normalized_in_output_and_anomaly_keys():
    recipe = _daily_recipe()
    rows = [
        {"sid": "A", "bar_end": "2026-01-05T09:00:00+08:00",
         "available_at": "2026-01-05T09:30:00+08:00", "px": "10"},
        {"sid": "B", "bar_end": "2026-01-05T09:00:00+08:00",
         "available_at": "2026-01-05T09:30:00+08:00", "px": "bad"},
    ]
    result = _calibrate(recipe, rows)
    assert result.rows[0]["bar_end"] == "2026-01-05T01:00:00.000000Z"
    assert result.rows[0]["available_at"] == "2026-01-05T01:30:00.000000Z"
    assert json.loads(result.issues[0]["key"])["bar_end"] == "2026-01-05T09:00:00+08:00"


def test_missing_source_column_is_reported_with_source_table_field():
    recipe = _daily_recipe()
    rows = [{
        "sid": "A",
        "bar_end": "2026-01-05T21:00:00Z",
        "available_at": "2026-01-05T21:30:00Z",
    }]
    with pytest.raises(ProductionError) as info:
        _calibrate(recipe, rows)
    assert info.value.code == "COLUMN_MISSING"
    assert info.value.context == {
        "source": "prices", "table": "bars", "column": "close", "field": "px"}


def test_duplicate_primary_key_is_fatal_with_fields_and_key():
    recipe = _daily_recipe()
    rows = [_bar("A", "2026-01-05"), _bar("A", "2026-01-05", "11")]
    with pytest.raises(ProductionError) as info:
        _calibrate(recipe, rows)
    err = info.value
    assert err.code == "DUPLICATE_KEY"
    assert err.context["table"] == "bars"
    assert err.context["fields"] == ["sid", "bar_end", "available_at"]
    assert err.context["key"] == {
        "sid": "A",
        "bar_end": "2026-01-05T21:00:00.000000Z",
        "available_at": "2026-01-05T21:30:00.000000Z",
    }
    assert err.context["rows"] == [0, 1]


def test_revisions_with_distinct_available_at_are_both_retained():
    recipe = _daily_recipe(expected_sessions=["2026-01-05"])
    rows = [
        _bar("A", "2026-01-05", "10", available="21:30"),
        _bar("A", "2026-01-05", "10.5", available="22:00"),
    ]
    result = _calibrate(recipe, rows)
    assert [(r["close"], r["available_at"]) for r in result.rows] == [
        (10.0, "2026-01-05T21:30:00.000000Z"),
        (10.5, "2026-01-05T22:00:00.000000Z"),
    ]
    assert result.summary["actual"] == 2
    assert result.summary["expected"] == 1
    assert result.summary["missing"] == 0


def test_event_table_expected_counts_and_expected_rows_override():
    raw = {
        "product": {
            "name": "demo",
            "version": "v1",
            "start": "2026-01-01",
            "end_excl": "2026-02-01",
            "timezone": "UTC",
            "calendar": "XNYS",
        },
        "tables": [
            {
                "name": "reports",
                "source": "filings",
                "frequency": "event",
                "key": ["issuer_id", "period_end", "available_at"],
                "columns": ["issuer_id", "period_end", "available_at", "net_profit"],
            }
        ],
    }
    recipe = load_recipe(raw)
    snapshot = read_source("filings", [
        {"issuer_id": "I1", "period_end": "2026-01-15T00:00:00Z",
         "available_at": "2026-01-20T21:00:00Z", "net_profit": "5"},
        {"issuer_id": "I1", "period_end": "2026-01-15T00:00:00Z",
         "available_at": "2026-01-20T21:00:00Z", "net_profit": "5"},
    ])
    # Duplicate keys are fatal even on event tables.
    with pytest.raises(ProductionError) as info:
        calibrate_table(recipe.tables[0], snapshot, recipe.product)
    assert info.value.code == "DUPLICATE_KEY"

    rows = [
        {"issuer_id": "I1", "period_end": "2026-01-15T00:00:00Z",
         "available_at": "2026-01-20T21:00:00Z", "net_profit": "5"},
        {"issuer_id": "I2", "period_end": "2026-01-15T00:00:00Z",
         "available_at": "2026-01-20T21:00:00Z", "net_profit": "6"},
        {"issuer_id": "I3", "period_end": "2026-01-15T00:00:00Z",
         "available_at": "2026-01-20T21:00:00Z", "net_profit": "bad"},
        {"issuer_id": "I4", "period_end": "2026-01-15T00:00:00Z",
         "available_at": "2026-01-20T21:00:00Z", "net_profit": "7"},
    ]
    result = calibrate_table(recipe.tables[0], read_source("filings", rows), recipe.product)
    assert result.summary["expected"] == 4
    assert result.summary["actual"] == 3
    assert result.summary["quarantined"] == 1
    assert result.summary["missing"] == 1
    assert result.summary["scope"] == "event_window"

    raw["tables"][0]["expected_rows"] = 6
    recipe2 = load_recipe(raw)
    result2 = calibrate_table(recipe2.tables[0], read_source("filings", rows), recipe2.product)
    assert result2.summary["expected"] == 6
    assert result2.summary["missing"] == 3
    assert result2.summary["scope"] == "declared_rows"


def test_minute_grid_accepts_valid_bars_and_counts_full_grid_missing():
    recipe = _minute_recipe()
    rows = [
        _minute_row("600000", "09:31", close="1"),
        _minute_row("600000", "11:30", close="2"),
        _minute_row("600000", "13:01", close="3"),
        _minute_row("600000", "15:00", close="4"),
        _minute_row("000001", "09:31", close="5"),
    ]
    result = _calibrate(recipe, rows)
    assert len(result.rows) == 5
    assert result.rows[0]["bar_end"] == "2026-01-05T01:31:00.000000Z"
    assert result.rows[-1]["bar_end"] == "2026-01-05T07:00:00.000000Z"
    assert result.summary["in_window"] == 5
    assert result.summary["expected"] == 2 * 240
    assert result.summary["actual"] == 5
    assert result.summary["missing"] == 480 - 5
    assert result.summary["quarantined"] == 0
    assert result.coverage["scope"] == "expected_sessions"


def test_minute_grid_declared_symbols_expand_expected():
    recipe = _minute_recipe(expected_symbols=["600000", "000001", "000002"])
    rows = [_minute_row("600000", "09:31")]
    result = _calibrate(recipe, rows)
    assert result.summary["expected"] == 3 * 240
    assert result.summary["actual"] == 1
    assert result.summary["missing"] == 719
    assert result.summary["scope"] == "expected_sessions"


@pytest.mark.parametrize(
    ("local_hhmm", "seconds", "reason"),
    [
        ("09:30", 0, "OFF_GRID"),
        ("11:31", 0, "OFF_GRID"),
        ("12:00", 0, "OFF_GRID"),
        ("13:00", 0, "OFF_GRID"),
        ("15:01", 0, "OFF_GRID"),
        ("09:31", 30, "SUBSECOND"),
        ("09:31", 1, "SUBSECOND"),
    ],
)
def test_minute_grid_rejects_off_grid_lunch_and_subsecond(local_hhmm, seconds, reason):
    recipe = _minute_recipe()
    rows = [_minute_row("600000", local_hhmm, seconds=seconds)]
    with pytest.raises(ProductionError) as info:
        _calibrate(recipe, rows)
    err = info.value
    assert err.code == "MINUTE_GRID"
    assert err.context["table"] == "bars"
    assert err.context["field"] == "bar_end"
    assert err.context["reason"] == reason
    assert set(err.context["key"]) == {"sid", "bar_end", "available_at"}
    assert err.context["key"]["sid"] == "600000"
    assert err.context["value"].endswith("Z")


def test_minute_start_semantics_grid_differs_from_end_semantics():
    recipe = _minute_recipe(bar_semantics="start")
    rows = [_minute_row("600000", "09:30"), _minute_row("600000", "14:59")]
    result = _calibrate(recipe, rows)
    assert result.summary["actual"] == 2
    with pytest.raises(ProductionError) as info:
        _calibrate(recipe, [_minute_row("600000", "15:00")])
    assert info.value.code == "MINUTE_GRID"


def test_minute_off_grid_out_of_window_row_is_filtered_not_an_error():
    recipe = _minute_recipe()
    late = _minute_row("600000", "09:31")
    late["bar_end"] = "2026-01-06T01:31:00.000000Z"
    late["available_at"] = late["bar_end"]
    result = _calibrate(recipe, [late])
    assert result.rows == ()
    assert result.summary["out_of_window"] == 1


def test_check_calibration_pass_and_failure_reports_checks_and_issue_samples():
    recipe = _daily_recipe(close_nullable=False, expected_sessions=["2026-01-05"])
    result = _calibrate(recipe, [
        _bar("A", "2026-01-05", "10"),
        _bar("A", "2026-01-06", "bad"),
    ])
    check_calibration([result], recipe.product.calibration)

    with pytest.raises(ProductionError) as info:
        check_calibration([result], {
            "min_valid_rows": 2, "max_quarantine_ratio": 0.0, "max_missing_ratio": 0.0})
    err = info.value
    assert err.code == "CALIBRATION_FAILED"
    assert err.context["table"] == "bars"
    assert set(err.context["failed"]) == {"min_valid_rows", "max_quarantine_ratio"}
    sample = err.context["issues"][0]
    assert sample["field"] == "close"
    assert sample["reason"] == "TYPE_ERROR"
    assert json.loads(sample["key"])["sid"] == "A"


def test_check_calibration_missing_ratio_failure():
    recipe = _daily_recipe(expected_symbols=["A", "B"], expected_sessions=["2026-01-05"])
    result = _calibrate(recipe, [_bar("A", "2026-01-05")])
    assert result.summary["missing"] == 1
    with pytest.raises(ProductionError) as info:
        check_calibration([result], {
            "min_valid_rows": 1, "max_quarantine_ratio": 1.0, "max_missing_ratio": 0.0})
    assert info.value.code == "CALIBRATION_FAILED"
    assert info.value.context["failed"] == ["max_missing_ratio"]
    assert info.value.context["table"] == "bars"

def test_cross_window_membership_intervals_are_retained_by_intersection():
    raw = {
        "product": {
            "name": "demo", "version": "v1",
            "start": "2026-01-05", "end_excl": "2026-02-01",
            "timezone": "UTC", "calendar": "XNYS",
        },
        "tables": [{
            "name": "membership", "source": "members", "frequency": "event",
            "key": ["sid", "start", "available_at"],
            "columns": ["sid", "start", "end_excl", "available_at"],
        }],
    }
    recipe = load_recipe(raw)
    table = recipe.tables[0]
    rows = [
        {"sid": "A", "start": "2025-01-01T00:00:00Z", "end_excl": None,
         "available_at": "2025-01-01T00:00:00Z"},
        {"sid": "B", "start": "2025-06-01T00:00:00Z",
         "end_excl": "2026-01-10T00:00:00Z", "available_at": "2025-06-01T00:00:00Z"},
        {"sid": "C", "start": "2025-09-01T00:00:00Z",
         "end_excl": "2026-01-05T00:00:00Z", "available_at": "2025-09-01T00:00:00Z"},
        {"sid": "D", "start": "2026-02-01T00:00:00Z", "end_excl": None,
         "available_at": "2026-02-01T00:00:00Z"},
        {"sid": "E", "start": "2026-01-10T00:00:00Z",
         "end_excl": "2026-01-15T00:00:00Z", "available_at": "2026-01-10T00:00:00Z"},
        {"sid": "F", "start": "2025-01-01T00:00:00Z",
         "end_excl": "2025-12-31T00:00:00Z", "available_at": "2025-01-01T00:00:00Z"},
    ]
    result = calibrate_table(table, read_source("members", rows), recipe.product)
    assert [row["sid"] for row in result.rows] == ["A", "B", "E"]
    assert result.summary["out_of_window"] == 3
    assert result.summary["in_window"] == 3
    assert result.summary["actual"] == 3
    assert result.summary["expected"] == 3
    assert result.summary["missing"] == 0
    assert result.issues == ()


def test_report_warmup_days_retains_pre_window_events_only_within_declared_days():
    raw = {
        "product": {
            "name": "demo", "version": "v1",
            "start": "2026-01-05", "end_excl": "2026-02-01",
            "timezone": "UTC", "calendar": "XNYS",
        },
        "tables": [{
            "name": "reports", "source": "filings", "frequency": "event",
            "key": ["issuer_id", "period_end", "available_at"],
            "columns": ["issuer_id", "period_end", "available_at", "net_profit"],
            "warmup_days": 30,
        }],
    }
    recipe = load_recipe(raw)
    rows = [
        {"issuer_id": "I1", "period_end": "2025-12-15T00:00:00Z",
         "available_at": "2026-01-10T21:00:00Z", "net_profit": "5"},
        {"issuer_id": "I2", "period_end": "2025-11-01T00:00:00Z",
         "available_at": "2026-01-10T21:00:00Z", "net_profit": "6"},
        {"issuer_id": "I3", "period_end": "2026-01-15T00:00:00Z",
         "available_at": "2026-01-20T21:00:00Z", "net_profit": "7"},
    ]
    result = calibrate_table(recipe.tables[0], read_source("filings", rows), recipe.product)
    assert [row["issuer_id"] for row in result.rows] == ["I1", "I3"]
    assert result.summary["out_of_window"] == 1
    assert result.summary["in_window"] == 2
    assert result.summary["missing"] == 0

    raw["tables"][0]["warmup_days"] = 0
    recipe_no_warmup = load_recipe(raw)
    result2 = calibrate_table(
        recipe_no_warmup.tables[0], read_source("filings", rows), recipe_no_warmup.product)
    assert [row["issuer_id"] for row in result2.rows] == ["I3"]


def test_calendar_expected_sessions_include_entire_missing_session():
    raw = {
        "product": {
            "name": "qa", "version": "r1",
            "start": "2026-01-05", "end_excl": "2026-01-08",
            "timezone": "America/New_York", "calendar": "XNYS",
        },
        "tables": [{
            "name": "bars", "source": "prices", "frequency": "1d",
            "key": ["sid", "bar_end", "available_at"],
            "expected_symbols": ["A"],
            "columns": ["sid", "bar_end", "available_at", "close"],
            "mapping": {"close": "raw_close"},
        }],
    }
    recipe = load_recipe(raw)
    table = recipe.tables[0]
    present = [
        {"sid": "A", "bar_end": "2026-01-05T21:00:00Z",
         "available_at": "2026-01-05T21:05:00Z", "raw_close": "10"},
        {"sid": "A", "bar_end": "2026-01-07T21:00:00Z",
         "available_at": "2026-01-07T21:05:00Z", "raw_close": "12"},
    ]
    result = calibrate_table(table, read_source("prices", present), recipe.product)
    assert result.summary["expected"] == 3
    assert result.summary["actual"] == 2
    assert result.summary["missing"] == 1
    assert result.summary["scope"] == "calendar"

    # Removing the only row on the last session still leaves the denominator at 3.
    missing_last = calibrate_table(
        table, read_source("prices", present[:1]), recipe.product)
    assert missing_last.summary["expected"] == 3
    assert missing_last.summary["actual"] == 1
    assert missing_last.summary["missing"] == 2


def test_revisions_and_quarantine_do_not_fill_missing_grid_points():
    recipe = _daily_recipe(expected_symbols=["A"], expected_sessions=["2026-01-05", "2026-01-06"])
    rows = [
        _bar("A", "2026-01-05", "10", available="21:30"),
        _bar("A", "2026-01-05", "10.5", available="22:00"),
    ]
    result = _calibrate(recipe, rows)
    assert result.summary["expected"] == 2
    assert result.summary["actual"] == 2
    assert result.summary["missing"] == 1

    recipe2 = _daily_recipe(
        close_nullable=False, expected_symbols=["A", "B"],
        expected_sessions=["2026-01-05"])
    result2 = _calibrate(recipe2, [_bar("A", "2026-01-05", "10"),
                                   _bar("B", "2026-01-05", "bad")])
    assert result2.summary["expected"] == 2
    assert result2.summary["actual"] == 1
    assert result2.summary["quarantined"] == 1
    assert result2.summary["missing"] == 1


def test_missing_expected_sessions_or_unknown_calendar_is_reported():
    raw = {
        "product": {
            "name": "demo", "version": "v1",
            "start": "2026-01-05", "end_excl": "2026-01-06",
            "timezone": "UTC", "calendar": "NOT_A_CALENDAR",
        },
        "tables": [{
            "name": "bars", "source": "prices", "frequency": "1d",
            "key": ["sid", "bar_end", "available_at"],
            "columns": ["sid", "bar_end", "available_at", "close"],
            "mapping": {"close": "px"},
        }],
    }
    recipe = load_recipe(raw)
    with pytest.raises(ProductionError) as info:
        calibrate_table(recipe.tables[0], read_source("prices", [
            _bar("A", "2026-01-05")]), recipe.product)
    err = info.value
    assert err.code == "EXPECTED_SESSIONS_MISSING"
    assert err.context["table"] == "bars"
    assert err.context["calendar"] == "NOT_A_CALENDAR"
    assert err.context["field"] == "expected_sessions"


def test_expected_sessions_explicit_avoids_calendar_lookup():
    raw = {
        "product": {
            "name": "demo", "version": "v1",
            "start": "2026-01-05", "end_excl": "2026-01-08",
            "timezone": "UTC", "calendar": "NOT_A_CALENDAR",
        },
        "tables": [{
            "name": "bars", "source": "prices", "frequency": "1d",
            "key": ["sid", "bar_end", "available_at"],
            "columns": ["sid", "bar_end", "available_at", "close"],
            "mapping": {"close": "px"},
            "expected_symbols": ["A"],
            "expected_sessions": ["2026-01-05", "2026-01-06", "2026-01-07"],
        }],
    }
    recipe = load_recipe(raw)
    result = calibrate_table(recipe.tables[0], read_source("prices", [
        _bar("A", "2026-01-05"), _bar("A", "2026-01-07")]), recipe.product)
    assert result.summary["expected"] == 3
    assert result.summary["actual"] == 2
    assert result.summary["missing"] == 1
    assert result.summary["scope"] == "expected_sessions"


def test_identity_free_table_skips_non_session_dates_and_midday_end_window():
    raw = {
        "product": {
            "name": "demo", "version": "v1",
            "start": "2026-01-17T00:00:00Z", "end_excl": "2026-01-21T12:00:00Z",
            "timezone": "UTC", "calendar": "XNYS",
        },
        "tables": [{
            "name": "series", "source": "values", "frequency": "1d",
            "key": ["bar_end", "available_at"],
            "columns": {
                "bar_end": "instant", "available_at": "instant", "close": "float64"},
        }],
    }
    recipe = load_recipe(raw)
    rows = [
        {"bar_end": "2026-01-19T21:00:00Z", "available_at": "2026-01-19T21:05:00Z",
         "close": "1"},  # MLK holiday, not a session
        {"bar_end": "2026-01-20T21:00:00Z", "available_at": "2026-01-20T21:05:00Z",
         "close": "2"},
    ]
    result = calibrate_table(recipe.tables[0], read_source("values", rows), recipe.product)
    assert result.summary["expected"] == 2
    assert result.summary["actual"] == 2
    assert result.summary["missing"] == 1
    assert result.summary["scope"] == "calendar"


def test_unexpected_symbol_and_bytes_value_and_int64_overflow_anomalies():
    recipe = _daily_recipe(expected_symbols=["A"], expected_sessions=["2026-01-05"])
    result = _calibrate(recipe, [_bar("A", "2026-01-05"), _bar("B", "2026-01-05")])
    assert result.summary["expected"] == 1
    assert result.summary["actual"] == 2
    assert result.summary["missing"] == 0

    raw = {
        "product": {
            "name": "demo", "version": "v1",
            "start": "2026-01-05", "end_excl": "2026-01-06",
            "timezone": "UTC", "calendar": "XNYS",
        },
        "tables": [{
            "name": "bars", "source": "prices", "frequency": "1d",
            "key": ["sid", "bar_end", "available_at"],
            "expected_sessions": ["2026-01-05"],
            "columns": {
                "sid": "text", "bar_end": "instant", "available_at": "instant",
                "close": "float64", "seq": "int64"},
            "mapping": {"close": "px"},
        }],
    }
    recipe2 = load_recipe(raw)
    rows = [
        {"sid": "A", "bar_end": "2026-01-05T21:00:00Z",
         "available_at": "2026-01-05T21:30:00Z", "px": "10", "seq": "1"},
        {"sid": "B", "bar_end": "2026-01-05T21:00:00Z",
         "available_at": "2026-01-05T21:30:00Z", "px": b"\x01", "seq": "2"},
        {"sid": "C", "bar_end": "2026-01-05T21:00:00Z",
         "available_at": "2026-01-05T21:30:00Z", "px": "10", "seq": "99999999999999999999999999"},
    ]
    result2 = calibrate_table(recipe2.tables[0], read_source("prices", rows), recipe2.product)
    assert result2.summary["quarantined"] == 2
    assert result2.summary["actual"] == 1
    issues = {i["row_index"]: i for i in result2.issues}
    assert issues[1]["field"] == "close" and issues[1]["value"] == "01"
    assert issues[2]["field"] == "seq"
    assert issues[2]["detail"] == "outside int64 range"


def test_interval_with_invalid_end_is_quarantined_not_windowed():
    raw = {
        "product": {
            "name": "demo", "version": "v1",
            "start": "2026-01-05", "end_excl": "2026-02-01",
            "timezone": "UTC", "calendar": "XNYS",
        },
        "tables": [{
            "name": "membership", "source": "members", "frequency": "event",
            "key": ["sid", "start", "available_at"],
            "columns": ["sid", "start", "end_excl", "available_at"],
        }],
    }
    recipe = load_recipe(raw)
    rows = [
        {"sid": "A", "start": "2026-01-10T00:00:00Z",
         "end_excl": "not-a-time", "available_at": "2026-01-10T00:00:00Z"},
    ]
    result = calibrate_table(recipe.tables[0], read_source("members", rows), recipe.product)
    assert result.rows == ()
    assert result.summary["in_window"] == 0
    assert result.summary["quarantined"] == 1
    assert result.issues[0]["field"] == "end_excl"
    assert result.issues[0]["reason"] == "TYPE_ERROR"


def test_production_error_as_dict():
    err = ProductionError("CODE", "message", table="bars")
    assert err.as_dict() == {"code": "CODE", "message": "message", "table": "bars"}


def test_early_exit_revision_known_in_window_keeps_open_and_revision_by_sid_start():
    raw = {
        "product": {
            "name": "demo", "version": "v1",
            "start": "2026-01-05", "end_excl": "2026-02-01",
            "timezone": "UTC", "calendar": "XNYS",
        },
        "tables": [{
            "name": "membership", "source": "members", "frequency": "event",
            "key": ["sid", "start", "available_at"],
            "columns": ["sid", "start", "end_excl", "available_at"],
        }],
    }
    recipe = load_recipe(raw)
    rows = [
        {"sid": "A", "start": "2025-12-01T00:00:00Z", "end_excl": None,
         "available_at": "2025-12-01T00:00:00Z"},
        {"sid": "A", "start": "2025-12-01T00:00:00Z",
         "end_excl": "2026-01-04T00:00:00Z", "available_at": "2026-01-07T00:00:00Z"},
        {"sid": "B", "start": "2025-01-01T00:00:00Z",
         "end_excl": "2025-12-31T00:00:00Z", "available_at": "2025-01-01T00:00:00Z"},
        {"sid": "C", "start": "2025-12-01T00:00:00Z",
         "end_excl": "2026-01-04T00:00:00Z", "available_at": "2025-12-01T00:00:00Z"},
    ]
    result = calibrate_table(recipe.tables[0], read_source("members", rows), recipe.product)
    assert [
        (r["sid"], r["start"], r["end_excl"], r["available_at"]) for r in result.rows
    ] == [
        ("A", "2025-12-01T00:00:00.000000Z", None,
         "2025-12-01T00:00:00.000000Z"),
        ("A", "2025-12-01T00:00:00.000000Z", "2026-01-04T00:00:00.000000Z",
         "2026-01-07T00:00:00.000000Z"),
    ]
    assert result.summary["out_of_window"] == 2
    assert result.summary["in_window"] == 2
    assert result.summary["actual"] == 2
    assert result.summary["expected"] == 2
    assert result.summary["missing"] == 0
