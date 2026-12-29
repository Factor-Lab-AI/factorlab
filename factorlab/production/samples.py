"""Runnable synthetic L1 samples: daily composite library and A-share minute library."""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from factorlab.io.artifacts import describe

from .pipeline import produce

_EXAMPLES = Path(__file__).resolve().parent / "examples"
_DAILY_SYMBOLS = ("DEMO_A", "DEMO_B", "DEMO_C", "DEMO_D")
_BASE_PRICES = {"DEMO_A": 100.0, "DEMO_B": 50.0, "DEMO_C": 25.0, "DEMO_D": 200.0}
_BASE_PROFIT = {"DEMO_A": 1000.0, "DEMO_B": 500.0, "DEMO_C": 250.0, "DEMO_D": 2000.0}
_MINUTE_SYMBOLS = ("600000", "000001")
_BASE_PX = {"600000": 10.0, "000001": 12.5}


def _utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds").replace(
        "+00:00", "Z")


def _weekdays(start: date, count: int) -> list[date]:
    days = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def _daily_local_close(day: date, tz_name: str) -> datetime:
    return datetime.combine(day, time(16, 0), tzinfo=ZoneInfo(tz_name))


def daily_composite_tables():
    """Return synthetic CSV-shaped rows for bars, membership and reports."""
    tz_name = "America/New_York"
    weekdays = _weekdays(date(2026, 1, 5), 100)
    bars = []
    for idx, day in enumerate(weekdays):
        bar_end = _daily_local_close(day, tz_name)
        available = bar_end + timedelta(minutes=30)
        for offset, sid in enumerate(_DAILY_SYMBOLS):
            close = round(_BASE_PRICES[sid] + idx * 0.10 + offset * 0.01, 4)
            open_price = round(close * 0.995, 4)
            volume = 1000 + idx * 10 + offset
            close_text = "" if (sid == "DEMO_C" and idx == 10) else f"{close:.4f}"
            bars.append({
                "sid": sid,
                "bar_end": _utc_iso(bar_end),
                "available_at": _utc_iso(available),
                "close_unadjusted": close_text,
                "open_unadjusted": f"{open_price:.4f}",
                "volume_raw": str(volume),
            })
            if sid == "DEMO_B" and idx == 50:
                bars.append({
                    "sid": sid,
                    "bar_end": _utc_iso(bar_end),
                    "available_at": _utc_iso(bar_end + timedelta(hours=3)),
                    "close_unadjusted": f"{close + 1.25:.4f}",
                    "open_unadjusted": f"{open_price:.4f}",
                    "volume_raw": str(volume),
                })
    membership = [
        {"sid": "DEMO_A", "start": "2025-01-01T05:00:00.000000Z",
         "end_excl": "", "available_at": "2025-01-01T05:00:00.000000Z"},
        {"sid": "DEMO_B", "start": "2025-01-01T05:00:00.000000Z",
         "end_excl": "", "available_at": "2025-01-01T05:00:00.000000Z"},
        {"sid": "DEMO_C", "start": "2025-01-01T05:00:00.000000Z",
         "end_excl": "2026-03-02T05:00:00.000000Z",
         "available_at": "2025-01-01T05:00:00.000000Z"},
        {"sid": "DEMO_D", "start": "2026-03-02T05:00:00.000000Z",
         "end_excl": "", "available_at": "2026-03-02T05:00:00.000000Z"},
    ]
    reports = []
    for offset, sid in enumerate(_DAILY_SYMBOLS):
        base = _BASE_PROFIT[sid]
        reports.append({
            "sid": sid, "period_end": "2025-12-31T00:00:00.000000Z",
            "available_at": "2026-02-10T21:00:00.000000Z",
            "net_profit": f"{base:.2f}",
        })
        reports.append({
            "sid": sid, "period_end": "2026-03-31T00:00:00.000000Z",
            "available_at": "2026-05-08T20:00:00.000000Z",
            "net_profit": f"{base + 100 + offset * 10:.2f}",
        })
    reports.append({
        "sid": "DEMO_A", "period_end": "2025-12-31T00:00:00.000000Z",
        "available_at": "2026-02-12T12:00:00.000000Z",
        "net_profit": f"{_BASE_PROFIT['DEMO_A'] + 50:.2f}",
    })
    return {"bars": bars, "membership": membership, "reports": reports}


