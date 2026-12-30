"""Synthetic prior run. No research execution, external account or provider."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from factorlab import runs
from factorlab.production.collectors import (
    CollectorError, collect_source, collection_rows, get_collector, list_collectors,
    preview_collector, save_collector, runner, store,
)

RUN = "b" * 64
OWNER = "e" * 32
SPEC = dict(version=1, title="Local", description="Test", provider="Fixture", dependencies=[],
            table="quotes", columns=[dict(name="day", type="TEXT"), dict(name="v", type="REAL")],
            keys=["day"], time_column="day", expected_rows=2)
ROWS = [{"day": "2026-01-05", "v": 2.0}, {"day": "2026-01-02", "v": 1.5}]
CODE = f"def collect():\n    return {ROWS!r}\n"


@pytest.fixture
def root(tmp_path, monkeypatch):
    path = tmp_path.resolve() / "project"
    base = path / "artifacts" / "runs" / RUN
    base.mkdir(parents=True)
    (path / "factorlab.toml").write_text(
        f'protocol="factorlab.project/1"\nproject_id="{OWNER}"\nname="test"\n'
        '[source]\n[factors]\n[models]\n[strategies]\n'
    )
    receipt = dict(summary=dict(project_id=OWNER, run_id=RUN))
    raw = json.dumps(receipt).encode()
    (base / "receipt.json").write_bytes(raw)
    (base / "published").write_bytes(b"research")
    (base / "account.sqlite").write_bytes(b"private")
    (path / "artifacts/run.lock").touch()
    (path / "artifacts/current.json").write_text(json.dumps(
        dict(**receipt["summary"], runs={RUN: hashlib.sha256(raw).hexdigest()})
    ))
    monkeypatch.setattr(runs, "verify", lambda project: runs.Run(project / "artifacts/runs" / RUN, receipt))
    return path


def outcome(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except CollectorError as exc:
        return str(exc)


def folder(root, pin):
    return root / "artifacts/state" / RUN / "production/collectors" / pin


def test_isolated(root):
    script = """def collect():
    import os, sys
    return [{"pid": os.getpid(), "cwd": os.getcwd(), "isolated": sys.flags.isolated}]
"""
    spec = dict(SPEC, columns=[dict(name="pid", type="INTEGER"), dict(name="cwd", type="TEXT"),
                               dict(name="isolated", type="INTEGER")],
                keys=["pid"], time_column=None, expected_rows=1)
    with store.context(root, RUN) as ctx:
        rows = runner.execute(ctx, preview_collector(spec, script))
    assert rows and rows[0]["pid"] != os.getpid() and rows[0]["cwd"] == str(root) and rows[0]["isolated"] == 1


def test_native(root):
    spec = dict(SPEC, columns=[{"name": "true", "type": "INTEGER"}],
                keys=["true"], time_column=None, expected_rows=1)
    script = "def collect():\n    return [{True: 7}]"
    with store.context(root, RUN) as ctx:
        result = outcome(runner.execute, ctx, preview_collector(spec, script))
    assert result == "INVALID_OUTPUT"


def test_quantity(root):
    with store.context(root, RUN) as ctx:
        result = outcome(runner.execute, ctx, preview_collector(SPEC, "def collect(): return []"))
    assert result == "INCOMPLETE_OUTPUT" and isinstance(result, str) and result == outcome(
        execute_as_collection, root, "def collect(): return []")


def execute_as_collection(root, code):
    with store.context(root, RUN) as ctx:
        runner.execute(ctx, preview_collector(SPEC, code))
        return "accepted"
