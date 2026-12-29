"""Unit tests for the controlled yfinance daily-bar collector script renderer."""
from __future__ import annotations

import ast
import csv
import datetime as dt
import json
import os
import re
import subprocess
import sys
import types
from pathlib import Path
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import pandas as pd
import pytest

from factorlab.production.authoring.yfinance_source import render_yfinance_script

TODAY = dt.date(2026, 12, 28)
STAMP = "20261228T230000Z"
NOW = "2026-12-28T23:00:00Z"
REQUIRED_COLUMNS = (
    "Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits",
)
BARS_HEADER = (
    "date", "open", "high", "low", "close", "volume", "dividends", "stock_splits",
)
INVALID = "PRODUCTION_INPUT_INVALID"


def _xnys_sessions(start: dt.date, end: dt.date) -> list[dt.date]:
    calendar = xcals.get_calendar("XNYS")
    return [label.date() for label in calendar.sessions_in_range(start.isoformat(), end.isoformat())]


def _expected_calendar_dates(today: dt.date, days: int) -> list[dt.date]:
    return _xnys_sessions(today - dt.timedelta(days=days), today - dt.timedelta(days=1))


def _expected_session_dates(today: dt.date, days: int) -> list[dt.date]:
    start = today - dt.timedelta(days=days * 2 + 30)
    end = today - dt.timedelta(days=1)
    return _xnys_sessions(start, end)[-days:]


def _naive_index(dates: list[dt.date]) -> pd.DatetimeIndex:
    return pd.DatetimeIndex([dt.datetime(day.year, day.month, day.day) for day in dates])


def _synthetic_frame(index, *, overrides=None, drop=()) -> pd.DataFrame:
    labels = list(index)
    rows = []
    for position in range(len(labels)):
        base = 100.0 + position
        rows.append({
            "Open": base,
            "High": base + 2.0,
            "Low": base - 1.0,
            "Close": base + 0.5,
            "Volume": 1_000_000 + position,
            "Dividends": 0.0,
            "Stock Splits": 0.0,
            "Adj Close": base + 0.25,
        })
    for (position, column), value in (overrides or {}).items():
        rows[position][column] = value
    for column in drop:
        for row in rows:
            row.pop(column)
    return pd.DataFrame(rows, index=labels)


def _valid_calendar_frame(dates=None, **kwargs) -> pd.DataFrame:
    if dates is None:
        dates = _expected_calendar_dates(TODAY, 10)
    return _synthetic_frame(_naive_index(dates), **kwargs)


def _load_script(
    symbol: str = "QQQ",
    days: int = 10,
    unit: str = "calendar",
    *,
    today: dt.date = TODAY,
    stamp: str = STAMP,
    now: str = NOW,
    patch_clock: bool = True,
):
    source = render_yfinance_script(symbol, days, unit)
    assert isinstance(source, str) and source.startswith("#!/usr/bin/env python3\n")
    namespace = {"__name__": "rendered_yfinance_source"}
    exec(compile(source, "<rendered-yfinance-source>", "exec"), namespace)
    if patch_clock:
        namespace["_today_new_york"] = lambda: today
        namespace["_utc_stamp"] = lambda: stamp
        namespace["_utc_now"] = lambda: now
    return namespace, source


def _install_fake_yfinance(monkeypatch, frame=None, *, ticker_error=None, history_error=None):
    calls: list[tuple[str, object]] = []

    class Ticker:
        def __init__(self, symbol):
            calls.append(("ticker", symbol))
            if ticker_error is not None:
                raise ticker_error

        def history(self, **kwargs):
            calls.append(("history", kwargs))
            if history_error is not None:
                raise history_error
            return frame

    module = types.ModuleType("yfinance")
    module.Ticker = Ticker
    monkeypatch.setitem(sys.modules, "yfinance", module)
    return calls


def _run_collect(namespace, monkeypatch, run_dir: Path, capsys):
    monkeypatch.chdir(run_dir)
    code = namespace["main"](["--collect"])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _read_snapshot(directory: Path):
    raw = (directory / "bars.csv").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8")
    assert "\r" not in text
    lines = text.splitlines()
    header = tuple(lines[0].split(","))
    rows = list(csv.DictReader(lines))
    metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    return header, rows, metadata


def _expect_collect_error(
    monkeypatch, capsys, tmp_path, frame, code: str, *,
    symbol: str = "QQQ", days: int = 10, unit: str = "calendar", today: dt.date = TODAY,
):
    namespace, _ = _load_script(symbol=symbol, days=days, unit=unit, today=today)
    calls = _install_fake_yfinance(monkeypatch, frame)
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    result = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert calls[0] == ("ticker", symbol)
    assert result == (1, "", f"ERROR: {code}\n")
    assert list(run_dir.iterdir()) == []
    return calls


# --- renderer contract -------------------------------------------------------

