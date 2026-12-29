"""Generate deterministic, fictional daily prices with no network or vendor."""

from __future__ import annotations

from datetime import date, timedelta
from math import sin

from factorlab.api import DailyData


def build() -> DailyData:
    days = []
    day = date(2025, 1, 6)
    while len(days) < 60:
        if day.weekday() < 5:
            days.append(day.isoformat())
        day += timedelta(days=1)
    start = days[0] + "T00:00:00.000000Z"
    sessions = [dict(open_at=d + "T09:00:00.000000Z", bar_end=d + "T16:00:00.000000Z",
                     available_at=start) for d in days]
    membership, bars = [], []
    for index, symbol in enumerate("ABCD"):
        membership.append(dict(sid=symbol, start=start, end_excl=None, available_at=start))
        for i, session in enumerate(sessions):
            price = round(30 + index * 8 + i * .09 + 2 * sin(i / 4 + index * 2), 4)
            bars.append(dict(sid=symbol, open_at=session["open_at"],
                             open_available_at=session["open_at"], bar_end=session["bar_end"],
                             available_at=session["bar_end"], open=price, execution_open=price,
                             close=round(price + .2 * sin(i + index), 4),
                             split_ratio=1.0, volume=1000 + index * 100 + i))
    domain = dict(market="SYN", id_space="synthetic.v1", universe="four",
                  calendar="WEEKDAYS", timezone="UTC")
    return DailyData("prices", "1.0", domain, "USD", sessions, membership, bars)
