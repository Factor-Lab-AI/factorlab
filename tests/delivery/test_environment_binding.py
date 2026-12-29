"""Check actual installed contents and versions, including after a change of project code."""
from contextlib import contextmanager
import json
import re
import subprocess
import sys

import pytest

from factorlab.project import load_project
from factorlab.scaffold import ProjectError, create
from .conftest import ROOT


def cli(python, root, *args, failure=None):
    result = subprocess.run([python, "-I", "-B", "-m", "factorlab", *args],
                            cwd=root, capture_output=True, text=True, timeout=90)
    if failure:
        assert result.returncode == 1 and not result.stdout
        assert json.loads(result.stderr) == {"error": failure}
    else:
        assert result.returncode == 0 and not result.stderr, result.stderr
        return json.loads(result.stdout)


@contextmanager
def replaced(path, data):
    # uv may link its cache. Only replace files in our private installation.
    before = path.read_bytes()
    path.unlink()
    try:
        path.write_bytes(data)
        yield
    finally:
        path.unlink(missing_ok=True)
        path.write_bytes(before)


@pytest.fixture(scope="module")
def installed(tmp_path_factory, wheel):
    parent = tmp_path_factory.mktemp("pinned")
    target = parent / "lab"
    proc = subprocess.run([sys.executable, "-I", ROOT / "skills/factorlab-init/scripts/create.py",
                           target, "--offline", "--wheel", wheel], capture_output=True, text=True,
                          cwd=parent, timeout=120)
    assert proc.returncode == 0, proc.stderr
    py = target / ".venv/bin/python"
    site, = (target / ".venv/lib").glob("python*/site-packages")
    return target, py, site, json.loads(proc.stdout)["run_id"]


def test_actual_installed_version_must_match_pins_for_new_and_historical_runs(installed):
    root, py, site, first = installed
    meta, = site.glob("click-*.dist-info/METADATA")
    index = root / "artifacts/current.json"
    saved = index.read_bytes()
    drift = re.sub(b"(?m)^Version: .+$", b"Version: 0.0.1", meta.read_bytes())
    assert drift != meta.read_bytes()
    with replaced(meta, drift):
        cli(py, root, "verify", "--run", first, failure="DEPENDENCY_MISMATCH")
        cli(py, root, "check", failure="DEPENDENCY_MISMATCH")
        cli(py, root, "run", failure="DEPENDENCY_MISMATCH")
        assert index.read_bytes() == saved
    assert cli(py, root, "verify")["run_id"] == first


def test_verification_uses_the_actual_framework_build_even_if_its_version_is_unchanged(installed):
    root, py, site, first = installed
    member = site / "factorlab/starter/README.md.in"
    with replaced(member, member.read_bytes() + b"revision"):
        cli(py, root, "verify", "--run", first, failure="FRAMEWORK_MISMATCH")
        cli(py, root, "run", failure="WHEEL_MISMATCH")
    assert cli(py, root, "verify")["run_id"] == first


def test_base_init_changes_identity_when_rebuilt_in_place(installed, tmp_path):
    _, py, site, _ = installed
    cli(py, tmp_path, "init", "own")
    root = tmp_path / "own"
    one = cli(py, root, "run")
    member = site / "factorlab/starter/README.md.in"
    with replaced(member, member.read_bytes() + b"second build"):
        two = cli(py, root, "run")
        assert two["run_id"] != one["run_id"]
        cli(py, root, "verify", "--run", one["run_id"], failure="FRAMEWORK_MISMATCH")
    assert cli(py, root, "verify", "--run", one["run_id"]) == one
    assert cli(py, root, "run") == one


def test_historical_verification_ignores_todays_business_edits(installed):
    root, py, _, first = installed
    with (replaced(root / "configs/replay.toml", b"changed"),
          replaced(root / "factors/drift.py", b"raise RuntimeError('business')"),
          replaced(root / "requirements.lock", b"incomplete")):
        assert cli(py, root, "verify", "--run", first)["run_id"] == first
    receipt = json.loads((root / "artifacts/runs" / first / "receipt.json").read_bytes())
    assert "environment" in receipt
    assert len(receipt["environment"]["framework_sha256"]) == 64
    assert {"numpy", "pyarrow", "fastapi", "uvicorn", "click"} <= receipt["environment"]["packages"].keys()
    assert str(root) not in json.dumps(receipt["environment"])


@pytest.mark.parametrize("change, code", [
    ("pin", "DEPENDENCY_MISMATCH"), ("missing", "INVALID_LOCK"), ("invalid", "INVALID_LOCK"),
    ("duplicate", "INVALID_LOCK"), ("range", "INVALID_LOCK"), ("unhashed", "INVALID_LOCK"),
])
def test_reject_lock_drift_before_importing_business_code(tmp_path, change, code):
    root = tmp_path / "project"
    create(root)
    lock = root / "requirements.lock"
    content = lock.read_text()
    line = content[content.index("click=="):content.index("exchange-calendars==")]
    assert " --hash=sha256:" in line
    if change == "pin":
        new = re.sub(r"click==[\d.]+", "click==0.0.1", content)
    elif change == "missing":
        new = content.replace(line, "")
    elif change == "range":
        new = content.replace("click==", "click>=")
    elif change == "duplicate":
        new = content + line
    elif change == "unhashed":
        new = content.replace(line, line.split()[0] + "\n")
    else:
        new = "not a version pin"
    assert content != new
    lock.write_text(new)
    (root / "production/prices.py").write_text("raise RuntimeError('must not reach plugin')\n")
    with pytest.raises(ProjectError, match=f"^{code}$"):
        load_project(root)
    assert not (root / "artifacts").exists()


def test_running_environment_cannot_change_after_load(tmp_path, monkeypatch):
    from factorlab import environment, runs

    root = tmp_path / "loaded"
    create(root)
    project = load_project(root)
    actual = environment.metadata.version

    def missing(name):
        if name == "click":
            raise environment.metadata.PackageNotFoundError(name)
        return actual(name)

    with monkeypatch.context() as mp:
        mp.setattr(environment.metadata, "version", missing)
        with pytest.raises(ProjectError, match="DEPENDENCY_MISSING"):
            runs.execute(project)
    monkeypatch.setattr(environment, "_python", lambda: "different")
    with pytest.raises(ProjectError, match="DEPENDENCY_MISMATCH"):
        runs.execute(project)
    assert not (root / "artifacts").exists()


def test_package_hash_ignores_bytecode_and_fails_closed_on_links(tmp_path, monkeypatch):
    from factorlab import environment

    monkeypatch.setattr(environment, "_PACKAGE", tmp_path)
    member = tmp_path / "active.py"
    member.write_bytes(b"version 1")
    before = environment._framework()
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__/cached.pyc").write_bytes(b"not source")
    assert environment._framework() == before
    member.write_bytes(b"version 2")
    assert environment._framework() != before
    (tmp_path / "other.py").symlink_to(member)
    with pytest.raises(ProjectError, match="FRAMEWORK_MISMATCH"):
        environment._framework()