def test_render_returns_deterministic_standalone_python_source():
    source = render_yfinance_script("QQQ", 10, "calendar")
    assert isinstance(source, str)
    assert source == render_yfinance_script("QQQ", 10, "calendar")
    assert source.startswith("#!/usr/bin/env python3\n# /// script\n")
    assert "# /// script" in source and "# ///" in source
    assert 'requires-python = ">=3.11"' in source
    assert '"yfinance>=0.2.40"' in source
    assert '"exchange-calendars>=4.6"' in source
    assert "uv run --script <file> --collect" in source
    assert source.endswith("\n")
    assert "@@" not in source
    assert "import factorlab" not in source and "from factorlab" not in source
    assert "__file__" not in source
    compile(source, "<standalone>", "exec")

    tree = ast.parse(source)
    top_level_modules = set()
    nested_imports = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_level_modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            top_level_modules.add(node.module.split(".")[0])
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                nested_imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            nested_imports.add(node.module.split(".")[0])
    assert "yfinance" not in top_level_modules
    assert "exchange_calendars" not in top_level_modules
    assert {"yfinance", "exchange_calendars"} <= nested_imports

    namespace, _ = _load_script()
    assert namespace["SYMBOL"] == "QQQ"
    assert namespace["DAYS"] == 10
    assert namespace["UNIT"] == "calendar"
    assert namespace["TIMEZONE"] == "America/New_York"
    assert namespace["EXCHANGE"] == "XNYS"
    assert namespace["TIMEOUT_SECONDS"] == 30


@pytest.mark.parametrize(
    ("symbol", "days", "unit"),
    [
        ("A", 1, "sessions"),
        ("ABCDEFGHIJKLMNO", 365, "sessions"),
        ("BRK.B", 5, "calendar"),
        ("BRK-B", 5, "calendar"),
        ("QQQ", 365, "calendar"),
        ("A.B-C9", 30, "sessions"),
    ],
)
def test_render_supports_valid_symbol_boundaries_and_both_units(symbol, days, unit):
    namespace, source = _load_script(symbol=symbol, days=days, unit=unit)
    assert namespace["SYMBOL"] == symbol
    assert namespace["DAYS"] == days
    assert namespace["UNIT"] == unit
    assert f'SYMBOL = "{symbol}"' in source


@pytest.mark.parametrize(
    "symbol",
    [
        "", "qqq", "Q" * 16, "1QQQ", "-QQQ", ".QQQ", "QQQ.", "QQQ-",
        "QQ..Q", "A..B", "QQ Q", "QQQ\n", "QQQ\nX", "QQQ$", "QQQ/..",
        "Q\tQ", "ÉQQ", "ＱQQ", 'Q"Q', "QQQ;", None, 123, b"QQQ", ["QQQ"], True,
    ],
)
def test_render_rejects_invalid_symbols_uniformly(symbol):
    with pytest.raises(ValueError) as info:
        render_yfinance_script(symbol, 10, "calendar")
    assert str(info.value) == INVALID


@pytest.mark.parametrize(
    "days",
    [0, -1, 366, 1000, True, False, 1.0, 10.0, "10", None, [10], (10,), 2**70],
)
def test_render_rejects_invalid_days_uniformly(days):
    with pytest.raises(ValueError) as info:
        render_yfinance_script("QQQ", days, "calendar")
    assert str(info.value) == INVALID


def test_render_rejects_int_subclass_days():
    class WeirdInt(int):
        pass

    with pytest.raises(ValueError) as info:
        render_yfinance_script("QQQ", WeirdInt(10), "calendar")
    assert str(info.value) == INVALID


@pytest.mark.parametrize(
    "unit",
    ["", "days", "Calendar", "CALENDAR", " calendar", "calendar ", "sessions\n", None, 1, ["calendar"], True],
)
def test_render_rejects_invalid_units_uniformly(unit):
    with pytest.raises(ValueError) as info:
        render_yfinance_script("QQQ", 10, unit)
    assert str(info.value) == INVALID


def test_invalid_arguments_never_echo_input_values():
    for args in (("BAD!\"\n", 10, "calendar"), ("QQQ", 999, "calendar"), ("QQQ", 10, "weeks")):
        with pytest.raises(ValueError) as info:
            render_yfinance_script(*args)
        assert str(info.value) == INVALID


# --- CLI without --collect ---------------------------------------------------

def test_script_without_collect_prints_notice_without_importing_providers(
    monkeypatch, capsys,
):
    namespace, _ = _load_script()
    monkeypatch.setitem(sys.modules, "yfinance", None)
    monkeypatch.setitem(sys.modules, "exchange_calendars", None)
    namespace["_collect"] = lambda: pytest.fail("_collect must not run without --collect")
    assert namespace["main"]([]) == 0
    out = capsys.readouterr()
    assert "QQQ" in out.out and "10" in out.out and "calendar" in out.out
    assert "--collect" in out.out
    assert "without --collect" in out.out
    assert out.err == ""
    for flag in ("--help", "-h"):
        assert namespace["main"]([flag]) == 0
        out = capsys.readouterr()
        assert out.out.startswith("usage:")
        assert "--collect" in out.out
        assert out.err == ""
    assert namespace["TIMEOUT_SECONDS"] == 30


def test_script_no_args_and_help_exit_zero_without_collecting(capsys):
    namespace, _ = _load_script()
    namespace["_collect"] = lambda: pytest.fail("_collect must not run without --collect")
    assert namespace["main"]([]) == 0
    out = capsys.readouterr()
    assert "Nothing collected" in out.out
    assert out.err == ""

    for flag in ("--help", "-h"):
        assert namespace["main"]([flag]) == 0
        out = capsys.readouterr()
        assert out.out.startswith("usage:")
        assert "--collect" in out.out
        assert out.err == ""


