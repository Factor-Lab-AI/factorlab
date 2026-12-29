"""Unit/integration tests for L1 produce() against the synced P0 artifact port."""
from __future__ import annotations

import csv
import shutil
from pathlib import Path

import pytest

from factorlab.io.artifacts import ArtifactError, describe, read_rows
from factorlab.production import produce
from factorlab.production.errors import ProductionError
from factorlab.production.recipe import load_recipe

DOCUMENTED_TOML = """
[product]
name = "us_equity_daily"
version = "2026.12-r1"
start = "2016-01-01"
end_excl = "2026-01-01"
timezone = "America/New_York"
calendar = "XNYS"
refresh = "session_close+4h"
revision_lookback_sessions = 10
quality_policy = "daily_v1"

[[tables]]
name = "bars"
source = "prices_snapshot"
frequency = "1d"
key = ["sid", "bar_end", "available_at"]
columns = ["sid", "bar_end", "available_at", "close", "volume"]
mapping = { close = "close_unadjusted", volume = "volume_raw" }

[[tables]]
name = "reports"
source = "filings_snapshot"
frequency = "event"
key = ["issuer_id", "period_end", "available_at"]
columns = ["issuer_id", "period_end", "available_at", "net_profit"]
"""


def _csv(path: Path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def _simple_raw(name="demo", version="v1", **product_extra):
    product = {
        "name": name,
        "version": version,
        "start": "2026-01-05",
        "end_excl": "2026-01-07",
        "timezone": "UTC",
        "calendar": "XNYS",
        "market": "US",
        "id_space": "demo.sid.v1",
        "universe": "DEMO",
    }
    product.update(product_extra)
    return {
        "product": product,
        "tables": [
            {
                "name": "bars",
                "source": "prices",
                "frequency": "1d",
                "key": ["sid", "bar_end", "available_at"],
                "columns": {
                    "sid": "text",
                    "bar_end": {"type": "instant", "semantic": "bar_end"},
                    "available_at": {"type": "instant", "semantic": "first_usable"},
                    "close": {"type": "float64", "nullable": True,
                              "semantic": "close", "unit": "USD/share", "basis": "raw",
                              "min": 0},
                },
                "expected_sessions": ["2026-01-05", "2026-01-06"],
            }
        ],
    }


def _row(sid, day="2026-01-05", close=10.0, available="21:30"):
    return {
        "sid": sid,
        "bar_end": f"{day}T21:00:00Z",
        "available_at": f"{day}T{available}:00Z",
        "close": close,
    }


def test_documented_toml_publishes_dataset_with_csv_sources(tmp_path):
    root = tmp_path / "root"
    recipe_path = tmp_path / "recipe.toml"
    recipe_path.write_text(DOCUMENTED_TOML, encoding="utf-8")
    prices = _csv(
        tmp_path / "prices.csv",
        ["sid", "bar_end", "available_at", "close_unadjusted", "volume_raw"],
        [
            ["A", "2024-01-02T21:00:00Z", "2024-01-02T21:30:00Z", "100.5", "1000"],
            ["B", "2024-01-02T21:00:00Z", "2024-01-02T21:30:00Z", "20.25", "2000"],
            ["A", "2024-01-03T21:00:00Z", "2024-01-03T21:30:00Z", "101", "1100"],
            ["B", "2024-01-03T21:00:00Z", "2024-01-03T21:30:00Z", "", "2100"],
        ],
    )
    filings = _csv(
        tmp_path / "filings.csv",
        ["issuer_id", "period_end", "available_at", "net_profit"],
        [["I1", "2023-12-31T00:00:00Z", "2024-02-01T21:00:00Z", "50"]],
    )
    path = produce(root, recipe_path, {
        "prices_snapshot": prices, "filings_snapshot": filings})

    assert path == root / "dataset" / "us_equity_daily" / "2026.12-r1"
    doc = describe(path)
    assert doc["protocol"] == "factorlab.artifact/1"
    assert doc["kind"] == "dataset"
    assert doc["name"] == "us_equity_daily"
    assert doc["version"] == "2026.12-r1"
    assert doc["refresh"] == "session_close+4h"
    assert doc["capabilities"] == []
    assert doc["inputs"] == []
    assert doc["quality"]["policy"] == "daily_v1"
    assert doc["quality"]["status"] == "pass"
    recipe = load_recipe(recipe_path)
    assert doc["producer"]["id"] == "factorlab.production"
    assert doc["producer"]["version"] == "1.0"
    assert doc["producer"]["recipe_sha256"] == recipe.sha256
    assert len(doc["producer"]["source_sha256"]) == 64

    tables = {t["name"]: t for t in doc["tables"]}
    assert set(tables) == {
        "bars", "reports", "source_snapshot", "calibration", "quality_issue"}
    bars = tables["bars"]
    assert bars["key"] == ["sid", "bar_end", "available_at"]
    assert bars["frequency"] == "1d"
    assert bars["clock"] == {
        "event": "bar_end", "known": "available_at", "rule": "source_timestamp"}
    assert bars["domain"] == {"calendar": "XNYS", "timezone": "America/New_York"}
    cols = {c["name"]: c for c in bars["columns"]}
    assert (cols["sid"]["type"], cols["sid"]["nullable"], cols["sid"]["semantic"]) == (
        "text", False, "security_id")
    assert "unit" not in cols["close"] and "basis" not in cols["close"]
    assert cols["close"]["semantic"] == "close"
    assert cols["close"]["type"] == "float64"
    import exchange_calendars

    session_count = len(exchange_calendars.get_calendar("XNYS").sessions_in_range(
        "2016-01-01", "2025-12-31"))
    expected_bars = 2 * session_count
    assert bars["coverage"]["expected"] == expected_bars
    assert bars["coverage"]["valid"] == 4
    assert bars["coverage"]["missing"] == expected_bars - 4
    assert bars["coverage"]["rows"] == 4
    assert bars["range"]["start"] == "2024-01-02T21:00:00.000000Z"
    assert bars["range"]["end_excl"] == "2024-01-03T21:00:00.000001Z"
    assert tables["reports"]["clock"]["event"] == "period_end"
    assert tables["reports"]["clock"]["known"] == "available_at"

    rows = read_rows(path, "bars")
    assert [
        (r["sid"], r["bar_end"], r["available_at"], r["close"], r["volume"])
        for r in rows
    ] == [
        ("A", "2024-01-02T21:00:00.000000Z", "2024-01-02T21:30:00.000000Z", 100.5, 1000.0),
        ("A", "2024-01-03T21:00:00.000000Z", "2024-01-03T21:30:00.000000Z", 101.0, 1100.0),
        ("B", "2024-01-02T21:00:00.000000Z", "2024-01-02T21:30:00.000000Z", 20.25, 2000.0),
        ("B", "2024-01-03T21:00:00.000000Z", "2024-01-03T21:30:00.000000Z", None, 2100.0),
    ]
    assert read_rows(path, "reports") == [{
        "issuer_id": "I1", "period_end": "2023-12-31T00:00:00.000000Z",
        "available_at": "2024-02-01T21:00:00.000000Z", "net_profit": 50.0}]

    snapshots = {r["source"]: r for r in read_rows(path, "source_snapshot")}
    assert list(snapshots) == ["filings_snapshot", "prices_snapshot"]
    assert snapshots["prices_snapshot"]["adapter"] == "csv"
    assert snapshots["prices_snapshot"]["rows"] == 4
    assert snapshots["prices_snapshot"]["priority"] is None
    assert len(snapshots["prices_snapshot"]["sha256"]) == 64

    calibration = {r["table_name"]: r for r in read_rows(path, "calibration")}
    assert list(calibration) == ["bars", "reports"]
    assert calibration["bars"]["expected"] == expected_bars
    assert calibration["bars"]["actual"] == 4
    assert calibration["bars"]["missing"] == expected_bars - 4
    assert calibration["bars"]["quarantined"] == 0
    assert calibration["bars"]["status"] == "pass"
    assert calibration["bars"]["window_start"] == "2016-01-01T05:00:00.000000Z"
    assert calibration["bars"]["window_end_excl"] == "2026-01-01T05:00:00.000000Z"
    assert calibration["bars"]["mapping"] == '{"close":"close_unadjusted","volume":"volume_raw"}'
    assert '"policy":"daily_v1"' in calibration["bars"]["rules"]
    assert read_rows(path, "quality_issue") == []

    # The two-file release is portable to a fresh directory.
    moved = tmp_path / "moved"
    moved.mkdir()
    shutil.copy2(path / "artifact.sqlite", moved / "artifact.sqlite")
    shutil.copy2(path / "manifest.json", moved / "manifest.json")
    assert describe(moved)["release_sha256"] == doc["release_sha256"]
    assert read_rows(moved, "bars") == rows


def test_dict_recipe_memory_sources_and_idempotent_rerun(tmp_path):
    root = tmp_path / "root"
    raw = _simple_raw()
    rows = [_row("A", close=10.0), _row("B", close=20.0), _row("A", day="2026-01-06", close=11.0)]
    path = produce(root, raw, {"prices": rows})
    assert path == root / "dataset" / "demo" / "v1"
    assert read_rows(path, "bars") == [
        {"sid": "A", "bar_end": "2026-01-05T21:00:00.000000Z",
         "available_at": "2026-01-05T21:30:00.000000Z", "close": 10.0},
        {"sid": "A", "bar_end": "2026-01-06T21:00:00.000000Z",
         "available_at": "2026-01-06T21:30:00.000000Z", "close": 11.0},
        {"sid": "B", "bar_end": "2026-01-05T21:00:00.000000Z",
         "available_at": "2026-01-05T21:30:00.000000Z", "close": 20.0},
    ]
    snapshot = {
        p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in root.rglob("*") if p.is_file()
    }
    again = produce(root, raw, {"prices": list(reversed(rows))})
    assert again == path
    reordered = [dict(reversed(list(row.items()))) for row in rows]
    assert produce(root, raw, {"prices": reordered}) == path
    after = {
        p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in root.rglob("*") if p.is_file()
    }
    assert after == snapshot


def test_source_correction_and_recipe_change_create_new_versions_and_keep_old(tmp_path):
    root = tmp_path / "root"
    raw = _simple_raw(version="v1")
    rows = [_row("A", close=10.0)]
    first = produce(root, raw, {"prices": rows})
    first_doc = describe(first)
    first_manifest = (first / "manifest.json").read_bytes()
    assert read_rows(first, "bars")[0]["close"] == 10.0

    corrected = dict(raw, product=dict(raw["product"], version="v2"))
    second = produce(root, corrected, {"prices": [_row("A", close=11.0)]})
    assert second != first
    second_doc = describe(second)
    assert second_doc["producer"]["source_sha256"] != first_doc["producer"]["source_sha256"]
    assert read_rows(second, "bars")[0]["close"] == 11.0
    assert read_rows(first, "bars")[0]["close"] == 10.0
    assert (first / "manifest.json").read_bytes() == first_manifest
    assert describe(first)["release_sha256"] == first_doc["release_sha256"]

    recipe_changed = dict(raw, product=dict(raw["product"], version="v3"))
    recipe_changed["tables"] = [dict(raw["tables"][0], role="market_bar")]
    third = produce(root, recipe_changed, {"prices": rows})
    assert third != first and third != second
    assert describe(third)["producer"]["recipe_sha256"] != first_doc["producer"]["recipe_sha256"]
    assert describe(first)["release_sha256"] == first_doc["release_sha256"]

    # Same version with changed content must conflict and leave the old release intact.
    with pytest.raises(ArtifactError) as info:
        produce(root, raw, {"prices": [_row("A", close=99.0)]})
    assert "VERSION_CONFLICT" in str(info.value)
    assert (first / "manifest.json").read_bytes() == first_manifest
    assert read_rows(first, "bars")[0]["close"] == 10.0


def test_anomalies_are_published_in_quality_issue_and_coverage(tmp_path):
    root = tmp_path / "root"
    raw = _simple_raw()
    rows = [_row("A", close=10.0), _row("B", close="bad"), _row("C", close=-1.0)]
    path = produce(root, raw, {"prices": rows})
    doc = describe(path)
    tables = {t["name"]: t for t in doc["tables"]}
    assert tables["bars"]["coverage"]["expected"] == 6
    assert tables["bars"]["coverage"]["valid"] == 1
    assert tables["bars"]["coverage"]["quarantined"] == 2
    assert tables["bars"]["coverage"]["missing"] == 5
    assert doc["quality"]["tables"]["bars"]["quarantined"] == 2
    assert doc["quality"]["issues"] == {"RANGE_ERROR": 1, "TYPE_ERROR": 1}
    issues = read_rows(path, "quality_issue")
    assert [i["issue_seq"] for i in issues] == [0, 1]
    assert {i["reason"] for i in issues} == {"TYPE_ERROR", "RANGE_ERROR"}
    assert {i["field"] for i in issues} == {"close"}
    assert all('"sid"' in i["key"] for i in issues)
    assert read_rows(path, "bars")[0]["sid"] == "A"


def test_calibration_failure_preserves_old_version_and_does_not_block_other_products(tmp_path):
    root = tmp_path / "root"
    raw = _simple_raw(version="v1")
    good = produce(root, raw, {"prices": [_row("A", close=10.0)]})
    before = {
        p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in root.rglob("*") if p.is_file()
    }

    strict = _simple_raw(version="v2", calibration={"max_quarantine_ratio": 0.0})
    with pytest.raises(ProductionError) as info:
        produce(root, strict, {"prices": [_row("A", close=10.0), _row("B", close="bad")]})
    err = info.value
    assert err.code == "CALIBRATION_FAILED"
    assert err.context["table"] == "bars"
    assert err.context["failed"] == ["max_quarantine_ratio"]
    assert err.context["issues"][0]["field"] == "close"
    assert '"sid"' in err.context["issues"][0]["key"]
    assert not (root / "dataset" / "demo" / "v2").exists()
    after = {
        p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in root.rglob("*") if p.is_file()
    }
    assert after == before

    other = _simple_raw(name="other", version="v1")
    published = produce(root, other, {"prices": [_row("A", close=7.0)]})
    assert published == root / "dataset" / "other" / "v1"
    assert read_rows(good, "bars")[0]["close"] == 10.0


def test_structural_and_key_errors_report_fields_and_keys_without_publishing(tmp_path):
    root = tmp_path / "root"
    good = _row("A")

    # unsupported column
    raw = _simple_raw()
    raw["tables"][0]["columns"] = {
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"type": "float64", "unit": "USD/share"},
        "extra": "decimal",
    }
    raw["tables"][0]["key"] = ["sid", "bar_end", "available_at"]
    with pytest.raises(ProductionError) as info:
        produce(root, raw, {"prices": [good]})
    assert info.value.code == "UNSUPPORTED_COLUMN"
    assert info.value.context["table"] == "bars"
    assert info.value.context["column"] == "extra"

    # unit conflict
    raw = _simple_raw()
    raw["tables"][0]["columns"]["close"] = {
        "type": "float64", "unit": "USD/share", "semantic": "close"}
    raw["tables"][0]["units"] = {"close": "EUR/share"}
    with pytest.raises(ProductionError) as info:
        produce(root, raw, {"prices": [good]})
    assert info.value.code == "UNIT_CONFLICT"
    assert info.value.context["table"] == "bars"
    assert info.value.context["column"] == "close"
    assert set(info.value.context["units"]) == {"USD/share", "EUR/share"}

    # missing time semantics
    raw = _simple_raw()
    raw["tables"][0]["columns"] = ["sid", "close"]
    raw["tables"][0]["key"] = ["sid"]
    with pytest.raises(ProductionError) as info:
        produce(root, raw, {"prices": [{"sid": "A", "close": "1"}]})
    assert info.value.code == "TIME_SEMANTICS_MISSING"
    assert info.value.context["table"] == "bars"
    assert info.value.context["key"] == ["sid"]

    # missing mapped source column
    raw = _simple_raw()
    raw["tables"][0]["mapping"] = {"close": "px"}
    with pytest.raises(ProductionError) as info:
        produce(root, raw, {"prices": [good]})
    assert info.value.code == "COLUMN_MISSING"
    assert info.value.context == {
        "source": "prices", "table": "bars", "column": "close", "field": "px"}

    # duplicate primary key
    raw = _simple_raw()
    with pytest.raises(ProductionError) as info:
        produce(root, raw, {"prices": [good, dict(good)]})
    assert info.value.code == "DUPLICATE_KEY"
    assert info.value.context["table"] == "bars"
    assert info.value.context["fields"] == ["sid", "bar_end", "available_at"]
    assert info.value.context["key"]["sid"] == "A"

    # missing runtime source
    with pytest.raises(ProductionError) as info:
        produce(root, _simple_raw(), {})
    assert info.value.code == "SOURCE_MISSING"
    assert info.value.context["source"] == "prices"
    assert info.value.context["table"] == "bars"

    # minute grid error
    minute_raw = {
        "product": {
            "name": "minute_demo", "version": "v1",
            "start": "2026-01-05", "end_excl": "2026-01-06",
            "timezone": "Asia/Shanghai", "calendar": "XSHG",
        },
        "tables": [{
            "name": "bars", "source": "minutes", "frequency": "1m",
            "bar_semantics": "end",
            "sessions": [["09:30", "11:30"], ["13:00", "15:00"]],
            "key": ["sid", "bar_end", "available_at"],
            "columns": ["sid", "bar_end", "available_at", "close"],
        }],
    }
    bad = {
        "sid": "600000", "bar_end": "2026-01-05T04:00:00Z",
        "available_at": "2026-01-05T04:01:00Z", "close": 1.0,
    }
    with pytest.raises(ProductionError) as info:
        produce(root, minute_raw, {"minutes": [bad]})
    assert info.value.code == "MINUTE_GRID"
    assert info.value.context["table"] == "bars"
    assert info.value.context["field"] == "bar_end"
    assert info.value.context["reason"] == "OFF_GRID"
    assert info.value.context["key"]["sid"] == "600000"

    assert not root.exists() or not list(root.rglob("manifest.json"))


