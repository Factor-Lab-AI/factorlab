"""from_snapshot reconstructs DailyData through verified artifact APIs."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import runpy


from factorlab.api import DailyData
from factorlab.production import publish_daily
from factorlab.production.authoring import from_snapshot, make_data

_DEMO = None


def demo() -> DailyData:
    global _DEMO
    if _DEMO is None:
        path = Path(__file__).resolve().parents[2] / "demo/production/prices.py"
        _DEMO = runpy.run_path(str(path))["build"]()
    return _DEMO


def to_csv(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(fields)
    for row in rows:
        writer.writerow(["" if row[field] is None else row[field] for field in fields])
    return stream.getvalue()


def hand_files():
    dates = ("2025-01-06", "2025-01-07")
    start = "2025-01-06T00:00:00.000000Z"
    sessions = [
        {"open_at": f"{day}T09:00:00.000000Z",
         "bar_end": f"{day}T16:00:00.000000Z", "available_at": start}
        for day in dates
    ]
    membership = [
        {"sid": sid, "start": start, "end_excl": None, "available_at": start}
        for sid in ("001", "002")
    ]
    bars = []
    for index, sid in enumerate(("001", "002")):
        for offset, day in enumerate(dates):
            opening = 10.0 + index * 5 + offset
            bars.append({
                "sid": sid, "bar_end": f"{day}T16:00:00.000000Z",
                "available_at": f"{day}T16:00:00.000000Z",
                "open_at": f"{day}T09:00:00.000000Z",
                "open_available_at": f"{day}T09:00:00.000000Z",
                "open": opening, "close": round(opening + 1.25, 4),
                "volume": 100 + index * 10 + offset, "execution_open": opening,
                "split_ratio": 1.0,
            })
    bars.append({
        "sid": "001", "bar_end": "2025-01-06T16:00:00.000000Z",
        "available_at": "2025-01-06T18:00:00.000000Z",
        "open_at": "2025-01-06T09:00:00.000000Z",
        "open_available_at": "2025-01-06T09:00:00.000000Z",
        "open": 10.0, "close": 12.5, "volume": 100, "execution_open": 10.0,
        "split_ratio": 1.0,
    })
    reports = [
        {"sid": "001", "period_end": "2024-12-31T00:00:00.000000Z",
         "available_at": "2025-01-06T12:00:00.000000Z", "net_profit": -12.5},
        {"sid": "002", "period_end": "2024-12-31T00:00:00.000000Z",
         "available_at": "2025-01-06T13:00:00.000000Z", "net_profit": 3.0},
    ]
    return {
        "sessions.csv": to_csv(("open_at", "bar_end", "available_at"), sessions),
        "membership.csv": to_csv(("sid", "start", "end_excl", "available_at"), membership),
        "bars.csv": to_csv((
            "sid", "bar_end", "available_at", "open_at", "open_available_at",
            "open", "close", "volume", "execution_open", "split_ratio",
        ), bars),
        "reports.csv": to_csv(("sid", "period_end", "available_at", "net_profit"), reports),
    }


def code(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc).split(":", 1)[0]
    return None


def test_from_snapshot_roundtrips_demo_release(tmp_path):
    base = demo()
    prices, reports = publish_daily(tmp_path / "root", base)
    assert reports is None
    restored = from_snapshot(prices)
    assert isinstance(restored, DailyData)
    assert restored == base
    assert isinstance(from_snapshot(str(prices)), DailyData)


def test_from_snapshot_includes_reports_and_bars_revisions(tmp_path):
    data = make_data(
        "csv", hand_files(), demo(), {"delay_minutes": 3}, "hand", "1.0"
    )
    prices, reports_path = publish_daily(tmp_path / "root", data)
    restored = from_snapshot(prices, reports_path)
    assert isinstance(restored, DailyData)
    assert restored.name == "hand" and restored.version == "1.0"
    assert restored.domain == data.domain and restored.currency == data.currency
    assert restored.sessions == data.sessions
    assert restored.membership == data.membership
    assert restored.bars == data.bars
    assert restored.reports == data.reports
    assert len(restored.bars) == 5
    group = sorted(
        (row for row in restored.bars
         if row["sid"] == "001" and row["bar_end"] == "2025-01-06T16:00:00.000000Z"),
        key=lambda row: row["available_at"],
    )
    assert [row["available_at"] for row in group] == [
        "2025-01-06T16:03:00.000000Z", "2025-01-06T18:03:00.000000Z",
    ]
    assert [row["close"] for row in group] == [11.25, 12.5]
    # Omitting the reports path intentionally yields a prices-only snapshot.
    only_prices = from_snapshot(prices)
    assert isinstance(only_prices, DailyData)
    assert only_prices.reports is None
    assert only_prices.bars == restored.bars


def test_from_snapshot_rejects_missing_tampered_or_bad_inputs(tmp_path):
    base = demo()
    prices, _ = publish_daily(tmp_path / "root", base)
    assert code(lambda: from_snapshot(tmp_path / "missing")) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: from_snapshot(123)) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: from_snapshot(prices, tmp_path / "missing_reports")) == (
        "PRODUCTION_INPUT_INVALID"
    )
    manifest = prices / "manifest.json"
    original = manifest.read_text(encoding="utf-8")
    document = json.loads(original)
    document["quality"]["status"] = "changed"
    manifest.write_text(json.dumps(document), encoding="utf-8")
    assert code(lambda: from_snapshot(prices)) == "PRODUCTION_INPUT_INVALID"
    manifest.write_text(original, encoding="utf-8")
    database = prices / "artifact.sqlite"
    original_bytes = database.read_bytes()
    database.write_bytes(original_bytes + b"\x00")
    assert code(lambda: from_snapshot(prices)) == "PRODUCTION_INPUT_INVALID"
    database.write_bytes(original_bytes)
    assert isinstance(from_snapshot(prices), DailyData)


def test_from_snapshot_reports_path_must_hold_reports_table(tmp_path):
    base = demo()
    prices, _ = publish_daily(tmp_path / "root", base)
    assert code(lambda: from_snapshot(prices, prices)) == "PRODUCTION_INPUT_INVALID"
