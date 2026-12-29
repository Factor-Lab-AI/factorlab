"""A checked project resolves declared plugin code and no ambient modules."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from factorlab.scaffold import create


@pytest.fixture
def project(tmp_path):
    path = tmp_path/"alpha"
    create(path)
    return path


def check(path):
    proc = subprocess.run([sys.executable, "-B", "-m", "factorlab", "check", "--project", str(path)],
                          capture_output=True, text=True)
    assert str(path) not in proc.stderr + proc.stdout
    assert "PRIVATE_SENTINEL" not in proc.stderr + proc.stdout
    return proc.returncode, json.loads(proc.stderr or proc.stdout)


def test_check_loads_only_explicit_project(project, tmp_path):
    (project/"factors"/"unlisted.py").write_text('raise RuntimeError("never load this")')
    code, summary = check(project)
    assert code == 0, summary
    assert summary["project"] == "alpha" and len(summary["project_id"]) == 32
    assert summary["plugins"] == {"source":["prices"],"factors":["drift"],
                                  "models":["trend_score"],"strategies":["leaders"]}
    assert len(summary["project_sha256"]) == 64 and not (project/"artifacts").exists()
    path = tmp_path/"second"
    create(path,"alpha")
    assert check(path)[1]["project_id"] != summary["project_id"]
    assert check(project/"factors") == (1, {"error":"PROJECT_NOT_FOUND"})


def test_plugin_content_and_same_name_are_project_local(project, tmp_path):
    assert check(project)[0] == 0
    from factorlab.project import load_project
    a = load_project(project)
    other = tmp_path / "other"
    create(other)
    def change(n):
        file = other/"strategies"/"leaders.py"
        orig = file.stat().st_mtime_ns
        file.write_text(file.read_text().replace('"count": 2',f'"count": {n}'))
        os.utime(file,ns=(orig,orig))
    b = load_project(other)
    change(1)
    c = load_project(other)
    assert a.rules["leaders"].params == b.rules["leaders"].params == {"count":2}
    assert c.rules["leaders"].params == {"count":1}
    assert b.project_sha256 != c.project_sha256
    assert a.project_sha256 == load_project(project).project_sha256
    assert a.source().reports is None


@pytest.mark.parametrize("file,old,new,error", [
    ("factorlab.toml","factorlab.project/1","factorlab.project/2","UNSUPPORTED_PROTOCOL"),
    ("factorlab.toml",'module = "prices"','module = "../prices"',"INVALID_REGISTRATION"),
    ("factorlab.toml",'id = "prices"','module = 1',"INVALID_CONFIG"),
    ("factorlab.toml",'id = "drift"','id = "wrong"',"PLUGIN_MISMATCH"),
    ("factorlab.toml",'version = "1.0"','version = "9.1"',"PLUGIN_MISMATCH"),
    ("factorlab.toml",'module = "regression"','module = "missing"',"PLUGIN_NOT_FOUND"),
    ("factorlab.toml",'[[models]]','[[factors]]' + '\nid="drift"\nversion="1"\nmodule="other"\n[[models]]',"DUPLICATE_PLUGIN"),
    ("factorlab.toml",'[[strategies]]','[strategies]',"INVALID_REGISTRATION"),
    ("factors/drift.py","def build()","def build(n)","PLUGIN_LOAD_FAILED"),
    ("strategies/leaders.py","def decide(visible: list[dict], params: dict)","def decide()","INVALID_PLUGIN"),
    ("configs/research.toml","horizon = 1","horizon = true","INVALID_RESEARCH"),
    ("configs/research.toml","search_start = 28","search_start = 60","INVALID_RESEARCH"),
    ("configs/research.toml","factor:drift","factor:unknown","INVALID_RESEARCH"),
    ("configs/research.toml","model:trend_score","model:unknown","INVALID_RESEARCH"),
    ("configs/replay.toml","fee_bps = 3.0","fee_bps = nan","INVALID_REPLAY"),
    ("configs/replay.toml","initial_cash = 100000.0","initial_cash = 0","INVALID_REPLAY"),
    ("configs/replay.toml","benchmark = ","unknown = ","INVALID_REPLAY"),
])
def test_reject_invalid_config(project,file,old,new,error):
    part = project / file
    assert old in part.read_text()
    part.write_text(part.read_text().replace(old,new))
    assert check(project) == (1,{"error":error})
    assert not (project/"artifacts").exists()


def test_private_failures_and_links(project,tmp_path):
    plugin = project/"models"/"regression.py"
    plugin.write_text('print("PRIVATE_SENTINEL")\nraise ValueError("PRIVATE_SENTINEL")')
    assert check(project) == (1,{"error":"PLUGIN_LOAD_FAILED"})
    external = tmp_path / "outside.py"
    plugin.rename(external)
    plugin.symlink_to(external)
    assert check(project) == (1,{"error":"UNSAFE_PROJECT_PATH"})
    folder = project/"configs"
    folder.rename(tmp_path/"external")
    folder.symlink_to(tmp_path/"external")
    assert check(project) == (1,{"error":"UNSAFE_PROJECT_PATH"})
