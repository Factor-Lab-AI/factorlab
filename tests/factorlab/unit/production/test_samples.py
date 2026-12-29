"""Runnable sample tests for the L1 daily composite and A-share minute products."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import csv
from datetime import date

from factorlab.io.artifacts import describe, read_rows
from factorlab.production import produce
from factorlab.production.samples import main, run_samples


def test_daily_composite_sample_publishes_revisions_membership_and_reports(tmp_path):
    result = run_samples(tmp_path)
    path = Path(result["daily_composite"]["published"])
    assert path == tmp_path / "published" / "dataset" / (
        "us_equity_daily_composite") / "2026.12-r1"
    doc = describe(path)
    assert doc["refresh"] == "session_close+4h"
    assert doc["capabilities"] == ["daily_close", "pit_membership", "reports_event"]
    tables = {t["name"]: t for t in doc["tables"]}
    assert set(tables) == {
        "bars", "membership", "reports", "source_snapshot", "calibration", "quality_issue"}
    bars_meta = tables["bars"]
    assert bars_meta["domain"] == {
        "market": "US", "id_space": "demo.sid.v1", "universe": "DEMO",
        "calendar": "XNYS", "timezone": "America/New_York",
    }
    assert bars_meta["clock"]["event"] == "bar_end"
    assert bars_meta["clock"]["known"] == "available_at"
    cols = {c["name"]: c for c in bars_meta["columns"]}
    assert cols["close"]["unit"] == "USD/share"
    assert cols["close"]["basis"] == "raw"
    assert cols["volume"]["unit"] == "shares"
    assert bars_meta["coverage"]["expected"] == 400
    assert bars_meta["coverage"]["valid"] == 401
    assert bars_meta["coverage"]["missing"] == 0
    assert bars_meta["coverage"]["quarantined"] == 0

    bars = read_rows(path, "bars")
    assert len(bars) == 401
    assert {r["sid"] for r in bars} == {"DEMO_A", "DEMO_B", "DEMO_C", "DEMO_D"}
    local_dates = {
        datetime.fromisoformat(r["bar_end"].replace("Z", "+00:00"))
        .astimezone(ZoneInfo("America/New_York")).date()
        for r in bars
    }
    assert len(local_dates) == 100
    assert min(local_dates).isoformat() == "2026-01-05"
    assert all(d.weekday() < 5 for d in local_dates)
    assert all(r["bar_end"].endswith("Z") and "." in r["bar_end"] for r in bars)

    # Post-close revision keeps both versions keyed by available_at.
    demo_b = [r for r in bars if r["sid"] == "DEMO_B"]
    by_bar_end = {}
    for row in demo_b:
        by_bar_end.setdefault(row["bar_end"], []).append(row)
    revised = [rows for rows in by_bar_end.values() if len(rows) == 2]
    assert len(revised) == 1
    revised = revised[0]
    revised.sort(key=lambda r: r["available_at"])
    assert revised[1]["available_at"] > revised[0]["available_at"]
    assert abs(revised[1]["close"] - revised[0]["close"] - 1.25) < 1e-9

    # A missing price stays null while the bar row remains present.
    null_close = [r for r in bars if r["close"] is None]
    assert len(null_close) == 1 and null_close[0]["sid"] == "DEMO_C"

    membership = read_rows(path, "membership")
    assert len(membership) == 4
    member = {r["sid"]: r for r in membership}
    assert member["DEMO_A"]["end_excl"] is None
    assert member["DEMO_C"]["end_excl"] == "2026-03-02T05:00:00.000000Z"
    assert member["DEMO_D"]["start"] == "2026-03-02T05:00:00.000000Z"
    assert member["DEMO_D"]["end_excl"] is None
    assert tables["membership"]["coverage"]["expected"] == 4
    assert tables["membership"]["coverage"]["valid"] == 4

    reports = read_rows(path, "reports")
    assert len(reports) == 9
    restatements = [
        r for r in reports
        if r["sid"] == "DEMO_A" and r["period_end"] == "2025-12-31T00:00:00.000000Z"]
    assert len(restatements) == 2
    restatements.sort(key=lambda r: r["available_at"])
    assert restatements[0]["available_at"] < restatements[1]["available_at"]
    assert restatements[1]["net_profit"] > restatements[0]["net_profit"]
    assert tables["reports"]["coverage"]["expected"] == 9
    assert tables["reports"]["coverage"]["valid"] == 9

    calibration = {r["table_name"]: r for r in read_rows(path, "calibration")}
    assert set(calibration) == {"bars", "membership", "reports"}
    assert all(r["status"] == "pass" for r in calibration.values())
    snapshots = {r["source"]: r for r in read_rows(path, "source_snapshot")}
    assert set(snapshots) == {"prices_snapshot", "membership_snapshot", "filings_snapshot"}
    assert all(r["adapter"] == "csv" for r in snapshots.values())
    assert read_rows(path, "quality_issue") == []


def test_a_share_minute_sample_uses_asia_shanghai_sessions_and_memory_source(tmp_path):
    result = run_samples(tmp_path)
    path = Path(result["a_share_minute"]["published"])
    assert path == tmp_path / "published" / "dataset" / "cn_a_share_minute" / "2026.12-r1"
    doc = describe(path)
    assert doc["refresh"] == "session_close+2h"
    assert doc["capabilities"] == ["minute_bars"]
    tables = {t["name"]: t for t in doc["tables"]}
    bars_meta = tables["bars"]
    assert bars_meta["domain"] == {
        "market": "CN", "id_space": "demo.cn.sid.v1", "universe": "DEMO_CN",
        "calendar": "XSHG", "timezone": "Asia/Shanghai",
    }
    assert bars_meta["frequency"] == "1m"
    assert bars_meta["clock"]["event"] == "bar_end"
    assert bars_meta["coverage"]["expected"] == 480
    assert bars_meta["coverage"]["valid"] == 479
    assert bars_meta["coverage"]["missing"] == 1
    assert bars_meta["coverage"]["quarantined"] == 0
    cols = {c["name"]: c for c in bars_meta["columns"]}
    assert cols["close"]["unit"] == "CNY/share"
    assert cols["volume"]["unit"] == "shares"

    bars = read_rows(path, "bars")
    assert len(bars) == 479
    assert {r["sid"] for r in bars} == {"600000", "000001"}
    times = [r["bar_end"] for r in bars]
    assert min(times) == "2026-01-05T01:31:00.000000Z"
    assert max(times) == "2026-01-05T07:00:00.000000Z"
    assert "2026-01-05T03:30:00.000000Z" in times  # 11:30 local, morning close
    assert "2026-01-05T05:01:00.000000Z" in times  # 13:01 local, afternoon open
    assert not any("2026-01-05T03:30:00.000000Z" < t < "2026-01-05T05:01:00.000000Z"
                   for t in times)
    pairs = {(r["sid"], r["bar_end"]) for r in bars}
    assert ("000001", "2026-01-05T03:15:00.000000Z") not in pairs  # missing 11:15 local
    assert ("600000", "2026-01-05T03:15:00.000000Z") in pairs

    calibration = {r["table_name"]: r for r in read_rows(path, "calibration")}
    assert calibration["bars"]["expected"] == 480
    assert calibration["bars"]["actual"] == 479
    assert calibration["bars"]["missing"] == 1
    assert calibration["bars"]["status"] == "pass"
    snapshots = read_rows(path, "source_snapshot")
    assert len(snapshots) == 1
    assert snapshots[0]["source"] == "minute_snapshot"
    assert snapshots[0]["adapter"] == "memory"
    assert snapshots[0]["rows"] == 479
    assert read_rows(path, "quality_issue") == []


def test_samples_cli_prints_json_and_is_runnable(tmp_path, capsys):
    code = main([str(tmp_path / "cli-work")])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"daily_composite", "a_share_minute"}
    daily = Path(payload["daily_composite"]["published"])
    minute = Path(payload["a_share_minute"]["published"])
    assert daily.is_dir() and minute.is_dir()
    assert describe(daily)["name"] == "us_equity_daily_composite"
    assert describe(minute)["name"] == "cn_a_share_minute"
    assert payload["daily_composite"]["release_sha256"] == describe(daily)["release_sha256"]

def test_daily_sample_whole_day_missing_keeps_denominator_and_revision_does_not_fill(tmp_path):
    from zoneinfo import ZoneInfo

    workdir = tmp_path / "gap"
    result = run_samples(workdir)
    recipe_path = workdir / "daily_composite" / "recipe.toml"
    inputs = workdir / "daily_composite"
    missing_day = date(2026, 2, 2)
    filtered = []
    with (inputs / "bars.csv").open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        header = reader.fieldnames
        for row in reader:
            local_date = datetime.fromisoformat(
                row["bar_end"].replace("Z", "+00:00")).astimezone(
                ZoneInfo("America/New_York")).date()
            if local_date != missing_day:
                filtered.append(row)
    assert len(filtered) == 397
    gap_csv = inputs / "bars_gap.csv"
    with gap_csv.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=header)
        writer.writeheader()
        writer.writerows(filtered)
    path = produce(
        tmp_path / "gap-published", recipe_path,
        {
            "prices_snapshot": gap_csv,
            "membership_snapshot": inputs / "membership.csv",
            "filings_snapshot": inputs / "reports.csv",
        },
    )
    doc = describe(path)
    bars = next(t for t in doc["tables"] if t["name"] == "bars")
    assert bars["coverage"]["expected"] == 400
    assert bars["coverage"]["valid"] == 397
    assert bars["coverage"]["missing"] == 4
    assert bars["coverage"]["quarantined"] == 0
    calibration = {r["table_name"]: r for r in read_rows(path, "calibration")}
    assert calibration["bars"]["expected"] == 400
    assert calibration["bars"]["actual"] == 397
    assert calibration["bars"]["missing"] == 4
    assert result["daily_composite"]["tables"]["bars"] == 401
