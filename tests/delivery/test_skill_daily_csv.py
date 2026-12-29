"""CSV producers must work outside the framework checkout with the installed CLI."""

from contextlib import closing
import csv
import json
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess

import pytest

from .test_skill import command


ASSETS = Path(__file__).resolve().parents[2] / "skills/factorlab-data/assets"


def install_source(root):
    plugin = ASSETS / "csv_daily.py"
    assert plugin.is_file(), "The data Skill must include a local CSV producer"
    target = root / "production" / plugin.name
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(plugin, target)
    return target


def write_table(data, name, rows):
    with (data / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(reversed(rows[0])))
        writer.writeheader()
        writer.writerows(rows)


def write_prices(data):
    daily = runpy.run_path(str(ASSETS / "sample_prices.py"))["build"]()
    data.mkdir()
    write_table(data, "sessions", daily.sessions)
    write_table(data, "membership", daily.membership)
    # Absent D quote, unknown A close with a later correction, then a 2-for-1 split in B.
    first = daily.sessions[0]["bar_end"]
    split = daily.sessions[47]["bar_end"]
    bars = [r for r in daily.bars if (r["sid"], r["bar_end"]) != ("D", first)]
    bars[0]["close"] = None
    bars.append(dict(bars[0], close=40.5, available_at=daily.sessions[1]["bar_end"]))
    for row in bars:
        if row["sid"] == "B" and row["bar_end"] >= split:
            row["execution_open"] = row["open"] / 2
            row["split_ratio"] = 2 if row["bar_end"] == split else 1
    write_table(data, "bars", bars)
    return bars


def cli(root, *args, error=None):
    result = subprocess.run([root / ".venv/bin/factorlab", *args, "--project", root],
                            cwd=root.parent, capture_output=True, text=True, timeout=120)
    if error:
        assert result.returncode == 1 and not result.stdout
        assert json.loads(result.stderr) == {"error": error}
        return
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_csv_input_binds_real_installed_run_and_preserves_previous_releases(wheel, tmp_path):
    root = tmp_path / "business"
    initial = command(root, "--wheel", wheel)
    assert initial["studio"] == "ok"
    install_source(root)
    config = root / "factorlab.toml"
    header, plugins = config.read_text().split("[source]")
    registration = (ASSETS / "csv_registration.toml").read_text()
    config.write_text(header + registration + "\n[[factors]]" + plugins.split("[[factors]]", 1)[1])
    # The check loads the registration before raw data is available.
    assert cli(root, "check")["plugins"]["source"] == ["csv_daily"]
    data = root / "data"
    bars = write_prices(data)
    prices = cli(root, "run")
    assert prices["run_id"] != initial["run_id"] and prices["fills"] > 0
    assert len(prices["releases"]) == 5
    assert "dataset/csv_daily/1.0" in prices["releases"]
    published = root / "artifacts/runs" / prices["run_id"] / "published"
    database = published / "dataset/csv_daily/1.0/artifact.sqlite"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone() == (60,)
        assert db.execute("SELECT COUNT(*) FROM execution").fetchone() == (239,)
        assert db.execute("SELECT COUNT(*) FROM membership WHERE end_excl IS NULL").fetchone() == (4,)
        assert db.execute(
            "SELECT close FROM bars WHERE sid = 'A' ORDER BY bar_end, available_at LIMIT 2"
        ).fetchall() == [(None,), (40.5,)]
        assert db.execute(
            "SELECT sid FROM execution WHERE split_ratio = 2 AND execution_open * 2 = open"
        ).fetchall() == [("B",)]
    reports = [dict(sid="A", period_end="2024-12-31T00:00:00Z",
                    available_at="2025-01-27T16:00:00+00:00", net_profit=-45.5)]
    write_table(data, "reports", reports)
    combined = cli(root, "run")
    assert "dataset/csv_daily_reports/1.0" in combined["releases"]
    assert combined["source_sha256"] != prices["source_sha256"]
    assert cli(root, "verify", "--run", prices["run_id"]) == prices
    assert cli(root, "verify", "--run", combined["run_id"]) == combined

    current = root / "artifacts/current.json"
    before = current.read_bytes()
    for broken_rows, code in [
        ([dict(bars[0], volume="PRIVATE_SENTINEL"), *bars[1:]], "SOURCE_FAILED"),
        ([dict(bars[0], open_at="2025-01-06T09:00:00"), *bars[1:]], "INVALID_DAILY_DATA"),
        ([dict(bars[0], execution_open=-1), *bars[1:]], "INVALID_DAILY_DATA"),
        ([*bars[:-1], dict(bars[-1], execution_open=20.0)], "INVALID_DAILY_DATA"),
        ([*bars, bars[0]], "INVALID_DAILY_DATA"),
    ]:
        write_table(data, "bars", broken_rows)
        cli(root, "run", error=code)
        assert current.read_bytes() == before
    write_table(data, "bars", bars)
    (data / "reports.csv").write_text("sid,period_end,available_at,net_profit\n")
    cli(root, "run", error="INVALID_DAILY_DATA")
    assert current.read_bytes() == before
    assert cli(root, "verify") == combined


@pytest.mark.parametrize("bad_csv", [
    "sid,start,end_excl,available_at,sid\nA,t,,t,A\n",
    "sid,start,end_excl\nA,t,\n",
    "sid,start,end_excl,available_at\nA,t,,t,extra\n",
    "sid,start,end_excl,available_at\nA,t,\n",
])
def test_malformed_csv_never_silently_changes_columns(tmp_path, bad_csv):
    plugin = install_source(tmp_path)
    data = tmp_path / "data"
    write_prices(data)
    (data / "membership.csv").write_text(bad_csv)
    with pytest.raises(ValueError):
        runpy.run_path(str(plugin))["build"]()


def test_csv_conversion_and_link_boundary(tmp_path):
    plugin = install_source(tmp_path)
    data = tmp_path / "data"
    build = runpy.run_path(str(plugin))["build"]
    bars = write_prices(data)
    daily = build()
    assert daily.bars == bars and daily.reports is None
    assert isinstance(daily.bars[0]["volume"], int)
    write_table(data, "reports", [dict(sid="001", period_end="2024-12-31T00:00:00Z",
                                       available_at="2025-01-07T09:00:00Z", net_profit=-1.5)])
    report, = build().reports
    assert report["sid"] == "001" and report["net_profit"] == -1.5
    write_table(data, "bars", [dict(bars[0], volume="1.5")])
    with pytest.raises(ValueError, match="volume"):
        build()
    original = (data / "bars.csv").rename(tmp_path / "outside.csv")
    (data / "bars.csv").symlink_to(original)
    with pytest.raises(ValueError, match="LINK"):
        build()
