"""Behavior tests for make_data: synthetic, example, current, CSV and delay rules."""
from __future__ import annotations

import copy
import csv
import io
import math
from dataclasses import replace
from pathlib import Path
import runpy


from factorlab.api import DailyData
from factorlab.production.authoring import make_data

_DATES = ("2025-01-06", "2025-01-07", "2025-01-08")
_START = "2025-01-06T00:00:00.000000Z"
_SESSION_FIELDS = ("open_at", "bar_end", "available_at")
_MEMBERSHIP_FIELDS = ("sid", "start", "end_excl", "available_at")
_BAR_FIELDS = (
    "sid", "bar_end", "available_at", "open_at", "open_available_at",
    "open", "close", "volume", "execution_open", "split_ratio",
)
_REPORT_FIELDS = ("sid", "period_end", "available_at", "net_profit")

_DEMO = None


def demo() -> DailyData:
    global _DEMO
    if _DEMO is None:
        path = Path(__file__).resolve().parents[2] / "demo/production/prices.py"
        _DEMO = runpy.run_path(str(path))["build"]()
    return _DEMO


def code(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc).split(":", 1)[0]
    return None


def default_rows(*, revision=True, reports=True):
    sessions = [
        {
            "open_at": f"{day}T09:00:00.000000Z",
            "bar_end": f"{day}T16:00:00.000000Z",
            "available_at": _START,
        }
        for day in _DATES
    ]
    membership = [
        {"sid": sid, "start": _START, "end_excl": None, "available_at": _START}
        for sid in ("001", "002")
    ]
    bars = []
    for index, sid in enumerate(("001", "002")):
        for offset, day in enumerate(_DATES):
            opening = 10.0 + index * 5 + offset
            bars.append({
                "sid": sid,
                "bar_end": f"{day}T16:00:00.000000Z",
                "available_at": f"{day}T16:00:00.000000Z",
                "open_at": f"{day}T09:00:00.000000Z",
                "open_available_at": f"{day}T09:00:00.000000Z",
                "open": opening,
                "close": round(opening + 1.25, 4),
                "volume": 100 + index * 10 + offset,
                "execution_open": opening,
                "split_ratio": 1.0,
            })
    if revision:
        bars.append({
            "sid": "001",
            "bar_end": "2025-01-06T16:00:00.000000Z",
            "available_at": "2025-01-06T18:00:00.000000Z",
            "open_at": "2025-01-06T09:00:00.000000Z",
            "open_available_at": "2025-01-06T09:00:00.000000Z",
            "open": 10.0,
            "close": 12.5,
            "volume": 100,
            "execution_open": 10.0,
            "split_ratio": 1.0,
        })
    report_rows = None
    if reports:
        report_rows = [
            {"sid": "001", "period_end": "2024-12-31T00:00:00.000000Z",
             "available_at": "2025-01-06T12:00:00.000000Z", "net_profit": -12.5},
            {"sid": "002", "period_end": "2024-12-31T00:00:00.000000Z",
             "available_at": "2025-01-06T13:00:00.000000Z", "net_profit": 3.0},
            {"sid": "001", "period_end": "2024-12-31T00:00:00.000000Z",
             "available_at": "2025-01-07T12:00:00.000000Z", "net_profit": -11.0},
        ]
    return sessions, membership, bars, report_rows


