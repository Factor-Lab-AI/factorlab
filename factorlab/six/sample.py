"""Deterministic, fictional prices and filings for the six-layer smoke run."""

from __future__ import annotations

from dataclasses import dataclass
from math import sin

DOMAIN = dict(
    market="US",
    id_space="demo.sid.v1",
    universe="DEMO",
    calendar="XNYS",
    timezone="America/New_York",
)


@dataclass(frozen=True, slots=True)
class Sample:
    days: list[str]
    bars: list[dict]
    members: list[dict]
    reports: list[dict]
    splits: dict
    sessions: list[dict]


def scenario() -> Sample:
    import exchange_calendars as xc

    schedule = xc.get_calendar("XNYS").schedule.loc["2025-01-02":].iloc[:100]
    fmt = "%Y-%m-%dT%H:%M:%S.%fZ"
    days = schedule["close"].dt.strftime(fmt).tolist()
    opens = schedule["open"].dt.strftime(fmt).tolist()
    bars, members, reports = [], [], []
    splits = {opens[93]: {"C": 2.0}}
    for index, sid in enumerate("ABCD"):
        start = days[38] if sid == "D" else days[0]
        members.append(
            dict(
                sid=sid, start=start, available_at=start, end_excl=days[38] if sid == "A" else None
            )
        )
        for year in (2023, 2024):
            reports.append(
                dict(
                    sid=sid,
                    period_end=f"{year}-12-31T00:00:00.000000Z",
                    available_at=f"{year + 1}-01-02T12:00:00.000000Z",
                    net_profit=100.0 + index**2 * (year - 2023) + index,
                )
            )
        for i, at in enumerate(days):
            if sid == "A" and i == 27:
                continue
            ratio = 2 if sid == "C" and i >= 93 else 1
            price = (40 + index * 10 + i * 0.08 + 3 * sin(i / 7 + index * 2)) / ratio
            bars.append(
                dict(
                    sid=sid,
                    bar_end=at,
                    open_at=opens[i],
                    open_available_at=opens[i],
                    available_at=at,
                    execution_open=round(price, 4),
                    split_ratio=splits.get(opens[i], {}).get(sid, 1.0),
                    open=round(price, 4) * ratio,
                    close=round(price * (1 + 0.008 * sin(i + index)), 4) * ratio,
                    volume=100000 + i * 13 + index * 100,
                )
            )
    reports.append(dict(reports[1], available_at=days[32], net_profit=105.0))
    calendar = [
        dict(open_at=start, bar_end=end, available_at="2024-12-01T00:00:00.000000Z")
        for start, end in zip(opens, days, strict=True)
    ]
    return Sample(days, bars, members, reports, splits, calendar)