@pytest.mark.parametrize(
    "args",
    [["--collect", "extra"], ["--out", "x"], ["--collect", "--collect"], ["collect"], ["--"]],
)
def test_script_rejects_unknown_arguments_with_exit_two(capsys, args):
    namespace, _ = _load_script()
    namespace["_collect"] = lambda: pytest.fail("_collect must not run for invalid arguments")
    assert namespace["main"](args) == 2
    out = capsys.readouterr()
    assert out.out == ""
    assert out.err.startswith("usage:")


POISON_MODULE = (
    'import os, pathlib\n'
    'pathlib.Path(os.environ["POISON_MARKER"]).write_text("imported", encoding="utf-8")\n'
    'raise RuntimeError("must not import")\n'
)


def test_subprocess_without_collect_never_imports_providers(tmp_path):
    script = tmp_path / "collector.py"
    script.write_text(render_yfinance_script("QQQ", 10, "calendar"), encoding="utf-8")
    poison = tmp_path / "poison"
    poison.mkdir()
    for name in ("yfinance.py", "exchange_calendars.py"):
        (poison / name).write_text(POISON_MODULE, encoding="utf-8")
    marker = tmp_path / "marker.txt"
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    env = {
        **os.environ,
        "PYTHONPATH": str(poison),
        "PYTHONDONTWRITEBYTECODE": "1",
        "POISON_MARKER": str(marker),
    }
    for args, expected_code in (([], 0), (["--help"], 0), (["-h"], 0), (["--bogus"], 2)):
        result = subprocess.run(
            [sys.executable, "-B", str(script), *args],
            cwd=run_dir, env=env, capture_output=True, text=True, check=False,
        )
        assert result.returncode == expected_code
        assert not marker.exists(), args
        assert "Traceback" not in result.stderr
        assert list(run_dir.iterdir()) == []
        if expected_code == 0:
            assert "--collect" in result.stdout or "usage:" in result.stdout


# --- collection success ------------------------------------------------------

def test_calendar_collect_writes_new_raw_snapshot_with_exact_query(monkeypatch, capsys, tmp_path):
    dates = _expected_calendar_dates(TODAY, 10)
    assert dates == [
        dt.date(2026, 12, 18), dt.date(2026, 12, 21), dt.date(2026, 12, 22),
        dt.date(2026, 12, 23), dt.date(2026, 12, 24),
    ]
    frame = _valid_calendar_frame(overrides={(1, "Dividends"): 0.25, (2, "Stock Splits"): 1.0})
    namespace, _ = _load_script()
    calls = _install_fake_yfinance(monkeypatch, frame)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "keep.txt").write_text("untouched", encoding="utf-8")
    code, stdout, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code, stderr) == (0, "")
    assert calls == [
        ("ticker", "QQQ"),
        ("history", {
            "start": "2026-12-18", "end": "2026-12-25", "interval": "1d",
            "auto_adjust": False, "actions": True, "timeout": 30,
        }),
    ]
    entries = sorted(path.name for path in run_dir.iterdir())
    snapshot_name = "yfinance_QQQ_20261228T230000Z"
    assert entries == ["keep.txt", snapshot_name]
    assert (run_dir / "keep.txt").read_text(encoding="utf-8") == "untouched"
    snapshot = run_dir / snapshot_name
    assert sorted(path.name for path in snapshot.iterdir()) == ["bars.csv", "metadata.json"]

    header, rows, metadata = _read_snapshot(snapshot)
    assert header == BARS_HEADER
    assert [row["date"] for row in rows] == [day.isoformat() for day in dates]
    assert len({row["date"] for row in rows}) == len(rows)
    for position, row in enumerate(rows):
        base = 100.0 + position
        assert float(row["open"]) == base
        assert float(row["high"]) == base + 2.0
        assert float(row["low"]) == base - 1.0
        assert float(row["close"]) == base + 0.5
        assert row["volume"] == str(1_000_000 + position)
    assert rows[1]["dividends"] == "0.25"
    assert rows[2]["stock_splits"] == "1.0"
    assert rows[0]["stock_splits"] == "0.0"

    assert metadata["schema_version"] == 1
    assert metadata["snapshot_kind"] == "yfinance_daily_raw"
    assert metadata["provider"] == "yfinance"
    assert metadata["symbol"] == "QQQ"
    assert metadata["request"] == {"days": 10, "unit": "calendar"}
    assert metadata["query"] == {
        "call": "Ticker(symbol).history",
        "start": "2026-12-18",
        "end_exclusive": "2026-12-25",
        "interval": "1d",
        "auto_adjust": False,
        "actions": True,
        "timeout_seconds": 30,
        "timezone": "America/New_York",
    }
    assert metadata["window"] == {
        "calendar": "XNYS",
        "today_new_york": "2026-12-28",
        "first_session": "2026-12-18",
        "last_session": "2026-12-24",
        "expected_sessions": 5,
        "complete_days_only": True,
        "excludes_today": True,
        "end_exclusive": True,
    }
    assert metadata["row_count"] == 5
    assert tuple(metadata["fields"]) == BARS_HEADER
    assert metadata["semantics"]["price_adjustment"] == "none (auto_adjust=False)"
    assert metadata["semantics"]["timezone"] == "America/New_York"
    assert metadata["semantics"]["calendar"] == "XNYS"
    assert metadata["publication"]["status"] == "local_raw_snapshot_only"
    assert metadata["publication"]["registered_in_factorlab"] is False
    assert metadata["publication"]["l1_compatible"] is False
    assert "not published" in metadata["publication"]["note"]
    assert metadata["collected_at_utc"] == NOW
    assert stdout.splitlines() == [
        f"snapshot: {snapshot_name}",
        "rows: 5",
        "status: local raw snapshot only; not registered or published to FactorLab research/L1",
    ]


