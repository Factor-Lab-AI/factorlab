"""Fictional daily bars with a separately identified raw execution open."""

from datetime import date, timedelta
from math import sin

from factorlab.api import DailyData


def build() -> DailyData:
    start = "2025-01-06T00:00:00Z"
    day = date.fromisoformat(start[:10])
    sessions = []
    while len(sessions) < 60:
        if day.weekday() < 5:
            sessions.append({
                "open_at": f"{day}T09:00:00Z",
                "bar_end": f"{day}T16:00:00Z",
                "available_at": start,
            })
        day += timedelta(days=1)

    members = []
    bars = []
    for index, sid in enumerate("ABCD"):
        members.append({"sid": sid, "start": start, "end_excl": None, "available_at": start})
        for offset, session in enumerate(sessions):
            opening = round(40 + 6 * index + offset * 0.14 + 2 * sin(offset / 4 + index), 4)
            closing = round(opening * (1 + 0.01 * sin((offset + 1) / 4 + index)), 4)
            bars.append({
                "sid": sid,
                "open_at": session["open_at"],
                "open_available_at": session["open_at"],
                "bar_end": session["bar_end"],
                "available_at": session["bar_end"],
                "open": opening,
                "execution_open": opening,
                "close": closing,
                "volume": 3000 + index * 100 + offset,
                "split_ratio": 1.0,
            })
    domain = {
        "market": "SYN", "id_space": "synthetic.v1", "universe": "skill.sample",
        "calendar": "WEEKDAYS", "timezone": "UTC",
    }
    return DailyData("sample_prices", "1.0", domain, "USD", sessions, members, bars)