def test_rich_metadata_reaches_manifest(tmp_path):
    raw = _simple_raw(
        refresh="session_close+4h", capabilities=["daily_close"],
        retention={"keep_days": 30},
        producer={"id": "custom", "version": "9.9"},
    )
    raw["sources"] = {"prices": {"priority": 2, "units": {"close": "USD/share"}}}
    raw["tables"][0]["columns"]["close"]["basis"] = "raw"
    raw["tables"][0].update({"role": "market_bar", "grain": "security_time"})
    path = produce(tmp_path / "root", raw, {"prices": [_row("A")]})
    doc = describe(path)
    assert doc["refresh"] == "session_close+4h"
    assert doc["capabilities"] == ["daily_close"]
    assert doc["producer"]["id"] == "custom"
    assert doc["producer"]["version"] == "9.9"
    assert doc["quality"]["retention"] == {"keep_days": 30}
    tables = {t["name"]: t for t in doc["tables"]}
    assert tables["bars"]["role"] == "market_bar"
    assert tables["bars"]["grain"] == "security_time"
    cols = {c["name"]: c for c in tables["bars"]["columns"]}
    assert cols["close"]["unit"] == "USD/share"
    assert cols["close"]["basis"] == "raw"
    snap = read_rows(path, "source_snapshot")[0]
    assert snap["priority"] == 2

