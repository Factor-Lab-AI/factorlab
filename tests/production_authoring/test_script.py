"""write_inputs and render_script: deterministic, safe, reloadable output."""
from __future__ import annotations

import ast
import csv
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys


from factorlab.api import DailyData
from factorlab.io.artifacts import describe, read_rows
from factorlab.production import publish_daily
from factorlab.production.authoring import make_data, render_script, write_inputs

_REPO = Path(__file__).resolve().parents[2]
_DEMO = None


def demo() -> DailyData:
    global _DEMO
    if _DEMO is None:
        path = _REPO / "demo/production/prices.py"
        _DEMO = runpy.run_path(str(path))["build"]()
    return _DEMO


def code(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc).split(":", 1)[0]
    return None


def payload(data: DailyData) -> dict:
    return {
        "name": data.name,
        "version": data.version,
        "domain": dict(data.domain),
        "currency": data.currency,
        "sessions": list(data.sessions),
        "membership": list(data.membership),
        "bars": list(data.bars),
        "reports": None if data.reports is None else list(data.reports),
    }


def to_csv(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(fields)
    for row in rows:
        writer.writerow(["" if row[field] is None else row[field] for field in fields])
    return stream.getvalue()


def csv_with_reports_and_sentinel():
    start = "2025-01-06T00:00:00.000000Z"
    sessions = [
        {"open_at": "2025-01-06T09:00:00.000000Z",
         "bar_end": "2025-01-06T16:00:00.000000Z", "available_at": start},
    ]
    membership = [
        {"ticker": "001", "start": start, "end_excl": None, "available_at": start},
    ]
    bars = [
        {
            "ticker": "001", "bar_end": "2025-01-06T16:00:00.000000Z",
            "available_at": "2025-01-06T16:00:00.000000Z",
            "open_at": "2025-01-06T09:00:00.000000Z",
            "open_available_at": "2025-01-06T09:00:00.000000Z",
            "open": 123.4567, "close": 124.5678, "shares": 7,
            "execution_open": 123.4567, "split_ratio": 1.0,
        },
        {
            "ticker": "001", "bar_end": "2025-01-06T16:00:00.000000Z",
            "available_at": "2025-01-06T18:00:00.000000Z",
            "open_at": "2025-01-06T09:00:00.000000Z",
            "open_available_at": "2025-01-06T09:00:00.000000Z",
            "open": 123.4567, "close": 125.0, "shares": 7,
            "execution_open": 123.4567, "split_ratio": 1.0,
        },
    ]
    reports = [
        {"ticker": "001", "period_end": "2024-12-31T00:00:00.000000Z",
         "available_at": "2025-01-06T12:00:00.000000Z", "net_profit": -1.25},
    ]
    return {
        "sessions.csv": to_csv(("open_at", "bar_end", "available_at"), sessions),
        "membership.csv": to_csv(
            ("ticker", "start", "end_excl", "available_at"), membership
        ),
        "bars.csv": to_csv(
            ("ticker", "bar_end", "available_at", "open_at", "open_available_at",
             "open", "close", "shares", "execution_open", "split_ratio"), bars
        ),
        "reports.csv": to_csv(
            ("ticker", "period_end", "available_at", "net_profit"), reports
        ),
    }


def _imports(script: str):
    tree = ast.parse(script)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.append(node.module or "")
    return found


def test_write_inputs_and_render_script_roundtrip_sample(tmp_path):
    recipe = {"days": 3, "symbols": ["002", "001"], "delay_minutes": 3}
    data = make_data("sample", {}, demo(), recipe, "prices", "1.0")
    assert isinstance(data, DailyData)
    project = tmp_path / "project"
    write_inputs(project, data)
    data_dir = project / "data"
    assert sorted(path.name for path in data_dir.iterdir()) == [
        "bars.csv", "membership.csv", "sessions.csv",
    ]
    first_read = {path.name: path.read_bytes() for path in data_dir.iterdir()}
    write_inputs(project, data)
    assert {path.name: path.read_bytes() for path in data_dir.iterdir()} == first_read
    other = tmp_path / "other"
    write_inputs(other, data)
    assert {path.name: path.read_bytes() for path in (other / "data").iterdir()} == first_read
    lines = data_dir.joinpath("sessions.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "open_at,bar_end,available_at"
    assert len(lines) == 4
    assert "2025-01-06T09:00:00.000000Z" in lines[1]
    assert data_dir.joinpath("reports.csv").exists() is False

    script = render_script(data, recipe)
    assert isinstance(script, str)
    assert script == render_script(data, recipe)
    assert "def build() -> DailyData:" in script
    tree = ast.parse(script)
    assert tree is not None
    imports = _imports(script)
    assert set(imports) <= {"__future__", "csv", "pathlib", "factorlab.api"}
    assert "from factorlab.api import DailyData" in script
    assert str(tmp_path) not in script
    assert "/Users/" not in script and "var/qa" not in script
    assert "16:03:00.000000Z" not in script
    assert "2025-01-06T09:00:00.000000Z" not in script
    assert "39.8186" not in script

    production = project / "production"
    production.mkdir()
    script_path = production / "prices.py"
    script_path.write_text(script, encoding="utf-8")
    built = runpy.run_path(str(script_path))["build"]()
    assert isinstance(built, DailyData)
    assert built == data

    # Importing the module does not read data files or run build().
    isolated = tmp_path / "import_only" / "production"
    isolated.mkdir(parents=True)
    import_only = isolated / "prices.py"
    import_only.write_text(script, encoding="utf-8")
    module = runpy.run_path(str(import_only))
    assert callable(module["build"])

    original_prices, original_reports = publish_daily(tmp_path / "orig", data)
    built_prices, built_reports = publish_daily(tmp_path / "built", built)
    assert original_reports is None and built_reports is None
    original_doc = describe(original_prices)
    built_doc = describe(built_prices)
    # published_at and the timestamp-bound release id differ by design; all data
    # content, schema and file digests must match.
    for key in ("published_at", "release_sha256"):
        original_doc.pop(key, None)
        built_doc.pop(key, None)
    assert built_doc == original_doc
    assert read_rows(built_prices, "bars") == read_rows(original_prices, "bars")
    assert read_rows(built_prices, "execution") == read_rows(original_prices, "execution")


def test_script_reloads_outside_framework_source_tree(tmp_path):
    recipe = {"days": 4, "symbols": ["001", "002"], "delay_minutes": 1}
    data = make_data("sample", {}, demo(), recipe, "prices", "1.0")
    project = tmp_path / "project"
    write_inputs(project, data)
    production = project / "production"
    production.mkdir()
    script = render_script(data, recipe)
    (production / "prices.py").write_text(script, encoding="utf-8")

    outside = tmp_path / "outside"
    outside.mkdir()
    copy = outside / "copied_project"
    shutil.copytree(project, copy)
    runner = (
        "import json, runpy, sys\n"
        "data = runpy.run_path(sys.argv[1])['build']()\n"
        "payload = {\n"
        " 'name': data.name, 'version': data.version, 'domain': dict(data.domain),\n"
        " 'currency': data.currency, 'sessions': list(data.sessions),\n"
        " 'membership': list(data.membership), 'bars': list(data.bars),\n"
        " 'reports': None if data.reports is None else list(data.reports),\n"
        "}\n"
        "print(json.dumps(payload, sort_keys=True))\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(_REPO)
    result = subprocess.run(
        [sys.executable, "-c", runner, "production/prices.py"],
        cwd=copy, env=env, capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == json.loads(json.dumps(payload(data), sort_keys=True))
    assert Path(copy).is_dir() and not str(Path(copy)).startswith(str(_REPO))


def test_write_inputs_and_script_preserve_reports_revisions_and_no_raw_csv_interpolation(
    tmp_path,
):
    files = csv_with_reports_and_sentinel()
    recipe = {"rename": {"ticker": "sid", "shares": "volume"}, "delay_minutes": 3}
    data = make_data("csv", files, demo(), recipe, "csv_daily", "1.0")
    assert isinstance(data, DailyData)
    project = tmp_path / "project"
    write_inputs(project, data)
    assert (project / "data/reports.csv").is_file()
    bars_text = (project / "data/bars.csv").read_text(encoding="utf-8")
    assert bars_text.splitlines()[0].startswith("sid,bar_end,available_at,")
    assert "001" in bars_text
    script = render_script(data, recipe)
    assert "123.4567" not in script
    assert "124.5678" not in script
    assert "125.0" not in script
    assert "SECRET" not in script and "ticker" not in script
    assert "shares" not in script
    production = project / "production"
    production.mkdir()
    (production / "csv_daily.py").write_text(script, encoding="utf-8")
    built = runpy.run_path(str(production / "csv_daily.py"))["build"]()
    assert isinstance(built, DailyData)
    assert built == data
    prices, reports = publish_daily(tmp_path / "pub", built)
    assert reports is not None
    assert len(data.bars) == 2 and len(data.reports) == 1
    assert describe(prices)["name"] == "csv_daily"
    assert describe(reports)["name"] == "csv_daily_reports"


def test_render_script_changes_with_typed_rules_and_ignores_dict_order():
    data = make_data("sample", {}, demo(), {"days": 2}, "prices", "1.0")
    assert isinstance(data, DailyData)
    baseline = render_script(data, {})
    for recipe in (
        {"days": 3},
        {"delay_minutes": 3},
        {"append_days": 5},
        {"symbols": ["A"]},
        {"start": "2025-01-06"},
        {"rebuild": True},
        {"rename": {"a": "sid"}},
    ):
        assert render_script(data, recipe) != baseline, recipe
    assert render_script(data, {"days": 3, "delay_minutes": 1}) == render_script(
        data, {"delay_minutes": 1, "days": 3}
    )
    renamed = render_script(data, {"rename": {"SECRET_HEADER": "sid"}})
    assert "SECRET_HEADER" not in renamed
    assert render_script(data, {"rename": {"SECRET_HEADER": "sid"}}) != render_script(
        data, {"rename": {"SECRET_HEADER": "volume", "another": "open"}}
    )


def test_original_demo_template_reconstruction_roundtrips(tmp_path):
    base = demo()
    project = tmp_path / "original"
    write_inputs(project, base)
    production = project / "production"
    production.mkdir()
    script = render_script(base, {})
    script_path = production / "prices.py"
    script_path.write_text(script, encoding="utf-8")
    rebuilt = runpy.run_path(str(script_path))["build"]()
    assert isinstance(rebuilt, DailyData)
    assert rebuilt == base


def test_render_script_and_write_inputs_reject_invalid_inputs(tmp_path):
    data = make_data("sample", {}, demo(), {"days": 1}, "prices", "1.0")
    assert isinstance(data, DailyData)
    assert code(lambda: render_script(None, {})) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: render_script(data, {"unknown": 1})) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: render_script(data, {"days": True})) == "PRODUCTION_INPUT_INVALID"
    bad = type(data)(
        data.name, data.version, data.domain, data.currency, [], [], [], None
    )
    assert code(lambda: render_script(bad, {})) == "PRODUCTION_INPUT_INVALID"
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    assert code(lambda: write_inputs(blocker, data)) == "PRODUCTION_SCOPE"
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    link.symlink_to(target)
    assert code(lambda: write_inputs(link, data)) == "PRODUCTION_SCOPE"
    project = tmp_path / "project"
    project.mkdir()
    (project / "data").mkdir()
    (project / "data/extra.txt").write_text("x", encoding="utf-8")
    assert code(lambda: write_inputs(project, data)) == "PRODUCTION_SCOPE"
    assert code(lambda: write_inputs(None, data)) == "PRODUCTION_INPUT_INVALID"