def table_csv(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(fields)
    for row in rows:
        writer.writerow(["" if row[field] is None else row[field] for field in fields])
    return stream.getvalue()


_UNSET = object()


def csv_files(*, sessions=_UNSET, membership=_UNSET, bars=_UNSET, reports=_UNSET,
              headers=None, bom=()):
    default_sessions, default_membership, default_bars, default_reports = default_rows()
    sessions = default_sessions if sessions is _UNSET else sessions
    membership = default_membership if membership is _UNSET else membership
    bars = default_bars if bars is _UNSET else bars
    reports = default_reports if reports is _UNSET else reports
    headers = headers or {}
    files = {}
    for name, fields, rows in (
        ("sessions", _SESSION_FIELDS, sessions),
        ("membership", _MEMBERSHIP_FIELDS, membership),
        ("bars", _BAR_FIELDS, bars),
    ):
        table_fields = headers.get(name, fields)
        text = table_csv(table_fields, rows)
        if name in bom:
            text = "\ufeff" + text
        files[f"{name}.csv"] = text
    if reports is not None:
        table_fields = headers.get("reports", _REPORT_FIELDS)
        text = table_csv(table_fields, reports)
        if "reports" in bom:
            text = "\ufeff" + text
        files["reports.csv"] = text
    return files


def test_sample_matches_demo_exactly():
    base = demo()
    data = make_data("sample", {}, base, {}, "prices", "1.0")
    assert isinstance(data, DailyData)
    assert data == base
    assert len(data.sessions) == 60 and len(data.membership) == 4 and len(data.bars) == 240
    assert data.domain == {
        "market": "SYN", "id_space": "synthetic.v1", "universe": "four",
        "calendar": "WEEKDAYS", "timezone": "UTC",
    }
    assert data.currency == "USD" and data.reports is None


def test_sample_custom_options_match_documented_shape():
    data = make_data(
        "sample", {}, demo(),
        {"days": 3, "symbols": ["002", "001"], "start": "2025-02-01", "delay_minutes": 3},
        "custom", "1.0",
    )
    assert isinstance(data, DailyData)
    assert [row["bar_end"][:10] for row in data.sessions] == [
        "2025-02-03", "2025-02-04", "2025-02-05",
    ]
    assert [row["sid"] for row in data.membership] == ["001", "002"]
    assert len(data.bars) == 6
    first = next(
        row for row in data.bars
        if row["sid"] == "001" and row["bar_end"] == "2025-02-03T16:00:00.000000Z"
    )
    assert first == {
        "sid": "001",
        "open_at": "2025-02-03T09:00:00.000000Z",
        "open_available_at": "2025-02-03T09:00:00.000000Z",
        "bar_end": "2025-02-03T16:00:00.000000Z",
        "available_at": "2025-02-03T16:03:00.000000Z",
        "open": 30.0,
        "execution_open": 30.0,
        "close": 30.0,
        "volume": 1000,
        "split_ratio": 1.0,
    }
    second = next(
        row for row in data.bars
        if row["sid"] == "001" and row["bar_end"] == "2025-02-04T16:00:00.000000Z"
    )
    assert second["open"] == round(30 + 0.09 + 2 * math.sin(1 / 4), 4)
    other = next(
        row for row in data.bars
        if row["sid"] == "002" and row["bar_end"] == "2025-02-03T16:00:00.000000Z"
    )
    assert other["open"] == round(38 + 2 * math.sin(2), 4)
    assert all(row["available_at"].endswith(":03:00.000000Z") for row in data.bars)
    assert all(row["open_at"].endswith("T09:00:00.000000Z") for row in data.bars)


def test_sample_one_day_default_symbols_has_no_delay_by_default():
    data = make_data("sample", {}, demo(), {"days": 1}, "one", "1.0")
    assert isinstance(data, DailyData)
    assert len(data.sessions) == 1 and len(data.membership) == 4 and len(data.bars) == 4
    assert all(row["available_at"] == row["bar_end"] for row in data.bars)
    assert data.membership[0]["start"] == "2025-01-06T00:00:00.000000Z"


def test_example_matches_sample_rows_and_inherits_base_metadata():
    recipe = {"days": 2, "symbols": ["002", "001"], "delay_minutes": 1}
    sample = make_data("sample", {}, demo(), recipe, "s", "1.0")
    example = make_data("example", {}, demo(), recipe, "e", "1.0")
    assert isinstance(sample, DailyData) and isinstance(example, DailyData)
    assert example.sessions == sample.sessions
    assert example.membership == sample.membership
    assert example.bars == sample.bars
    assert example.domain == demo().domain
    assert example.currency == demo().currency == "USD"
    assert example.name == "e" and example.version == "1.0"
    assert example.reports is None
    custom = replace(
        demo(),
        domain={**demo().domain, "universe": "custom", "id_space": "custom.v1"},
        currency="EUR",
    )
    inherited = make_data(
        "example", {}, custom, {"days": 1, "symbols": ["001"]}, "e2", "1.0"
    )
    assert isinstance(inherited, DailyData)
    assert inherited.domain == custom.domain and inherited.currency == "EUR"
    assert len(inherited.sessions) == 1 and len(inherited.bars) == 1
    assert inherited.bars[0]["open"] == 30.0


def test_current_without_change_and_rebuild_copy_without_losing_reports():
    base = demo()
    data = make_data("current", {}, base, {}, "copy", "2.0")
    assert isinstance(data, DailyData)
    assert data.name == "copy" and data.version == "2.0"
    assert data.sessions == base.sessions
    assert data.membership == base.membership
    assert data.bars == base.bars
    assert data.domain == base.domain and data.currency == base.currency
    assert data.reports is None
    files = csv_files()
    source = make_data("csv", files, base, {}, "src", "1.0")
    rebuilt = make_data("current", {}, source, {"rebuild": True}, "copy2", "1.0")
    assert isinstance(rebuilt, DailyData)
    assert rebuilt.sessions == source.sessions
    assert rebuilt.membership == source.membership
    assert rebuilt.bars == source.bars
    assert rebuilt.reports == source.reports and rebuilt.reports is not None


def test_append_five_days_preserves_original_rows_and_extends_demo_pattern():
    base = demo()
    original = copy.deepcopy((base.sessions, base.membership, base.bars))
    data = make_data("current", {}, base, {"append_days": 5}, "appended", "1.0")
    assert isinstance(data, DailyData)
    assert len(data.sessions) == 65
    assert len(data.membership) == 4
    assert len(data.bars) == 260
    assert data.sessions[:60] == original[0]
    assert data.membership == original[1]
    present = [tuple(sorted(row.items())) for row in data.bars]
    for row in original[2]:
        assert tuple(sorted(row.items())) in present
    assert len(set(row["bar_end"] for row in data.sessions)) == 65
    assert [row["bar_end"][:10] for row in data.sessions[60:]] == [
        "2025-03-31", "2025-04-01", "2025-04-02", "2025-04-03", "2025-04-04",
    ]
    new_bar = next(
        row for row in data.bars
        if row["sid"] == "A" and row["bar_end"].startswith("2025-03-31")
    )
    opening = round(30 + 60 * 0.09 + 2 * math.sin(60 / 4), 4)
    closing = round(opening + 0.2 * math.sin(60), 4)
    assert new_bar == {
        "sid": "A",
        "open_at": "2025-03-31T09:00:00.000000Z",
        "open_available_at": "2025-03-31T09:00:00.000000Z",
        "bar_end": "2025-03-31T16:00:00.000000Z",
        "available_at": "2025-03-31T16:00:00.000000Z",
        "open": opening,
        "execution_open": opening,
        "close": closing,
        "volume": 1060,
        "split_ratio": 1.0,
    }
    # The base input is never mutated.
    assert base.sessions == original[0] and base.bars == original[2]


def test_append_works_for_custom_synthetic_symbols_and_delayed_base():
    small = make_data(
        "sample", {}, demo(), {"days": 3, "symbols": ["001", "002"]}, "small", "1.0"
    )
    appended = make_data("current", {}, small, {"append_days": 2}, "grown", "1.0")
    assert isinstance(appended, DailyData)
    assert len(appended.sessions) == 5 and len(appended.bars) == 10
    present = {tuple(sorted(row.items())) for row in appended.bars}
    for row in small.bars:
        assert tuple(sorted(row.items())) in present
    assert {row["sid"] for row in appended.bars} == {"001", "002"}
    late = next(
        row for row in appended.bars
        if row["sid"] == "001" and row["bar_end"].startswith("2025-01-09")
    )
    assert late["open"] == round(30 + 3 * 0.09 + 2 * math.sin(3 / 4), 4)
    delayed = make_data(
        "current", {}, small, {"append_days": 1, "delay_minutes": 3}, "delayed", "1.0"
    )
    assert isinstance(delayed, DailyData)
    assert len(delayed.sessions) == 4 and len(delayed.bars) == 8
    assert all(row["available_at"][11:19] == "16:03:00" for row in delayed.bars)


def test_append_rejects_non_reproducible_synthetic_base():
    csv_base = make_data("csv", csv_files(), demo(), {}, "csv_base", "1.0")
    assert code(
        lambda: make_data("current", {}, csv_base, {"append_days": 1}, "x", "1.0")
    ) == "PRODUCTION_UNSUPPORTED"


def test_delay_shifts_close_availability_and_preserves_open_and_revisions():
    base = make_data("csv", csv_files(), demo(), {}, "src", "1.0")
    delayed = make_data("csv", csv_files(), demo(), {"delay_minutes": 3}, "late", "1.0")
    assert isinstance(base, DailyData) and isinstance(delayed, DailyData)
    assert len(base.bars) == 7 and len(delayed.bars) == 7
    by_pair = {}
    for row in delayed.bars:
        by_pair.setdefault((row["sid"], row["bar_end"]), []).append(row)
    revised = sorted(by_pair[("001", "2025-01-06T16:00:00.000000Z")],
                     key=lambda row: row["available_at"])
    assert len(revised) == 2
    assert revised[0]["available_at"] == "2025-01-06T16:03:00.000000Z"
    assert revised[1]["available_at"] == "2025-01-06T18:03:00.000000Z"
    assert revised[0]["close"] == 11.25 and revised[1]["close"] == 12.5
    for row in revised:
        assert row["open"] == 10.0 and row["execution_open"] == 10.0
        assert row["open_at"] == "2025-01-06T09:00:00.000000Z"
        assert row["open_available_at"] == "2025-01-06T09:00:00.000000Z"
        assert row["split_ratio"] == 1.0 and row["volume"] == 100
    for row in delayed.bars:
        if (row["sid"], row["bar_end"], row["available_at"]) == (
            "001", "2025-01-06T16:00:00.000000Z", "2025-01-06T16:03:00.000000Z"
        ) or row["available_at"] == "2025-01-06T18:03:00.000000Z":
            continue
        expected = row["bar_end"][:11] + "16:03:00.000000Z"
        assert row["available_at"] == expected
    assert delayed.sessions == base.sessions
    assert delayed.membership == base.membership


def test_two_close_revisions_and_delay_keep_all_rows_distinct():
    sessions, membership, bars, reports = default_rows()
    extra = dict(bars[-1], available_at="2025-01-06T17:00:00.000000Z", close=11.9)
    rows = [*bars, extra]
    files = csv_files(sessions=sessions, membership=membership, bars=rows, reports=reports)
    delayed = make_data("csv", files, demo(), {"delay_minutes": 3}, "late", "1.0")
    assert isinstance(delayed, DailyData)
    assert len(delayed.bars) == 8
    group = sorted(
        (row for row in delayed.bars
         if row["sid"] == "001" and row["bar_end"] == "2025-01-06T16:00:00.000000Z"),
        key=lambda row: row["available_at"],
    )
    assert [row["available_at"] for row in group] == [
        "2025-01-06T16:03:00.000000Z",
        "2025-01-06T17:03:00.000000Z",
        "2025-01-06T18:03:00.000000Z",
    ]
    assert [row["close"] for row in group] == [11.25, 11.9, 12.5]
    assert all(row["open"] == 10.0 and row["execution_open"] == 10.0 for row in group)


def test_delay_zero_restores_close_time_and_keeps_relative_revision_spacing():
    delayed = make_data("csv", csv_files(), demo(), {"delay_minutes": 3}, "late", "1.0")
    restored = make_data("current", {}, delayed, {"delay_minutes": 0}, "zero", "1.0")
    assert isinstance(restored, DailyData)
    assert len(restored.bars) == 7
    group = sorted(
        (row for row in restored.bars
         if row["sid"] == "001" and row["bar_end"] == "2025-01-06T16:00:00.000000Z"),
        key=lambda row: row["available_at"],
    )
    assert [row["available_at"] for row in group] == [
        "2025-01-06T16:00:00.000000Z",
        "2025-01-06T18:00:00.000000Z",
    ]
    assert [row["close"] for row in group] == [11.25, 12.5]
    assert all(row["execution_open"] == 10.0 and row["open"] == 10.0 for row in group)


def test_current_append_and_delay_combined():
    base = demo()
    data = make_data(
        "current", {}, base, {"append_days": 5, "delay_minutes": 3}, "combo", "1.0"
    )
    assert isinstance(data, DailyData)
    assert len(data.sessions) == 65 and len(data.bars) == 260
    assert all(row["available_at"][11:19] == "16:03:00" for row in data.bars)
    assert data.sessions[:60] == base.sessions
    base_by_key = {(row["sid"], row["bar_end"], row["available_at"]): row for row in base.bars}
    for row in data.bars:
        key = (row["sid"], row["bar_end"], row["bar_end"])
        if key in base_by_key:
            expected = base_by_key[key]
            assert row["open"] == expected["open"] and row["close"] == expected["close"]
            assert row["execution_open"] == expected["execution_open"]


def test_csv_rename_leading_zeros_reports_and_timezone_normalization():
    sessions, membership, bars, reports = default_rows()
    for row in sessions:
        day = row["bar_end"][:10]
        row["available_at"] = "2025-01-06T08:00:00+08:00"
        row["open_at"] = row["open_at"].replace("09:00:00.000000Z", "17:00:00+08:00")
        if day == "2025-01-06":
            row["bar_end"] = "2025-01-07T00:00:00+08:00"
        else:
            row["bar_end"] = f"{day}T16:00:00+00:00"
    for row in bars:
        row["available_at"] = row["available_at"].replace("Z", "+00:00")
    for row in membership:
        row["ticker"] = row.pop("sid")
    for row in bars:
        row["ticker"] = row.pop("sid")
        row["shares"] = row.pop("volume")
    for row in reports:
        row["ticker"] = row.pop("sid")
    files = {
        "sessions.csv": "\ufeff" + table_csv(("bar_end", "available_at", "open_at"),
                                            sessions),
        "membership.csv": table_csv(("start", "ticker", "end_excl", "available_at"),
                                    membership),
        "bars.csv": "\ufeff" + table_csv(
            ("ticker", "bar_end", "available_at", "open_at", "open_available_at",
             "open", "close", "shares", "execution_open", "split_ratio"),
            bars,
        ),
        "reports.csv": table_csv(("period_end", "net_profit", "available_at", "ticker"),
                                 reports),
    }
    data = make_data(
        "csv", files, demo(), {"rename": {"ticker": "sid", "shares": "volume"}},
        "csv_daily", "1.0",
    )
    assert isinstance(data, DailyData)
    assert data.domain == demo().domain and data.currency == demo().currency == "USD"
    assert [row["sid"] for row in data.membership] == ["001", "002"]
    assert [row["open_at"] for row in data.sessions] == [
        f"{day}T09:00:00.000000Z" for day in _DATES
    ]
    assert [row["bar_end"] for row in data.sessions] == [
        f"{day}T16:00:00.000000Z" for day in _DATES
    ]
    assert all(row["available_at"] == _START for row in data.sessions)
    assert {row["sid"] for row in data.bars} == {"001", "002"}
    assert all(isinstance(row["volume"], int) for row in data.bars)
    assert all(row["available_at"].endswith("Z") for row in data.bars)
    assert len(data.bars) == 7
    assert data.reports is not None and len(data.reports) == 3
    assert data.reports[0]["sid"] == "001" and data.reports[0]["net_profit"] == -12.5
    assert all(isinstance(row["net_profit"], float) for row in data.reports)


def test_csv_inherits_non_syn_base_domain_and_currency():
    base = replace(
        demo(),
        domain={
            "market": "US", "id_space": "fixture.v1", "universe": "fixture",
            "calendar": "XNYS", "timezone": "UTC",
        },
        currency="HKD",
    )
    files = csv_files(reports=None)
    data = make_data("csv", files, base, {}, "csv_daily", "1.0")
    assert isinstance(data, DailyData)
    assert data.domain == base.domain and data.currency == "HKD"
    assert data.reports is None
    assert len(data.bars) == 7


def test_csv_validation_rejects_semantic_errors():
    sessions, membership, bars, reports = default_rows()

    def check(**kwargs):
        files = csv_files(**kwargs)
        return code(lambda: make_data("csv", files, demo(), {}, "bad", "1.0"))

    wrong_open = copy.deepcopy(bars)
    wrong_open[0]["open_at"] = wrong_open[0]["open_available_at"] = (
        "2025-01-06T09:00:01.000000Z"
    )
    assert check(bars=wrong_open) == "PRODUCTION_INPUT_INVALID"

    unknown_session = copy.deepcopy(bars)
    unknown_session[0]["bar_end"] = "2025-01-06T16:00:01.000000Z"
    assert check(bars=unknown_session) == "PRODUCTION_INPUT_INVALID"

    early_available = copy.deepcopy(bars)
    early_available[0]["available_at"] = "2025-01-06T15:59:00.000000Z"
    assert check(bars=early_available) == "PRODUCTION_INPUT_INVALID"

    duplicated = copy.deepcopy(bars)
    duplicated.append(dict(duplicated[0]))
    assert check(bars=duplicated) == "PRODUCTION_INPUT_INVALID"

    changed_open = copy.deepcopy(bars)
    changed_open[-1]["execution_open"] = 99.0
    assert check(bars=changed_open) == "PRODUCTION_INPUT_INVALID"

    changed_split = copy.deepcopy(bars)
    changed_split[-1]["split_ratio"] = 2.0
    assert check(bars=changed_split) == "PRODUCTION_INPUT_INVALID"

    bad_close = copy.deepcopy(bars)
    bad_close[0]["close"] = -1.0
    assert check(bars=bad_close) == "PRODUCTION_INPUT_INVALID"

    bad_membership = copy.deepcopy(membership)
    bad_membership[0]["end_excl"] = bad_membership[0]["start"]
    assert check(membership=bad_membership) == "PRODUCTION_INPUT_INVALID"

    duplicated_membership = copy.deepcopy(membership)
    duplicated_membership.append(dict(duplicated_membership[0]))
    assert check(membership=duplicated_membership) == "PRODUCTION_INPUT_INVALID"

    bad_session = copy.deepcopy(sessions)
    bad_session[0]["available_at"] = "2025-01-06T09:00:01.000000Z"
    assert check(sessions=bad_session) == "PRODUCTION_INPUT_INVALID"

    duplicate_day = copy.deepcopy(sessions)
    duplicate_day.append({
        "open_at": "2025-01-06T10:00:00.000000Z",
        "bar_end": "2025-01-06T17:00:00.000000Z",
        "available_at": _START,
    })
    assert check(sessions=duplicate_day) == "PRODUCTION_INPUT_INVALID"

    bad_report = copy.deepcopy(reports)
    bad_report[0]["available_at"] = "2024-12-30T00:00:00.000000Z"
    assert check(reports=bad_report) == "PRODUCTION_INPUT_INVALID"

    duplicate_report = copy.deepcopy(reports)
    duplicate_report.append(dict(duplicate_report[0]))
    assert check(reports=duplicate_report) == "PRODUCTION_INPUT_INVALID"

    empty_report = []
    assert check(reports=empty_report) == "PRODUCTION_INPUT_INVALID"


def test_csv_validation_rejects_malformed_text_and_headers():
    sessions, membership, bars, reports = default_rows()

    def check_files(files, recipe=None):
        return code(lambda: make_data("csv", files, demo(), recipe or {}, "bad", "1.0"))

    files = csv_files()
    assert check_files({**files, "sessions.csv": "open_at,bar_end,available_at\n"}) == (
        "PRODUCTION_INPUT_INVALID"
    )
    assert check_files({**files, "bars.csv": table_csv(
        (*_BAR_FIELDS, "sid"), [bars[0]]
    )}) == "PRODUCTION_INPUT_INVALID"
    assert check_files({**files, "bars.csv": files["bars.csv"].replace(
        "split_ratio\n", "split_ratio,extra\n"
    )}) == "PRODUCTION_INPUT_INVALID"
    assert check_files({**files, "bars.csv": files["bars.csv"].replace(
        "10.0", "nan", 1
    )}) == "PRODUCTION_INPUT_INVALID"
    assert check_files({**files, "sessions.csv": files["sessions.csv"].replace(
        "2025-01-06T09:00:00.000000Z", "2025-01-06T09:00:00", 1
    )}) == "PRODUCTION_INPUT_INVALID"
    assert check_files({**files, "sessions.csv": files["sessions.csv"].replace(
        "2025-01-06T09:00:00.000000Z", "2025-01-06T09:00:00.000000Z,extra", 1
    )}) == "PRODUCTION_INPUT_INVALID"
    assert check_files({**files, "note.txt": "hello"}) == "PRODUCTION_INPUT_INVALID"
    assert check_files({**files, "bars.csv": files["bars.csv"].replace(
        "sid,bar_end", "ticker,bar_end", 1
    )}) == "PRODUCTION_INPUT_INVALID"
    assert check_files(files, {"rename": {"missing": "sid"}}) == "PRODUCTION_INPUT_INVALID"
    renamed_bar = files["bars.csv"].replace("sid,bar_end", "ticker,bar_end", 1)
    assert check_files(
        {**files, "bars.csv": renamed_bar},
        {"rename": {"ticker": "sid", "open": "close"}},
    ) == "PRODUCTION_INPUT_INVALID"
    missing = dict(files)
    missing.pop("membership.csv")
    assert check_files(missing) == "PRODUCTION_FILES_REQUIRED"
    assert check_files(None) == "PRODUCTION_INPUT_INVALID"


def test_csv_bad_cell_values_do_not_leak_in_messages():
    sessions, membership, bars, reports = default_rows()
    bad_bars = copy.deepcopy(bars)
    bad_bars[0]["volume"] = "PRIVATE_SENTINEL"
    bad_bars[1]["close"] = "PRIVATE_SENTINEL_CLOSE"
    for index, mutate in enumerate((
        {"volume": "PRIVATE_SENTINEL"},
        {"close": "inf"},
        {"split_ratio": "0"},
        {"open": ""},
        {"sid": "  "},
    )):
        candidate = copy.deepcopy(bars)
        candidate[0].update(mutate)
        files = csv_files(sessions=sessions, membership=membership, bars=candidate,
                          reports=reports)
        messages = []
        try:
            make_data("csv", files, demo(), {}, "bad", "1.0")
        except ValueError as exc:
            messages.append(str(exc))
        assert messages, f"case {index} must fail"
        assert messages[0].startswith("PRODUCTION_INPUT_INVALID")
        assert "PRIVATE_SENTINEL" not in messages[0]
        assert "PRIVATE_SENTINEL_CLOSE" not in messages[0]


def test_invalid_base_rows_raise_production_error_not_project_error():
    base = demo()
    with_duplicate = replace(base, bars=[*base.bars, dict(base.bars[0])])
    assert code(
        lambda: make_data("current", {}, with_duplicate, {}, "x", "1.0")
    ) == "PRODUCTION_INPUT_INVALID"
    empty_sessions = replace(base, sessions=[])
    assert code(
        lambda: make_data("current", {}, empty_sessions, {}, "x", "1.0")
    ) == "PRODUCTION_INPUT_INVALID"
    empty_reports = replace(base, reports=[])
    assert code(
        lambda: make_data("current", {}, empty_reports, {}, "x", "1.0")
    ) == "PRODUCTION_INPUT_INVALID"


def test_make_data_does_not_mutate_recipe_files_or_base():
    recipe = {"delay_minutes": 3, "rebuild": False}
    recipe_copy = copy.deepcopy(recipe)
    base = demo()
    base_bars_before = copy.deepcopy(base.bars)
    data = make_data("current", {}, base, recipe, "copy", "1.0")
    assert isinstance(data, DailyData)
    assert recipe == recipe_copy
    assert base.bars == base_bars_before
    data.bars[0]["close"] = 999.0
    assert base.bars[0]["close"] != 999.0