def test_sessions_collect_uses_last_completed_sessions_excluding_today(monkeypatch, capsys, tmp_path):
    today = dt.date(2026, 12, 24)
    dates = _expected_session_dates(today, 3)
    assert dates == [dt.date(2026, 12, 21), dt.date(2026, 12, 22), dt.date(2026, 12, 23)]
    frame = _synthetic_frame(_naive_index(dates))
    namespace, _ = _load_script(days=3, unit="sessions", today=today)
    calls = _install_fake_yfinance(monkeypatch, frame)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    code, stdout, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code, stderr) == (0, "")
    assert calls[1][1]["start"] == "2026-12-21"
    assert calls[1][1]["end"] == "2026-12-24"
    snapshot = run_dir / "yfinance_QQQ_20261228T230000Z"
    header, rows, metadata = _read_snapshot(snapshot)
    assert header == BARS_HEADER
    assert [row["date"] for row in rows] == ["2026-12-21", "2026-12-22", "2026-12-23"]
    assert metadata["request"] == {"days": 3, "unit": "sessions"}
    assert metadata["window"]["today_new_york"] == "2026-12-24"
    assert metadata["window"]["last_session"] == "2026-12-23"
    assert "snapshot: yfinance_QQQ_20261228T230000Z" in stdout


def test_expected_sessions_window_semantics_with_real_xnys():
    namespace, _ = _load_script()
    calendar = xcals.get_calendar("XNYS")
    assert namespace["_expected_sessions"](calendar, TODAY, "calendar") == [
        dt.date(2026, 12, 18), dt.date(2026, 12, 21), dt.date(2026, 12, 22),
        dt.date(2026, 12, 23), dt.date(2026, 12, 24),
    ]
    namespace, _ = _load_script(days=5)
    assert namespace["_expected_sessions"](calendar, TODAY, "calendar") == [
        dt.date(2026, 12, 23), dt.date(2026, 12, 24),
    ]
    namespace, _ = _load_script(days=1)
    with pytest.raises(namespace["_CollectError"]) as info:
        namespace["_expected_sessions"](calendar, TODAY, "calendar")
    assert str(info.value) == "INSUFFICIENT_DATA"

    namespace, _ = _load_script(days=3, unit="sessions")
    expected_sessions = namespace["_expected_sessions"]
    assert expected_sessions(calendar, dt.date(2026, 12, 28), "sessions") == [
        dt.date(2026, 12, 22), dt.date(2026, 12, 23), dt.date(2026, 12, 24),
    ]
    assert expected_sessions(calendar, dt.date(2026, 12, 27), "sessions") == [
        dt.date(2026, 12, 22), dt.date(2026, 12, 23), dt.date(2026, 12, 24),
    ]
    assert expected_sessions(calendar, dt.date(2026, 12, 24), "sessions") == [
        dt.date(2026, 12, 21), dt.date(2026, 12, 22), dt.date(2026, 12, 23),
    ]

    namespace, _ = _load_script(days=365, unit="sessions")
    expected_sessions = namespace["_expected_sessions"]
    year_sessions = expected_sessions(calendar, TODAY, "sessions")
    assert len(year_sessions) == 365
    assert year_sessions[-1] == dt.date(2026, 12, 24)
    assert all(day < TODAY for day in year_sessions)
    assert year_sessions == sorted(set(year_sessions))

    namespace, _ = _load_script(days=365, unit="calendar")
    expected_sessions = namespace["_expected_sessions"]
    year_calendar = expected_sessions(calendar, TODAY, "calendar")
    assert year_calendar == _xnys_sessions(dt.date(2025, 12, 28), dt.date(2026, 12, 27))
    assert len(year_calendar) > 200


def test_expected_sessions_rejects_insufficient_calendar_and_handles_date_labels():
    namespace, _ = _load_script(days=3, unit="sessions")
    expected_sessions = namespace["_expected_sessions"]

    class ShortCalendar:
        def sessions_in_range(self, start, end):
            return [dt.date(2026, 12, 23), dt.date(2026, 12, 24)]

    with pytest.raises(namespace["_CollectError"]) as info:
        expected_sessions(ShortCalendar(), TODAY, "sessions")
    assert str(info.value) == "INSUFFICIENT_DATA"

    class EmptyCalendar:
        def sessions_in_range(self, start, end):
            return []

    with pytest.raises(namespace["_CollectError"]) as info:
        expected_sessions(EmptyCalendar(), TODAY, "calendar")
    assert str(info.value) == "INSUFFICIENT_DATA"

    class DateCalendar:
        def sessions_in_range(self, start, end):
            return [dt.datetime(2026, 12, 23), dt.date(2026, 12, 24)]

    assert expected_sessions(DateCalendar(), TODAY, "calendar") == [
        dt.date(2026, 12, 23), dt.date(2026, 12, 24),
    ]

    class BadCalendar:
        def sessions_in_range(self, start, end):
            return ["2026-12-24"]

    with pytest.raises(namespace["_CollectError"]) as info:
        expected_sessions(BadCalendar(), TODAY, "sessions")
    assert str(info.value) == "SCHEMA_INVALID"


