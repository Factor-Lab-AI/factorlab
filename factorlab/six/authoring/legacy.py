"""Deterministic v1 collector conversion for saved legacy yfinance sources."""
from __future__ import annotations

from factorlab.production.authoring.yfinance_source import render_yfinance_script
from factorlab.production.collectors import preview_collector
from factorlab.six.authoring.inputs import INVALID_INPUT, require

_SPEC_FIELDS = ("provider", "symbol", "days", "unit", "interval")
_SCRIPT = '''"""Converted FactorLab collector for a legacy yfinance source."""

SYMBOL = "@@SYMBOL@@"
DAYS = @@DAYS@@
UNIT = "@@UNIT@@"
TIMEZONE = "America/New_York"
EXCHANGE = "XNYS"
TIMEOUT_SECONDS = 30


def _today_new_york():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo(TIMEZONE)).date()


def collect():
    import datetime as dt
    import math
    import numbers
    from zoneinfo import ZoneInfo

    def _fail(code):
        raise ValueError(code)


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
        sessions = _session_dates(calendar, lookback, end)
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
        if isinstance(label, dt.datetime):
            if label.tzinfo is not None:
                label = label.astimezone(ZoneInfo(TIMEZONE))
            return label.date()
        if isinstance(label, dt.date):
            return label
        _fail("SCHEMA_INVALID")


    def _validate_frame(frame, expected):
        if not (hasattr(frame, "columns") and hasattr(frame, "index")):
            _fail("SCHEMA_INVALID")
        column_names = list(frame.columns)
        for name in ("Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits"):
            if name not in column_names:
                _fail("SCHEMA_INVALID")
        size = len(frame)
        if size == 0:
            _fail("INSUFFICIENT_DATA")
        dates = [_normalize_date(label) for label in frame.index]
        expected_set = set(expected)
        if UNIT == "calendar":
            if len(set(dates)) != len(dates):
                _fail("DATE_DUPLICATE")
            if dates != sorted(dates):
                _fail("DATE_UNORDERED")
            actual_set = set(dates)
            if actual_set - expected_set:
                _fail("DATE_UNEXPECTED")
            if expected_set - actual_set:
                _fail("DATE_MISSING")
        columns = {}
        for name in ("Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits"):
            try:
                values = frame[name].tolist()
            except Exception:
                _fail("SCHEMA_INVALID")
            if not isinstance(values, list) or len(values) != size:
                _fail("SCHEMA_INVALID")
            columns[name] = values
        if UNIT == "calendar":
            return [_row(columns, position, session) for position, session in enumerate(dates)]
        valid = {}
        for position, session in enumerate(dates):
            if session not in expected_set or session in valid:
                continue
            try:
                valid[session] = _row(columns, position, session)
            except ValueError:
                continue
        if len(valid) < DAYS:
            _fail("INSUFFICIENT_DATA")
        return [valid[session] for session in sorted(valid)[-DAYS:]]


    def _row(columns, position, session):
        open_price = _number(columns["Open"][position])
        high = _number(columns["High"][position])
        low = _number(columns["Low"][position])
        close = _number(columns["Close"][position])
        if open_price <= 0.0 or high <= 0.0 or low <= 0.0 or close <= 0.0:
            _fail("VALUE_INVALID")
        if high < low or high < open_price or high < close or low > open_price or low > close:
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
        return {
            "date": session.isoformat(),
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "dividends": dividends,
            "stock_splits": splits,
        }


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
        return expected, frame


    expected, frame = _fetch_frame()
    return _validate_frame(frame, expected)
'''


def spec_for(legacy_spec: dict) -> dict:
    require(
        type(legacy_spec) is dict
        and set(legacy_spec) == set(_SPEC_FIELDS)
        and legacy_spec.get("provider") == "yfinance"
        and legacy_spec.get("interval") == "1d"
        and type(legacy_spec.get("symbol")) is str
        and type(legacy_spec.get("days")) is int
        and 1 <= legacy_spec["days"] <= 365
        and legacy_spec.get("unit") in ("calendar", "sessions"),
        INVALID_INPUT,
    )
    # Keep the trusted legacy template check before accepting the stored definition.
    render_yfinance_script(legacy_spec["symbol"], legacy_spec["days"], legacy_spec["unit"])
    symbol = legacy_spec["symbol"]
    title = f"yfinance {symbol} daily bars"
    description = (
        f"Legacy yfinance source for {symbol}: {legacy_spec['days']} "
        f"{legacy_spec['unit']} daily bars converted to collector protocol v1."
    )
    return {
        "version": 1,
        "provider": "yfinance",
        "title": title,
        "description": description,
        "dependencies": ["exchange-calendars==4.13.4", "yfinance==0.2.40"],
        "table": "bars",
        "columns": [
            {"name": "date", "type": "TEXT"},
            {"name": "open", "type": "REAL"},
            {"name": "high", "type": "REAL"},
            {"name": "low", "type": "REAL"},
            {"name": "close", "type": "REAL"},
            {"name": "volume", "type": "INTEGER"},
            {"name": "dividends", "type": "REAL"},
            {"name": "stock_splits", "type": "REAL"},
        ],
        "keys": ["date"],
        "time_column": "date",
        "expected_rows": None,
    }


def script_for(legacy_spec: dict) -> str:
    return (
        _SCRIPT.replace("@@SYMBOL@@", legacy_spec["symbol"])
        .replace("@@DAYS@@", str(legacy_spec["days"]))
        .replace("@@UNIT@@", legacy_spec["unit"])
    )


def preview_for(legacy_spec: dict) -> dict:
    spec = spec_for(legacy_spec)
    script = script_for(legacy_spec)
    try:
        return preview_collector(spec, script)
    except ValueError:
        raise ValueError(INVALID_INPUT) from None