def test_warmup_days_extend_event_window_and_calibration_window(tmp_path):
    raw = {
        "product": {
            "name": "warm_demo", "version": "v1",
            "start": "2026-01-05", "end_excl": "2026-01-08",
            "timezone": "UTC", "calendar": "XNYS",
        },
        "tables": [{
            "name": "reports", "source": "filings", "frequency": "event",
            "key": ["sid", "period_end", "available_at"],
            "columns": ["sid", "period_end", "available_at", "net_profit"],
            "warmup_days": 10,
        }],
    }
    rows = [
        {"sid": "A", "period_end": "2025-12-28T00:00:00Z",
         "available_at": "2026-01-02T21:00:00Z", "net_profit": "5"},
        {"sid": "A", "period_end": "2026-01-05T00:00:00Z",
         "available_at": "2026-01-10T21:00:00Z", "net_profit": "6"},
    ]
    path = produce(tmp_path / "root", raw, {"filings": rows})
    assert [r["period_end"] for r in read_rows(path, "reports")] == [
        "2025-12-28T00:00:00.000000Z", "2026-01-05T00:00:00.000000Z"]
    calibration = read_rows(path, "calibration")[0]
    assert calibration["window_start"] == "2025-12-26T00:00:00.000000Z"
    assert calibration["expected"] == 2
    assert calibration["actual"] == 2
    assert calibration["missing"] == 0
    assert '"warmup_days":10' in calibration["rules"]
