"""Render a controlled standalone yfinance daily-bar collector script."""
from __future__ import annotations

import re

_INVALID = "PRODUCTION_INPUT_INVALID"
_SYMBOL_PATTERN = re.compile(r"[A-Z][A-Z0-9.-]{0,14}")
_UNITS = ("calendar", "sessions")
_PLACEHOLDER = re.compile(r"@@(?:SYMBOL|DAYS|UNIT)@@")

_TEMPLATE = '''#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "exchange-calendars>=4.6",
#     "yfinance>=0.2.40",
# ]
# ///

"""Controlled FactorLab yfinance daily-bar collector (fixed template).

Without --collect this script only prints a notice: it imports no third-party
packages and makes no network requests. With --collect it fetches one symbol's
daily bars from yfinance and writes a new local raw snapshot directory in the
current working directory. It never overwrites an existing directory and never
registers or publishes data to FactorLab research or L1.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
import numbers
import shutil
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

SYMBOL = "@@SYMBOL@@"
DAYS = @@DAYS@@
UNIT = "@@UNIT@@"
TIMEZONE = "America/New_York"
EXCHANGE = "XNYS"
TIMEOUT_SECONDS = 30
SNAPSHOT_PREFIX = "yfinance"
REQUIRED_COLUMNS = (
    "Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits",
)
BARS_HEADER = (
    "date", "open", "high", "low", "close", "volume", "dividends", "stock_splits",
)
NEW_YORK = ZoneInfo(TIMEZONE)
USAGE = (
    "usage: yfinance_source.py [--help] [--collect]\\n"
    "Controlled yfinance daily-bar collector for the embedded symbol, days and unit.\\n"
    "Without --collect this script prints this notice and exits without importing\\n"
    "yfinance or exchange-calendars and without using the network.\\n"
    "With --collect it fetches one symbol's daily bars and writes a new local raw\\n"
    "snapshot directory in the current working directory.\\n"
)


class _CollectError(Exception):
    pass


def _fail(code):
    raise _CollectError(code)


def _today_new_york():
    return dt.datetime.now(NEW_YORK).date()


def _utc_stamp():
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def _utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _session_dates(calendar, start, end):
    labels = calendar.sessions_in_range(start.isoformat(), end.isoformat())
    dates = []
    for label in labels:
        if isinstance(label, dt.datetime):
            dates.append(label.date())
        elif isinstance(label, dt.date):
            dates.append(label)
        else:
            _fail("SCHEMA_INVALID")
    return dates


def _expected_sessions(calendar, today, unit):
    if unit == "calendar":
        start = today - dt.timedelta(days=DAYS)
        end = today - dt.timedelta(days=1)
        sessions = _session_dates(calendar, start, end)
        if not sessions:
            _fail("INSUFFICIENT_DATA")
        return sessions
    lookback = today - dt.timedelta(days=DAYS * 2 + 30)
    end = today - dt.timedelta(days=1)
    sessions = _session_dates(calendar, lookback, end)[-DAYS:]
    if len(sessions) < DAYS:
        _fail("INSUFFICIENT_DATA")
    return sessions


def _number(value):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        _fail("VALUE_INVALID")
    number = float(value)
    if not math.isfinite(number):
        _fail("VALUE_INVALID")
    return number


def _volume(value):
    if isinstance(value, bool):
        _fail("VALUE_INVALID")
    if isinstance(value, numbers.Integral):
        number = int(value)
    elif isinstance(value, numbers.Real):
        real = float(value)
        if not math.isfinite(real) or not real.is_integer():
            _fail("VALUE_INVALID")
        number = int(real)
    else:
        _fail("VALUE_INVALID")
    if number <= 0 or number >= 2**63:
        _fail("VALUE_INVALID")
    return number


def _normalize_date(label):
    if not isinstance(label, dt.datetime):
        _fail("SCHEMA_INVALID")
    if label.tzinfo is not None:
        label = label.astimezone(NEW_YORK)
    return label.date()


def _validate_frame(frame, expected):
    if not (
        hasattr(frame, "columns")
        and hasattr(frame, "index")
        and hasattr(frame, "iloc")
    ):
        _fail("SCHEMA_INVALID")
    column_names = list(frame.columns)
    if any(name not in column_names for name in REQUIRED_COLUMNS):
        _fail("SCHEMA_INVALID")
    size = len(frame)
    if size == 0:
        _fail("INSUFFICIENT_DATA")
    dates = [_normalize_date(label) for label in frame.index]
    if len(set(dates)) != len(dates):
        _fail("DATE_DUPLICATE")
    if dates != sorted(dates):
        _fail("DATE_UNORDERED")
    expected_set = set(expected)
    actual_set = set(dates)
    if actual_set - expected_set:
        _fail("DATE_UNEXPECTED")
    if expected_set - actual_set:
        _fail("DATE_MISSING")
    columns = {}
    for name in REQUIRED_COLUMNS:
        try:
            values = frame[name].tolist()
        except Exception:
            _fail("SCHEMA_INVALID")
        if not isinstance(values, list) or len(values) != size:
            _fail("SCHEMA_INVALID")
        columns[name] = values
    rows = []
    for position, session in enumerate(dates):
        open_price = _number(columns["Open"][position])
        high = _number(columns["High"][position])
        low = _number(columns["Low"][position])
        close = _number(columns["Close"][position])
        if open_price <= 0.0 or high <= 0.0 or low <= 0.0 or close <= 0.0:
            _fail("VALUE_INVALID")
        if (
            high < low or high < open_price or high < close
            or low > open_price or low > close
        ):
            _fail("VALUE_INVALID")
        volume = _volume(columns["Volume"][position])
        dividends = _number(columns["Dividends"][position])
        if dividends < 0.0:
            _fail("VALUE_INVALID")
        splits = _number(columns["Stock Splits"][position])
        if splits < 0.0:
            _fail("VALUE_INVALID")
        if splits not in (0.0, 1.0):
            _fail("SPLIT_UNSUPPORTED")
        rows.append({
            "date": session.isoformat(),
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "dividends": dividends,
            "stock_splits": splits,
        })
    return rows


def _fetch_frame():
    try:
        import exchange_calendars as xcals
        import yfinance as yf
    except Exception:
        _fail("PROVIDER_UNAVAILABLE")
    today = _today_new_york()
    try:
        calendar = xcals.get_calendar(EXCHANGE)
    except Exception:
        _fail("PROVIDER_ERROR")
    expected = _expected_sessions(calendar, today, UNIT)
    start_text = expected[0].isoformat()
    end_text = (expected[-1] + dt.timedelta(days=1)).isoformat()
    try:
        frame = yf.Ticker(SYMBOL).history(
            start=start_text,
            end=end_text,
            interval="1d",
            auto_adjust=False,
            actions=True,
            timeout=TIMEOUT_SECONDS,
        )
    except Exception:
        _fail("PROVIDER_ERROR")
    return today, expected, start_text, end_text, frame


def _metadata(today, expected, start_text, end_text, row_count):
    return {
        "schema_version": 1,
        "snapshot_kind": "yfinance_daily_raw",
        "provider": "yfinance",
        "symbol": SYMBOL,
        "request": {"days": DAYS, "unit": UNIT},
        "query": {
            "call": "Ticker(symbol).history",
            "start": start_text,
            "end_exclusive": end_text,
            "interval": "1d",
            "auto_adjust": False,
            "actions": True,
            "timeout_seconds": TIMEOUT_SECONDS,
            "timezone": TIMEZONE,
        },
        "window": {
            "calendar": EXCHANGE,
            "today_new_york": today.isoformat(),
            "first_session": expected[0].isoformat(),
            "last_session": expected[-1].isoformat(),
            "expected_sessions": len(expected),
            "complete_days_only": True,
            "excludes_today": True,
            "end_exclusive": True,
        },
        "row_count": row_count,
        "fields": {
            "date": "trading session date in America/New_York (YYYY-MM-DD)",
            "open": "provider raw session open, unadjusted",
            "high": "provider raw session high, unadjusted",
            "low": "provider raw session low, unadjusted",
            "close": "provider raw session close, unadjusted",
            "volume": "provider reported daily volume in shares (positive integer)",
            "dividends": "provider cash dividend per share for the session, unadjusted",
            "stock_splits": "provider split ratio; collection rejects ratios other than 0 or 1",
        },
        "semantics": {
            "price_adjustment": "none (auto_adjust=False)",
            "currency": "not supplied by provider response; use the ticker's quote currency",
            "calendar": EXCHANGE,
            "timezone": TIMEZONE,
            "split_policy": "abort if any split ratio other than 0 or 1 appears in the window",
            "suspension_policy": "abort on missing expected session or non-positive volume",
            "no_imputation": "missing dates or values are never filled or adjusted",
        },
        "publication": {
            "status": "local_raw_snapshot_only",
            "registered_in_factorlab": False,
            "l1_compatible": False,
            "note": "Written to the user's run directory only; not published to FactorLab L1, databases, or research.",
        },
        "collected_at_utc": _utc_now(),
    }


def _create_snapshot_dir(base, stamp):
    stem = f"{SNAPSHOT_PREFIX}_{SYMBOL}_{stamp}"
    for attempt in range(1, 1001):
        name = stem if attempt == 1 else f"{stem}-{attempt}"
        candidate = base / name
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        except OSError:
            _fail("OUTPUT_WRITE_FAILED")
        return candidate
    _fail("OUTPUT_EXISTS")


def _write_snapshot(directory, rows, metadata):
    with (directory / "bars.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\\n")
        writer.writerow(BARS_HEADER)
        for row in rows:
            writer.writerow((
                row["date"],
                repr(row["open"]),
                repr(row["high"]),
                repr(row["low"]),
                repr(row["close"]),
                str(row["volume"]),
                repr(row["dividends"]),
                repr(row["stock_splits"]),
            ))
    with (directory / "metadata.json").open("x", encoding="utf-8", newline="") as stream:
        stream.write(json.dumps(metadata, indent=2, ensure_ascii=False) + "\\n")


def _collect():
    today, expected, start_text, end_text, frame = _fetch_frame()
    rows = _validate_frame(frame, expected)
    metadata = _metadata(today, expected, start_text, end_text, len(rows))
    directory = _create_snapshot_dir(Path.cwd(), _utc_stamp())
    try:
        _write_snapshot(directory, rows, metadata)
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        _fail("OUTPUT_WRITE_FAILED")
    print(f"snapshot: {directory.name}")
    print(f"rows: {len(rows)}")
    print("status: local raw snapshot only; not registered or published to FactorLab research/L1")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(f"Controlled yfinance collector for {SYMBOL} (days={DAYS}, unit={UNIT}).")
        print(
            "Nothing collected: no yfinance import, no exchange-calendars import "
            "and no network without --collect."
        )
        print(
            "Run `python <file> --collect` or `uv run --script <file> --collect` "
            "in a trusted environment."
        )
        return 0
    if args in (["--help"], ["-h"]):
        print(USAGE.strip())
        return 0
    if args != ["--collect"]:
        print(USAGE.strip(), file=sys.stderr)
        return 2
    try:
        _collect()
    except _CollectError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _validate(symbol: str, days: int, unit: str) -> None:
    if not isinstance(symbol, str) or _SYMBOL_PATTERN.fullmatch(symbol) is None:
        raise ValueError(_INVALID)
    if ".." in symbol or symbol.endswith((".", "-")):
        raise ValueError(_INVALID)
    if type(days) is not int or not 1 <= days <= 365:
        raise ValueError(_INVALID)
    if not isinstance(unit, str) or unit not in _UNITS:
        raise ValueError(_INVALID)


def render_yfinance_script(symbol: str, days: int, unit: str) -> str:
    """Return a standalone, fixed-template yfinance daily-bar collector script."""
    _validate(symbol, days, unit)
    replacements = {
        "@@SYMBOL@@": symbol,
        "@@DAYS@@": str(days),
        "@@UNIT@@": unit,
    }
    return _PLACEHOLDER.sub(lambda match: replacements[match.group(0)], _TEMPLATE)