def test_calendar_collect_with_zero_expected_sessions_fails_without_provider_call(
    monkeypatch, capsys, tmp_path,
):
    namespace, _ = _load_script(days=1, unit="calendar", today=TODAY)
    calls = _install_fake_yfinance(monkeypatch, _valid_calendar_frame())
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    code, stdout, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code, stdout, stderr) == (1, "", "ERROR: INSUFFICIENT_DATA\n")
    assert calls == []
    assert list(run_dir.iterdir()) == []


def test_collect_accepts_aware_index_and_converts_dates_to_new_york(monkeypatch, capsys, tmp_path):
    dates = _expected_calendar_dates(TODAY, 10)
    utc_midnight_ny = pd.DatetimeIndex([
        dt.datetime(day.year, day.month, day.day, 5, 0, tzinfo=dt.timezone.utc) for day in dates
    ])
    ny_midnight = pd.DatetimeIndex([
        dt.datetime(day.year, day.month, day.day, tzinfo=ZoneInfo("America/New_York")) for day in dates
    ])
    for position, index in enumerate((utc_midnight_ny, ny_midnight)):
        namespace, _ = _load_script(stamp=f"20261228T23000{position}Z")
        _install_fake_yfinance(monkeypatch, _synthetic_frame(index))
        run_dir = tmp_path / f"run{position}"
        run_dir.mkdir()
        code, _, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
        assert (code, stderr) == (0, "")
        snapshot = run_dir / f"yfinance_QQQ_20261228T23000{position}Z"
        _, rows, _ = _read_snapshot(snapshot)
        assert [row["date"] for row in rows] == [day.isoformat() for day in dates]


def test_collect_rejects_aware_utc_midnight_shifted_to_previous_new_york_day(monkeypatch, capsys, tmp_path):
    dates = _expected_calendar_dates(TODAY, 10)
    utc_midnight = pd.DatetimeIndex([
        dt.datetime(day.year, day.month, day.day, 0, 0, tzinfo=dt.timezone.utc) for day in dates
    ])
    _expect_collect_error(
        monkeypatch, capsys, tmp_path, _synthetic_frame(utc_midnight), "DATE_UNEXPECTED",
    )


def test_real_time_helpers_and_snapshot_stamp_formats(monkeypatch, capsys, tmp_path):
    namespace, _ = _load_script(patch_clock=False)
    before = dt.datetime.now(ZoneInfo("America/New_York")).date()
    observed = namespace["_today_new_york"]()
    after = dt.datetime.now(ZoneInfo("America/New_York")).date()
    assert observed in {before, after}
    assert re.fullmatch(r"\d{8}T\d{6}Z", namespace["_utc_stamp"]())
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", namespace["_utc_now"]())

    namespace["_today_new_york"] = lambda: TODAY
    dates = _expected_calendar_dates(TODAY, 10)
    _install_fake_yfinance(monkeypatch, _valid_calendar_frame(dates))
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    code, stdout, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code, stderr) == (0, "")
    entries = list(run_dir.iterdir())
    assert len(entries) == 1
    assert re.fullmatch(r"yfinance_QQQ_\d{8}T\d{6}Z", entries[0].name)
    _, _, metadata = _read_snapshot(entries[0])
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", metadata["collected_at_utc"])
    assert entries[0].name in stdout


# --- frame validation --------------------------------------------------------

@pytest.mark.parametrize(
    "builder",
    [
        lambda: None,
        lambda: object(),
        lambda: _valid_calendar_frame(drop=("Open",)),
        lambda: _valid_calendar_frame(drop=("High",)),
        lambda: _valid_calendar_frame(drop=("Low",)),
        lambda: _valid_calendar_frame(drop=("Close",)),
        lambda: _valid_calendar_frame(drop=("Volume",)),
        lambda: _valid_calendar_frame(drop=("Dividends",)),
        lambda: _valid_calendar_frame(drop=("Stock Splits",)),
        lambda: pd.DataFrame(
            [[1.0, 100.0, 1.0, 100.0, 1_000_000, 0.0, 0.0]],
            columns=pd.MultiIndex.from_tuples([
                ("Open", "QQQ"), ("High", "QQQ"), ("Low", "QQQ"), ("Close", "QQQ"),
                ("Volume", "QQQ"), ("Dividends", "QQQ"), ("Stock Splits", "QQQ"),
            ]),
            index=_naive_index([dt.date(2026, 12, 24)]),
        ),
        lambda: _synthetic_frame(pd.RangeIndex(5)),
        lambda: _synthetic_frame(pd.Index(["2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"])),
        lambda: pd.DataFrame(
            {column: [] for column in REQUIRED_COLUMNS}, index=pd.DatetimeIndex([]),
        ),
    ],
    ids=[
        "none", "not-a-frame", "missing-open", "missing-high", "missing-low", "missing-close",
        "missing-volume", "missing-dividends", "missing-splits", "multiindex-columns",
        "range-index", "string-index", "empty-frame",
    ],
)
def test_collect_rejects_bad_frame_shape(monkeypatch, capsys, tmp_path, builder):
    frame = builder()
    expected_code = (
        "INSUFFICIENT_DATA"
        if isinstance(frame, pd.DataFrame) and len(frame) == 0
        else "SCHEMA_INVALID"
    )
    _expect_collect_error(monkeypatch, capsys, tmp_path, frame, expected_code)


