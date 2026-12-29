"""Deterministic synthetic daily data matching the bundled demo shape."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta, timezone
from math import sin

from factorlab.api import DailyData
from factorlab.io.causal import format_instant

from .csv_input import COLUMNS

DEMO_DOMAIN = {
    "market": "SYN",
    "id_space": "synthetic.v1",
    "universe": "four",
    "calendar": "WEEKDAYS",
    "timezone": "UTC",
}
DEMO_CURRENCY = "USD"
DEFAULT_DAYS = 60
DEFAULT_SYMBOLS = ("A", "B", "C", "D")
DEFAULT_START = date(2025, 1, 6)


def _weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    day = start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        if len(days) < count:
            day += timedelta(days=1)
    return days


def build_synthetic(
    name: str,
    version: str,
    domain: dict[str, str],
    currency: str,
    days: int,
    symbols: list[str] | tuple[str, ...],
    start: date,
    delay_minutes: int,
) -> DailyData:
    """Build the deterministic demo-pattern synthetic daily snapshot."""
    weekdays = _weekdays(start, days)
    first = datetime.combine(weekdays[0], time(0, 0), tzinfo=timezone.utc)
    start_iso = format_instant(first)
    sessions = []
    for day in weekdays:
        open_at = format_instant(datetime.combine(day, time(9, 0), tzinfo=timezone.utc))
        close_dt = datetime.combine(day, time(16, 0), tzinfo=timezone.utc)
        sessions.append({
            "open_at": open_at,
            "bar_end": format_instant(close_dt),
            "available_at": start_iso,
        })
    membership = [
        {"sid": sid, "start": start_iso, "end_excl": None, "available_at": start_iso}
        for sid in symbols
    ]
    bars = []
    for index, sid in enumerate(symbols):
        for offset, session in enumerate(sessions):
            opening = round(30 + index * 8 + offset * 0.09 + 2 * sin(offset / 4 + index * 2), 4)
            close_dt = datetime.fromisoformat(session["bar_end"].replace("Z", "+00:00"))
            available_dt = close_dt + timedelta(minutes=delay_minutes)
            bars.append({
                "sid": sid,
                "open_at": session["open_at"],
                "open_available_at": session["open_at"],
                "bar_end": session["bar_end"],
                "available_at": format_instant(available_dt),
                "open": opening,
                "execution_open": opening,
                "close": round(opening + 0.2 * sin(offset + index), 4),
                "volume": 1000 + index * 100 + offset,
                "split_ratio": 1.0,
            })
    return DailyData(
        name, version, dict(domain), currency, sessions, membership, bars, None
    )


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _csv_text(fields: tuple[str, ...], rows) -> str:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(fields)
    for row in rows:
        writer.writerow([_cell(row[field]) for field in fields])
    return stream.getvalue()


def serialize_tables(data: DailyData) -> dict[str, str]:
    """Serialize normalized daily tables into deterministic canonical CSV text."""
    result = {
        f"{table}.csv": _csv_text(COLUMNS[table], getattr(data, table))
        for table in ("sessions", "membership", "bars")
    }
    if data.reports is not None:
        result["reports.csv"] = _csv_text(COLUMNS["reports"], data.reports)
    return result


_DEFAULT_DATA = build_synthetic(
    "prices", "1.0", DEMO_DOMAIN, DEMO_CURRENCY,
    DEFAULT_DAYS, DEFAULT_SYMBOLS, DEFAULT_START, 0,
)
SAMPLE_FILES: dict[str, str] = serialize_tables(_DEFAULT_DATA)
