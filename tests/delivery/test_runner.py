"""Exercise release tooling in-process as well as through the standalone CLI tests."""
import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest

from factorlab import __main__ as cli
from factorlab.project import load_project
from factorlab.scaffold import ProjectError, create
from .conftest import ROOT, source


def module(location):
    spec = importlib.util.spec_from_file_location(location.stem, location)
    util = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(util)
    return util


BUILD = ROOT / "scripts/build.py"
SCRIPT = ROOT / "skills/factorlab-init/scripts/create.py"


def test_rebuilding_from_a_fresh_source_copy_produces_the_same_members(tmp_path, wheel):
    source(tmp_path)
    tool = module(BUILD)
    tool.ROOT, tool.UI = tmp_path, tmp_path / "frontend"
    other = tool.build(offline=True)
    assert other.name == wheel.name
    with ZipFile(wheel) as a, ZipFile(other) as b:
        assert set(a.namelist()) == set(b.namelist())
        for path in a.namelist():
            assert a.read(path) == b.read(path), path
    assert other.with_suffix(".whl.sha256").read_text().split() == [
        hashlib.sha256(other.read_bytes()).hexdigest(), other.name]


@pytest.mark.parametrize("bad", ["LOCK_MISMATCH", "PNPM_VERSION_MISMATCH"])
def test_no_publication_when_release_toolchain_drifts(tmp_path, monkeypatch, bad):
    source(tmp_path)
    tool = module(BUILD)
    tool.ROOT, tool.UI = tmp_path, tmp_path / "frontend"
    if bad == "LOCK_MISMATCH":
        (tmp_path / "factorlab/starter/requirements.lock.in").write_bytes(b"unlocked")
    else:
        output = subprocess.check_output

        def version(args, **kwargs):
            return "1.0.0\n" if "--version" in args else output(args, **kwargs)
        monkeypatch.setattr(subprocess, "check_output", version)
    with pytest.raises(SystemExit, match=bad):
        tool.build(offline=True)
    assert not (tmp_path / "dist").exists()


def invoke(monkeypatch, capsys, *args):
    with monkeypatch.context() as mp:
        mp.setattr(sys, "path", list(sys.path))
        mp.setattr(sys, "argv", [str(SCRIPT), *map(str, args)])
        with pytest.raises(SystemExit) as done:
            runpy.run_path(str(SCRIPT), run_name="__main__")
    out = capsys.readouterr()
    assert str(args[0]) not in out.out + out.err
    return done.value.code, json.loads(out.err if done.value.code else out.out)


def test_check_distribution_and_restore_verified_installation(tmp_path, wheel, monkeypatch, capsys):
    target = tmp_path / "work"
    args = [target, "--wheel", wheel, "--offline"]
    code, result = invoke(monkeypatch, capsys, *args)
    assert code == 0 and result["studio"] == "ok"
    assert invoke(monkeypatch, capsys, *args) == (1, {"error": "TARGET_NOT_EMPTY"})
    # The same logical version alone cannot stand in for the pinned, installed build.
    cli_path = target / ".venv/bin/factorlab"
    module_path, = (target / ".venv/lib").glob("*/site-packages/factorlab/starter/README.md.in")
    saved = module_path.read_bytes()
    module_path.unlink()  # uv may hard-link cached files
    module_path.write_bytes(b"altered")
    proc = subprocess.run([cli_path, "check"], cwd=target, capture_output=True, text=True)
    assert proc.returncode == 1 and json.loads(proc.stderr) == {"error": "WHEEL_MISMATCH"}
    module_path.write_bytes(saved)
    assert subprocess.run([cli_path, "check"], cwd=target, capture_output=True).returncode == 0


def test_bad_input_and_environment_return_only_stable_errors(tmp_path, wheel, monkeypatch, capsys):
    target = tmp_path / "work"
    args = [target, "--wheel"]
    fake = tmp_path / wheel.name
    assert invoke(monkeypatch, capsys, *args, fake) == (1, {"error": "WHEEL_UNVERIFIED"})
    assert invoke(monkeypatch, capsys, *args, tmp_path / "foreign.whl") == (
        1, {"error": "WHEEL_VERSION_MISMATCH"})
    fake.write_bytes(b"bad")
    shutil.copyfile(str(wheel) + ".sha256", str(fake) + ".sha256")
    assert invoke(monkeypatch, capsys, *args, fake) == (1, {"error": "WHEEL_UNVERIFIED"})
    assert invoke(monkeypatch, capsys, *args, wheel, "--extra") == (2, {"error": "INVALID_ARGUMENT"})
    monkeypatch.setenv("PATH", "")
    assert invoke(monkeypatch, capsys, *args, wheel) == (1, {"error": "GIT_INIT_FAILED"})
    tool = module(SCRIPT)
    stage = tmp_path / "stage"
    stage.mkdir()
    with pytest.raises(tool.Failure, match="ENVIRONMENT_FAILED"):
        tool.prepare(stage, wheel, "0" * 64, True)
    assert not target.exists()


def test_cli_failure_and_stream_contract(tmp_path, capsys, monkeypatch):
    root = tmp_path / "user"
    with pytest.raises(SystemExit) as rc:
        cli.main(["typo", "PRIVATE_SENTINEL"])
    assert rc.value.code == 2 and json.loads(capsys.readouterr().err) == {"error": "INVALID_ARGUMENT"}
    assert cli.main(["check", "--project", str(root)]) == 1
    assert json.loads(capsys.readouterr().err) == {"error": "PROJECT_NOT_FOUND"}
    assert cli.main(["init", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["project"] == "user"
    assert cli.main(["check", "--project", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["project_sha256"] == load_project(root).project_sha256
    for exc, kind in ((OSError, "PROJECT_IO_ERROR"), (ImportError, "DEPENDENCY_MISSING"),
                      (ValueError, "PROJECT_FAILED")):
        def broken(*args):
            raise exc("PRIVATE_SENTINEL")
        monkeypatch.setattr(cli, "_dispatch", broken)
        assert cli.main(["verify"]) == 1
        assert json.loads(capsys.readouterr().err) == {"error": kind}


@pytest.mark.parametrize("case, code", [
    ("external", "INVALID_TARGET"), ("missing", "INVALID_TARGET"), ("locked", "TARGET_BUSY"),
    ("name", "INVALID_PROJECT_NAME"), ("race", "TARGET_NOT_EMPTY"),
])
def test_late_create_conflicts_preserve_foreign_files(tmp_path, case, code):
    root = tmp_path / "repo"
    if case == "external":
        root.symlink_to(tmp_path)
    if case == "missing":
        root = tmp_path / "missing" / "repo"
    if case == "locked":
        (tmp_path / ".factorlab-init-repo").mkdir()

    def collide(stage):
        root.mkdir()
        (root / "note").write_text("preserve")
        return {}
    with pytest.raises(ProjectError, match=code):
        create(root, "bad name" if case == "name" else None, prepare=collide)
    if case == "race":
        assert (root / "note").read_text() == "preserve" and not (root / ".git").exists()