def test_collect_rejects_missing_expected_session(monkeypatch, capsys, tmp_path):
    dates = _expected_calendar_dates(TODAY, 10)
    frame = _valid_calendar_frame(dates=dates[:2] + dates[3:])
    calls = _expect_collect_error(monkeypatch, capsys, tmp_path, frame, "DATE_MISSING")
    assert len(calls) == 2


def test_collect_rejects_unexpected_extra_date(monkeypatch, capsys, tmp_path):
    dates = _expected_calendar_dates(TODAY, 10)
    extra = sorted(dates + [dt.date(2026, 12, 19)])
    _expect_collect_error(monkeypatch, capsys, tmp_path, _valid_calendar_frame(dates=extra), "DATE_UNEXPECTED")


def test_collect_rejects_duplicate_dates(monkeypatch, capsys, tmp_path):
    dates = _expected_calendar_dates(TODAY, 10)
    duplicate = [dates[0], dates[1], dates[1], dates[2], dates[3]]
    _expect_collect_error(monkeypatch, capsys, tmp_path, _valid_calendar_frame(dates=duplicate), "DATE_DUPLICATE")


def test_collect_rejects_unordered_dates(monkeypatch, capsys, tmp_path):
    dates = _expected_calendar_dates(TODAY, 10)
    unordered = [dates[1], dates[0], dates[2], dates[3], dates[4]]
    _expect_collect_error(monkeypatch, capsys, tmp_path, _valid_calendar_frame(dates=unordered), "DATE_UNORDERED")


@pytest.mark.parametrize("column", REQUIRED_COLUMNS)
def test_collect_rejects_nan_in_required_columns(monkeypatch, capsys, tmp_path, column):
    frame = _valid_calendar_frame(overrides={(0, column): float("nan")})
    _expect_collect_error(monkeypatch, capsys, tmp_path, frame, "VALUE_INVALID")


@pytest.mark.parametrize("value", [None, "100.0", float("inf"), float("-inf"), True])
def test_collect_rejects_non_numeric_or_non_finite_close(monkeypatch, capsys, tmp_path, value):
    frame = _valid_calendar_frame(overrides={(0, "Close"): value})
    _expect_collect_error(monkeypatch, capsys, tmp_path, frame, "VALUE_INVALID")


@pytest.mark.parametrize(
    ("column", "value"),
    [("Open", 0.0), ("High", 0.0), ("Low", -1.0), ("Close", 0.0)],
)
def test_collect_rejects_non_positive_prices(monkeypatch, capsys, tmp_path, column, value):
    frame = _valid_calendar_frame(overrides={(0, column): value})
    _expect_collect_error(monkeypatch, capsys, tmp_path, frame, "VALUE_INVALID")


@pytest.mark.parametrize(
    "overrides",
    [
        {(0, "High"): 100.4},
        {(0, "High"): 99.9, (0, "Close"): 99.5, (0, "Low"): 99.0},
        {(0, "Low"): 100.2},
        {(0, "Low"): 100.6},
        {(0, "High"): 98.0, (0, "Low"): 99.0, (0, "Open"): 98.5, (0, "Close"): 98.8},
    ],
    ids=["high-below-close", "high-below-open", "low-above-open", "low-above-close", "high-below-low"],
)
def test_collect_rejects_inconsistent_ohlc(monkeypatch, capsys, tmp_path, overrides):
    frame = _valid_calendar_frame(overrides=overrides)
    _expect_collect_error(monkeypatch, capsys, tmp_path, frame, "VALUE_INVALID")


@pytest.mark.parametrize(
    "value", [0, -5, 10.5, 2**63, "100", True, float("inf"), float("nan")],
)
def test_collect_rejects_invalid_volume(monkeypatch, capsys, tmp_path, value):
    frame = _valid_calendar_frame(overrides={(0, "Volume"): value})
    _expect_collect_error(monkeypatch, capsys, tmp_path, frame, "VALUE_INVALID")


def test_volume_helper_accepts_integral_numbers_and_rejects_bools():
    namespace, _ = _load_script()
    volume = namespace["_volume"]
    assert volume(1_000_000) == 1_000_000
    assert volume(1_000_000.0) == 1_000_000
    assert volume(2**53) == 2**53
    for bad in (True, False, 0, -1, 1.5, 2.0**63, float("inf"), float("nan"), "5", None):
        with pytest.raises(namespace["_CollectError"]) as info:
            volume(bad)
        assert str(info.value) == "VALUE_INVALID"


def test_collect_accepts_integral_float_volume_and_high_volume(monkeypatch, capsys, tmp_path):
    dates = _expected_calendar_dates(TODAY, 10)
    frame = _valid_calendar_frame(dates)
    frame["Volume"] = [1_000_000.0, 1000001.0, 1000002.0, 1000003.0, 1000004.0]
    namespace, _ = _load_script()
    _install_fake_yfinance(monkeypatch, frame)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    code, _, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code, stderr) == (0, "")
    _, rows, _ = _read_snapshot(run_dir / "yfinance_QQQ_20261228T230000Z")
    assert [row["volume"] for row in rows] == ["1000000", "1000001", "1000002", "1000003", "1000004"]