def write_daily_composite_sample(workdir) -> tuple[Path, dict[str, Path]]:
    """Write the daily composite recipe copy and CSV source files under workdir."""
    target = Path(workdir) / "daily_composite"
    target.mkdir(parents=True, exist_ok=True)
    recipe_path = target / "recipe.toml"
    recipe_path.write_text(
        (_EXAMPLES / "daily_composite.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    tables = daily_composite_tables()
    headers = {
        "bars": ["sid", "bar_end", "available_at",
                 "close_unadjusted", "open_unadjusted", "volume_raw"],
        "membership": ["sid", "start", "end_excl", "available_at"],
        "reports": ["sid", "period_end", "available_at", "net_profit"],
    }
    paths = {}
    for name in ("bars", "membership", "reports"):
        path = target / f"{name}.csv"
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=headers[name])
            writer.writeheader()
            writer.writerows(tables[name])
        paths[name] = path
    return recipe_path, {
        "prices_snapshot": paths["bars"],
        "membership_snapshot": paths["membership"],
        "filings_snapshot": paths["reports"],
    }


def a_share_minute_inputs() -> list[dict]:
    """Return synthetic memory rows for the A-share 1-minute sample."""
    tz = ZoneInfo("Asia/Shanghai")
    day = date(2026, 1, 5)
    slots: list[datetime] = []
    for start, end in ((time(9, 30), time(11, 30)), (time(13, 0), time(15, 0))):
        current = datetime.combine(day, start, tzinfo=tz) + timedelta(minutes=1)
        stop = datetime.combine(day, end, tzinfo=tz)
        while current <= stop:
            slots.append(current)
            current += timedelta(minutes=1)
    rows: list[dict] = []
    for sid in _MINUTE_SYMBOLS:
        for idx, local in enumerate(slots):
            if sid == "000001" and local.strftime("%H:%M") == "11:15":
                continue
            available = local + timedelta(minutes=5)
            rows.append({
                "sid": sid,
                "bar_end": _utc_iso(local),
                "available_at": _utc_iso(available),
                "last_px": round(_BASE_PX[sid] + idx * 0.01, 4),
                "vol": 1000 + idx,
            })
    return rows


def write_a_share_minute_sample(workdir) -> tuple[Path, str]:
    """Write the A-share minute recipe copy under workdir."""
    target = Path(workdir) / "a_share_minute"
    target.mkdir(parents=True, exist_ok=True)
    recipe_path = target / "recipe.toml"
    recipe_path.write_text(
        (_EXAMPLES / "a_share_minute.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    return recipe_path, target


def _summary(path: Path) -> dict:
    doc = describe(path)
    return {
        "name": doc["name"],
        "version": doc["version"],
        "published": str(path),
        "release_sha256": doc["release_sha256"],
        "tables": {
            table["name"]: table["coverage"]["rows"] for table in doc["tables"]},
    }


def run_daily_composite(workdir, root=None) -> dict:
    """Generate the daily composite sample inputs, produce, and describe it."""
    workdir = Path(workdir)
    root = Path(root) if root is not None else workdir / "published"
    recipe_path, sources = write_daily_composite_sample(workdir)
    path = produce(root, recipe_path, sources)
    return _summary(path)


def run_a_share_minute(workdir, root=None) -> dict:
    """Generate the A-share minute sample inputs, produce, and describe it."""
    workdir = Path(workdir)
    root = Path(root) if root is not None else workdir / "published"
    recipe_path, _ = write_a_share_minute_sample(workdir)
    path = produce(root, recipe_path, {"minute_snapshot": a_share_minute_inputs()})
    return _summary(path)


def run_samples(workdir) -> dict:
    """Run both synthetic L1 samples under one publish root."""
    workdir = Path(workdir)
    root = workdir / "published"
    return {
        "daily_composite": run_daily_composite(workdir, root),
        "a_share_minute": run_a_share_minute(workdir, root),
    }


def main(argv=None) -> int:
    """CLI entry point for the runnable synthetic samples."""
    parser = argparse.ArgumentParser(
        prog="python -m factorlab.production.samples",
        description="Produce the synthetic daily composite and A-share minute L1 samples.",
    )
    parser.add_argument(
        "workdir", nargs="?", default="var/fl6_data_sample",
        help="directory for sample inputs and published datasets (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    result = run_samples(args.workdir)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
