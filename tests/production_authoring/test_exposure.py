"""Expose authored DailyData through publish_daily/describe/read_rows."""
from __future__ import annotations

import csv
import io
from dataclasses import replace
from pathlib import Path
import runpy


from factorlab.api import DailyData
from factorlab.io.artifacts import describe, read_rows
from factorlab.production import publish_daily
from factorlab.production.authoring import make_data

_DEMO = None


def demo() -> DailyData:
    global _DEMO
    if _DEMO is None:
        path = Path(__file__).resolve().parents[2] / "demo/production/prices.py"
        _DEMO = runpy.run_path(str(path))["build"]()
    return _DEMO


def _to_csv(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(fields)
    for row in rows:
        writer.writerow(["" if row[field] is None else row[field] for field in fields])
    return stream.getvalue()


def hand_files(*, reports=True, revision=True):
    dates = ("2025-01-06", "2025-01-07", "2025-01-08")
    start = "2025-01-06T00:00:00.000000Z"
    sessions = [
        {"open_at": f"{day}T09:00:00.000000Z",
         "bar_end": f"{day}T16:00:00.000000Z", "available_at": start}
        for day in dates
    ]
    membership = [
        {"sid": sid, "start": start, "end_excl": None, "available_at": start}
        for sid in ("001", "002")
    ]
    bars = []
    for index, sid in enumerate(("001", "002")):
        for offset, day in enumerate(dates):
            opening = 10.0 + index * 5 + offset
            bars.append({
                "sid": sid, "bar_end": f"{day}T16:00:00.000000Z",
                "available_at": f"{day}T16:00:00.000000Z",
                "open_at": f"{day}T09:00:00.000000Z",
                "open_available_at": f"{day}T09:00:00.000000Z",
                "open": opening, "close": round(opening + 1.25, 4),
                "volume": 100 + index * 10 + offset, "execution_open": opening,
                "split_ratio": 1.0,
            })
    if revision:
        bars.append({
            "sid": "001", "bar_end": "2025-01-06T16:00:00.000000Z",
            "available_at": "2025-01-06T18:00:00.000000Z",
            "open_at": "2025-01-06T09:00:00.000000Z",
            "open_available_at": "2025-01-06T09:00:00.000000Z",
            "open": 10.0, "close": 12.5, "volume": 100, "execution_open": 10.0,
            "split_ratio": 1.0,
        })
    report_rows = None
    if reports:
        report_rows = [
            {"sid": "001", "period_end": "2024-12-31T00:00:00.000000Z",
             "available_at": "2025-01-06T12:00:00.000000Z", "net_profit": -12.5},
            {"sid": "002", "period_end": "2024-12-31T00:00:00.000000Z",
             "available_at": "2025-01-06T13:00:00.000000Z", "net_profit": 3.0},
        ]
    files = {
        "sessions.csv": _to_csv(("open_at", "bar_end", "available_at"), sessions),
        "membership.csv": _to_csv(("sid", "start", "end_excl", "available_at"), membership),
        "bars.csv": _to_csv((
            "sid", "bar_end", "available_at", "open_at", "open_available_at",
            "open", "close", "volume", "execution_open", "split_ratio",
        ), bars),
    }
    if report_rows is not None:
        files["reports.csv"] = _to_csv(
            ("sid", "period_end", "available_at", "net_profit"), report_rows
        )
    return files


def test_sample_publishes_expected_rows_through_actual_api(tmp_path):
    data = make_data("sample", {}, demo(), {}, "prices", "1.0")
    assert isinstance(data, DailyData)
    prices, reports = publish_daily(tmp_path / "root", data)
    assert reports is None
    assert prices == tmp_path / "root/dataset/prices/1.0"
    doc = describe(prices)
    assert doc["kind"] == "dataset" and doc["name"] == "prices" and doc["version"] == "1.0"
    tables = {table["name"]: table for table in doc["tables"]}
    assert {"bars", "membership", "sessions", "execution"} <= set(tables)
    sessions = read_rows(prices, "sessions")
    membership = read_rows(prices, "membership")
    bars = read_rows(prices, "bars")
    execution = read_rows(prices, "execution")
    assert len(sessions) == 60 and len(membership) == 4
    assert len(bars) == 240 and len(execution) == 240
    assert {row["sid"] for row in membership} == {"A", "B", "C", "D"}
    assert all(row["available_at"] == row["bar_end"] for row in bars)
    assert all(row["available_at"] == row["open_available_at"] for row in execution)
    assert all(row["open_at"].endswith("T09:00:00.000000Z") for row in sessions)
    assert tables["bars"]["domain"] == {
        "market": "SYN", "id_space": "synthetic.v1", "universe": "four",
        "calendar": "WEEKDAYS", "timezone": "UTC",
    }
    assert {column["name"]: column for column in tables["bars"]["columns"]}[
        "close"
    ]["unit"] == "USD/share"
    assert read_rows(prices, "quality_issue") == []
    calibration = {row["table_name"]: row for row in read_rows(prices, "calibration")}
    assert calibration["bars"]["status"] == "pass" and calibration["bars"]["actual"] == 240


def test_delay_sample_publishes_unchanged_execution_open_and_later_close(tmp_path):
    data = make_data(
        "sample", {}, demo(),
        {"days": 5, "symbols": ["001", "002"], "delay_minutes": 3},
        "delayed", "1.0",
    )
    prices, reports = publish_daily(tmp_path / "root", data)
    assert reports is None
    bars = read_rows(prices, "bars")
    execution = read_rows(prices, "execution")
    assert len(bars) == 10 and len(execution) == 10
    assert all(row["available_at"].endswith(":03:00.000000Z") for row in bars)
    assert all(row["available_at"] == row["open_available_at"] for row in execution)
    assert all(row["available_at"].endswith("T09:00:00.000000Z") for row in execution)
    assert {row["sid"] for row in execution} == {"001", "002"}
    for bar in bars:
        execution_row = next(
            row for row in execution
            if row["sid"] == bar["sid"] and row["bar_end"] == bar["bar_end"]
        )
        assert execution_row["open"] == bar["open"]
        assert execution_row["execution_open"] == bar["execution_open"]
        assert execution_row["split_ratio"] == bar["split_ratio"]


def test_hand_fixture_revision_and_execution_counts_and_reports_release(tmp_path):
    data = make_data("csv", hand_files(), demo(), {}, "hand", "1.0")
    assert isinstance(data, DailyData)
    prices, reports = publish_daily(tmp_path / "hand", data)
    assert reports == tmp_path / "hand/dataset/hand_reports/1.0"
    bars = read_rows(prices, "bars")
    execution = read_rows(prices, "execution")
    sessions = read_rows(prices, "sessions")
    membership = read_rows(prices, "membership")
    assert len(sessions) == 3 and len(membership) == 2
    assert len(bars) == 7 and len(execution) == 6
    assert {row["sid"] for row in bars} == {"001", "002"}
    revised = [
        row for row in bars
        if row["sid"] == "001" and row["bar_end"] == "2025-01-06T16:00:00.000000Z"
    ]
    assert [row["available_at"] for row in revised] == [
        "2025-01-06T16:00:00.000000Z", "2025-01-06T18:00:00.000000Z",
    ]
    assert [row["close"] for row in revised] == [11.25, 12.5]
    assert len({
        (row["sid"], row["bar_end"]) for row in execution
    }) == len(execution) == 6
    report_rows = read_rows(reports, "reports")
    assert len(report_rows) == 2
    assert report_rows[0]["sid"] == "001" and report_rows[0]["net_profit"] == -12.5
    assert describe(reports)["name"] == "hand_reports"


def test_hand_fixture_with_delay_keeps_execution_and_revision_rows(tmp_path):
    data = make_data(
        "csv", hand_files(), demo(), {"delay_minutes": 3}, "hand", "1.0"
    )
    prices, reports = publish_daily(tmp_path / "late", data)
    bars = read_rows(prices, "bars")
    execution = read_rows(prices, "execution")
    assert reports is not None and len(read_rows(reports, "reports")) == 2
    assert len(bars) == 7 and len(execution) == 6
    revised = sorted(
        (row for row in bars
         if row["sid"] == "001" and row["bar_end"] == "2025-01-06T16:00:00.000000Z"),
        key=lambda row: row["available_at"],
    )
    assert [row["available_at"] for row in revised] == [
        "2025-01-06T16:03:00.000000Z", "2025-01-06T18:03:00.000000Z",
    ]
    assert all(row["available_at"].endswith("T09:00:00.000000Z") for row in execution)
    assert all(row["open"] == bar_open for row, bar_open in zip(
        sorted(execution, key=lambda row: (row["sid"], row["bar_end"])),
        [10.0, 11.0, 12.0, 15.0, 16.0, 17.0],
    ))


def test_example_inherits_custom_domain_currency_units_in_actual_release(tmp_path):
    base = replace(
        demo(),
        domain={**demo().domain, "universe": "custom", "id_space": "custom.v1"},
        currency="EUR",
    )
    data = make_data(
        "example", {}, base, {"days": 2, "symbols": ["001", "002"]}, "example_daily", "1.0"
    )
    prices, reports = publish_daily(tmp_path / "ex", data)
    assert reports is None
    doc = describe(prices)
    tables = {table["name"]: table for table in doc["tables"]}
    assert tables["bars"]["domain"] == base.domain
    close_column = next(c for c in tables["bars"]["columns"] if c["name"] == "close")
    assert close_column["unit"] == "EUR/share"
    assert len(read_rows(prices, "sessions")) == 2
    assert len(read_rows(prices, "bars")) == 4
    assert len(read_rows(prices, "execution")) == 4