@pytest.mark.parametrize("value", [-0.01, "bad", float("inf"), None])
def test_collect_rejects_invalid_dividends(monkeypatch, capsys, tmp_path, value):
    frame = _valid_calendar_frame(overrides={(0, "Dividends"): value})
    _expect_collect_error(monkeypatch, capsys, tmp_path, frame, "VALUE_INVALID")


@pytest.mark.parametrize("value", [-1.0, "bad", float("inf"), None])
def test_collect_rejects_invalid_stock_split_values(monkeypatch, capsys, tmp_path, value):
    frame = _valid_calendar_frame(overrides={(0, "Stock Splits"): value})
    _expect_collect_error(monkeypatch, capsys, tmp_path, frame, "VALUE_INVALID")


@pytest.mark.parametrize("ratio", [2.0, 0.5, 10.0, 0.1])
def test_collect_rejects_split_events_conservatively(monkeypatch, capsys, tmp_path, ratio):
    frame = _valid_calendar_frame(overrides={(0, "Stock Splits"): ratio})
    _expect_collect_error(monkeypatch, capsys, tmp_path, frame, "SPLIT_UNSUPPORTED")


# --- provider errors ---------------------------------------------------------

def test_collect_reports_provider_unavailable_when_yfinance_missing(monkeypatch, capsys, tmp_path):
    namespace, _ = _load_script()
    monkeypatch.setitem(sys.modules, "yfinance", None)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    code, stdout, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code, stdout, stderr) == (1, "", "ERROR: PROVIDER_UNAVAILABLE\n")
    assert list(run_dir.iterdir()) == []


def test_collect_reports_provider_unavailable_when_calendar_library_missing(monkeypatch, capsys, tmp_path):
    namespace, _ = _load_script()
    monkeypatch.setitem(sys.modules, "exchange_calendars", None)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    code, stdout, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code, stdout, stderr) == (1, "", "ERROR: PROVIDER_UNAVAILABLE\n")
    assert list(run_dir.iterdir()) == []


@pytest.mark.parametrize("failure", ["ticker", "history", "calendar"])
def test_collect_reports_provider_errors_without_creating_output(monkeypatch, capsys, tmp_path, failure):
    namespace, _ = _load_script()
    if failure == "calendar":
        fake_calendars = types.ModuleType("exchange_calendars")

        def get_calendar(name):
            raise RuntimeError("calendar unavailable")

        fake_calendars.get_calendar = get_calendar
        monkeypatch.setitem(sys.modules, "exchange_calendars", fake_calendars)
        _install_fake_yfinance(monkeypatch, _valid_calendar_frame())
    elif failure == "ticker":
        _install_fake_yfinance(monkeypatch, ticker_error=RuntimeError("boom"))
    else:
        _install_fake_yfinance(monkeypatch, history_error=RuntimeError("boom"))
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    code, stdout, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code, stdout, stderr) == (1, "", "ERROR: PROVIDER_ERROR\n")
    assert list(run_dir.iterdir()) == []


# --- snapshot directory and write safety ------------------------------------

def test_existing_snapshot_directories_are_never_overwritten(monkeypatch, capsys, tmp_path):
    frame = _valid_calendar_frame()
    namespace, _ = _load_script()
    _install_fake_yfinance(monkeypatch, frame)
    run_dir = tmp_path / "run"
    original = run_dir / "yfinance_QQQ_20261228T230000Z"
    original.mkdir(parents=True)
    (original / "old.txt").write_text("keep", encoding="utf-8")
    code1, _, stderr1 = _run_collect(namespace, monkeypatch, run_dir, capsys)
    code2, _, stderr2 = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code1, stderr1) == (0, "")
    assert (code2, stderr2) == (0, "")
    assert sorted(path.name for path in original.iterdir()) == ["old.txt"]
    assert (original / "old.txt").read_text(encoding="utf-8") == "keep"
    assert sorted(path.name for path in run_dir.iterdir()) == [
        "yfinance_QQQ_20261228T230000Z",
        "yfinance_QQQ_20261228T230000Z-2",
        "yfinance_QQQ_20261228T230000Z-3",
    ]
    for name in ("yfinance_QQQ_20261228T230000Z-2", "yfinance_QQQ_20261228T230000Z-3"):
        assert sorted(path.name for path in (run_dir / name).iterdir()) == ["bars.csv", "metadata.json"]


def test_create_snapshot_dir_handles_collisions_exhaustion_and_io_errors(tmp_path, monkeypatch):
    namespace, _ = _load_script()
    create = namespace["_create_snapshot_dir"]
    base = tmp_path / "base"
    base.mkdir()
    (base / "yfinance_QQQ_FIXED").mkdir()
    (base / "yfinance_QQQ_FIXED-2").mkdir()
    assert create(base, "FIXED").name == "yfinance_QQQ_FIXED-3"

    with monkeypatch.context() as patch:
        def always_exists(self, *args, **kwargs):
            raise FileExistsError(self)

        patch.setattr(Path, "mkdir", always_exists)
        with pytest.raises(namespace["_CollectError"]) as info:
            create(base, "FIXED")
        assert str(info.value) == "OUTPUT_EXISTS"

    with monkeypatch.context() as patch:
        def permission_denied(self, *args, **kwargs):
            raise PermissionError(self)

        patch.setattr(Path, "mkdir", permission_denied)
        with pytest.raises(namespace["_CollectError"]) as info:
            create(base, "FIXED")
        assert str(info.value) == "OUTPUT_WRITE_FAILED"


