"""Synthetic 4-security / 100-session D1+D2 demo builder for L2/L3 tests."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from factorlab.io import artifacts

DOMAIN = {
    "market": "US",
    "id_space": "demo.sid.v1",
    "universe": "DEMO",
    "calendar": "XNYS",
    "timezone": "America/New_York",
}
SIDS = ("S1", "S2", "S3", "S4")


@dataclass(frozen=True, slots=True)
class DemoData:
    root: Path
    d1: Path
    d2: Path
    days: tuple[date, ...]
    domain: dict[str, str]
    d1_sha256: str
    d2_sha256: str

    def ts(self, day_index: int) -> str:
        return _bar_ts(self.days[day_index])


def _bar_ts(day: date) -> str:
    return f"{day.isoformat()}T21:00:00.000000Z"


def _midnight_ts(day: date) -> str:
    return f"{day.isoformat()}T00:00:00.000000Z"


def _trading_days(count: int = 100, start: date = date(2025, 1, 2)) -> tuple[date, ...]:
    days: list[date] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return tuple(days)


def _price_rows(days: tuple[date, ...], *, late_revision_multiplier: float) -> list[dict]:
    drifts = (0.0018, 0.0009, -0.0007, 0.0004)
    rows: list[dict] = []
    for day_index, day in enumerate(days):
        for sid_index, sid in enumerate(SIDS):
            if sid == "S2" and day_index == 50:
                continue  # missing bar for one session
            drift = drifts[sid_index]
            wave = 0.008 * math.sin((day_index + sid_index * 3) / 5.0)
            close = 100.0 * math.exp(drift * day_index) * (1.0 + wave)
            open_ = close * (1.0 + 0.002 * math.cos((day_index + sid_index) / 4.0))
            if sid == "S2" and day_index == 30:
                open_ = None
            volume = 1000.0 + 10.0 * day_index + 100.0 * sid_index
            row = {
                "sid": sid,
                "bar_end": _bar_ts(day),
                "available_at": _bar_ts(day),
                "close": round(close, 6),
                "open": None if open_ is None else round(open_, 6),
                "volume": volume,
            }
            rows.append(row)
            if sid == "S1" and day_index == 40:
                revision_at = f"{days[day_index + 1].isoformat()}T01:00:00.000000Z"
                rows.append({
                    "sid": sid,
                    "bar_end": _bar_ts(day),
                    "available_at": revision_at,
                    "close": round(close * late_revision_multiplier, 6),
                    "open": row["open"],
                    "volume": volume,
                })
    return rows


def _membership_rows(days: tuple[date, ...]) -> list[dict]:
    start = "2024-06-01T00:00:00.000000Z"
    switch = _midnight_ts(days[45])
    return [
        {"sid": "S1", "start": start, "end_excl": None, "available_at": start},
        {"sid": "S2", "start": start, "end_excl": None, "available_at": start},
        {"sid": "S3", "start": start, "end_excl": switch, "available_at": start},
        {"sid": "S4", "start": switch, "end_excl": None, "available_at": switch},
    ]


def _report_rows(revision_profit: float = 150.0) -> list[dict]:
    periods = [
        "2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31",
        "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31",
    ]
    growth = {"S1": 1.04, "S2": 1.02, "S3": 0.985, "S4": 1.06}
    rows: list[dict] = []
    for sid in SIDS:
        for index, period in enumerate(periods):
            profit = round(100.0 * (growth[sid] ** index), 6)
            period_date = date.fromisoformat(period)
            available_day = period_date + timedelta(days=25)
            available_at = datetime.combine(available_day, time(20, 0), tzinfo=timezone.utc)
            available = available_at.strftime("%Y-%m-%dT%H:%M:%S.000000Z")
            if sid == "S1" and period == "2024-12-31":
                profit = 118.0
            rows.append({
                "sid": sid,
                "period_end": f"{period}T00:00:00.000000Z",
                "available_at": available,
                "net_profit": profit,
            })
            if sid == "S1" and period == "2024-12-31":
                rows.append({
                    "sid": sid,
                    "period_end": f"{period}T00:00:00.000000Z",
                    "available_at": "2025-03-10T20:00:00.000000Z",
                    "net_profit": revision_profit,
                })
    return rows


def publish_demo(
    root: str | Path,
    *,
    version: str = "2025.1",
    late_revision_multiplier: float = 1.03,
    revision_profit: float = 150.0,
) -> DemoData:
    """Publish synthetic D1 and D2 releases under ``root`` and return their paths."""
    root = Path(root)
    days = _trading_days()
    domain = dict(DOMAIN)
    d1 = artifacts.publish(
        root,
        kind="dataset",
        name="demo_d1",
        version=version,
        tables={
            "bars": artifacts.Table(
                columns={
                    "sid": "text",
                    "bar_end": "instant",
                    "available_at": "instant",
                    "close": "float64",
                    "open": {"type": "float64", "nullable": True},
                    "volume": "float64",
                },
                key=("sid", "bar_end", "available_at"),
                rows=_price_rows(days, late_revision_multiplier=late_revision_multiplier),
                role="market_bar",
                grain="security_time",
                domain=domain,
                frequency="1d",
                clock={"event": "bar_end", "known": "available_at", "rule": "source_timestamp"},
            ),
            "membership": artifacts.Table(
                columns={
                    "sid": "text",
                    "start": "instant",
                    "end_excl": {"type": "instant", "nullable": True},
                    "available_at": "instant",
                },
                key=("sid", "start", "available_at"),
                rows=_membership_rows(days),
                role="universe_membership",
                grain="security_interval",
                domain=domain,
                frequency="event",
                clock={"event": "start", "known": "available_at"},
            ),
        },
        producer={"id": "test.synthetic_d1", "version": "1.0"},
        quality={"status": "pass", "policy": "synthetic_test"},
        capabilities=["daily_open_close", "pit_membership"],
    )
    d2 = artifacts.publish(
        root,
        kind="dataset",
        name="demo_d2",
        version=version,
        tables={
            "reports": artifacts.Table(
                columns={
                    "sid": "text",
                    "period_end": "instant",
                    "available_at": "instant",
                    "net_profit": "float64",
                },
                key=("sid", "period_end", "available_at"),
                rows=_report_rows(revision_profit=revision_profit),
                role="financial_report",
                grain="security_period",
                domain=domain,
                frequency="event",
                clock={"event": "period_end", "known": "available_at"},
            ),
        },
        producer={"id": "test.synthetic_d2", "version": "1.0"},
        quality={"status": "pass", "policy": "synthetic_test"},
        capabilities=["quarterly_net_profit"],
    )
    d1_doc = artifacts.describe(d1)
    d2_doc = artifacts.describe(d2)
    return DemoData(
        root=root,
        d1=d1,
        d2=d2,
        days=days,
        domain=domain,
        d1_sha256=d1_doc["release_sha256"],
        d2_sha256=d2_doc["release_sha256"],
    )


def mining_folds(days: tuple[date, ...]):
    """Two research folds for the synthetic 100-session demo."""
    from factorlab.mining.pipeline import MiningFold

    return (
        MiningFold(
            fold="fold_0",
            warmup_start=_bar_ts(days[0]),
            signal_start=_bar_ts(days[30]),
            signal_end_excl=_bar_ts(days[55]),
            settlement_end_excl=_bar_ts(days[72]),
            as_of=_bar_ts(days[95]),
        ),
        MiningFold(
            fold="fold_1",
            warmup_start=_bar_ts(days[20]),
            signal_start=_bar_ts(days[55]),
            signal_end_excl=_bar_ts(days[96]),
            settlement_end_excl=_bar_ts(days[99]),
            as_of=_bar_ts(days[99]),
        ),
    )


def training_folds(days: tuple[date, ...]):
    """Two rolling research folds for the synthetic 100-session demo."""
    from factorlab.training.pipeline import TrainingFold

    return (
        TrainingFold(
            fold="fold_0",
            fit_start=_bar_ts(days[30]),
            fit_through=_bar_ts(days[55]),
            selection_through=_bar_ts(days[55]),
            score_start=_bar_ts(days[60]),
            score_end_excl=_bar_ts(days[75]),
            as_of=_bar_ts(days[80]),
        ),
        TrainingFold(
            fold="fold_1",
            fit_start=_bar_ts(days[30]),
            fit_through=_bar_ts(days[85]),
            selection_through=_bar_ts(days[85]),
            score_start=_bar_ts(days[88]),
            score_end_excl=_bar_ts(days[96]),
            as_of=_bar_ts(days[99]),
        ),
    )