def test_write_failure_removes_created_snapshot_directory(monkeypatch, capsys, tmp_path):
    namespace, _ = _load_script()
    _install_fake_yfinance(monkeypatch, _valid_calendar_frame())
    def broken_write(directory, rows, metadata):
        (directory / "bars.csv").write_text("partial", encoding="utf-8")
        raise OSError("disk full")

    namespace["_write_snapshot"] = broken_write
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    code, stdout, stderr = _run_collect(namespace, monkeypatch, run_dir, capsys)
    assert (code, stdout, stderr) == (1, "", "ERROR: OUTPUT_WRITE_FAILED\n")
    assert list(run_dir.iterdir()) == []


# --- subprocess collect with synthetic fake yfinance ------------------------

FAKE_YFINANCE = '''
import json
import os

import pandas as pd


class Ticker:
    def __init__(self, symbol):
        self.symbol = symbol

    def history(self, **kwargs):
        with open(os.environ["FAKE_YF_LOG"], "w", encoding="utf-8") as handle:
            json.dump({"symbol": self.symbol, "kwargs": kwargs}, handle, sort_keys=True)
        frame = pd.read_csv(os.environ["FAKE_YF_CSV"])
        frame["Date"] = pd.to_datetime(frame["Date"])
        return frame.set_index("Date")
'''


def test_subprocess_collect_with_synthetic_fake_yfinance(tmp_path):
    today = dt.datetime.now(ZoneInfo("America/New_York")).date()
    dates = _expected_session_dates(today, 3)
    assert len(dates) == 3
    fixture = tmp_path / "synthetic.csv"
    lines = ["Date,Open,High,Low,Close,Volume,Dividends,Stock Splits,Adj Close"]
    for position, day in enumerate(dates):
        base = 200.0 + position
        lines.append(
            f"{day.isoformat()},{base},{base + 2.0},{base - 1.0},{base + 0.5},"
            f"{5_000_000 + position},0.0,0.0,{base + 0.5}"
        )
    fixture.write_text("\n".join(lines) + "\n", encoding="utf-8")
    fake_dir = tmp_path / "fake"
    fake_dir.mkdir()
    (fake_dir / "yfinance.py").write_text(FAKE_YFINANCE, encoding="utf-8")
    script = tmp_path / "collector.py"
    script.write_text(render_yfinance_script("QQQ", 3, "sessions"), encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    log = tmp_path / "call.json"
    env = {
        **os.environ,
        "PYTHONPATH": str(fake_dir),
        "PYTHONDONTWRITEBYTECODE": "1",
        "FAKE_YF_CSV": str(fixture),
        "FAKE_YF_LOG": str(log),
    }
    result = subprocess.run(
        [sys.executable, "-B", str(script), "--collect"],
        cwd=run_dir, env=env, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    entries = list(run_dir.iterdir())
    assert len(entries) == 1
    assert re.fullmatch(r"yfinance_QQQ_\d{8}T\d{6}Z", entries[0].name)
    assert entries[0].name in result.stdout
    assert "not registered or published" in result.stdout
    header, rows, metadata = _read_snapshot(entries[0])
    assert header == BARS_HEADER
    assert [row["date"] for row in rows] == [day.isoformat() for day in dates]
    assert [row["volume"] for row in rows] == ["5000000", "5000001", "5000002"]
    assert float(rows[0]["open"]) == 200.0
    assert metadata["request"] == {"days": 3, "unit": "sessions"}
    assert metadata["window"]["today_new_york"] == today.isoformat()
    recorded = json.loads(log.read_text(encoding="utf-8"))
    assert recorded == {
        "symbol": "QQQ",
        "kwargs": {
            "start": dates[0].isoformat(),
            "end": (dates[-1] + dt.timedelta(days=1)).isoformat(),
            "interval": "1d",
            "auto_adjust": False,
            "actions": True,
            "timeout": 30,
        },
    }


def test_subprocess_collect_failure_exits_nonzero_without_output(tmp_path):
    fake_dir = tmp_path / "fake"
    fake_dir.mkdir()
    (fake_dir / "exchange_calendars.py").write_text(POISON_MODULE, encoding="utf-8")
    script = tmp_path / "collector.py"
    script.write_text(render_yfinance_script("QQQ", 10, "calendar"), encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    marker = tmp_path / "marker.txt"
    env = {
        **os.environ,
        "PYTHONPATH": str(fake_dir),
        "PYTHONDONTWRITEBYTECODE": "1",
        "POISON_MARKER": str(marker),
    }
    result = subprocess.run(
        [sys.executable, "-B", str(script), "--collect"],
        cwd=run_dir, env=env, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "ERROR: PROVIDER_UNAVAILABLE\n"
    assert list(run_dir.iterdir()) == []
