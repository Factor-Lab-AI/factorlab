"""Tie the runnable demo to the exact wheel produced by the standard build."""
import hashlib
import json
import os
import subprocess
from pathlib import Path

from .conftest import ROOT, build, source


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_build_selects_the_verified_project_and_keeps_it_on_repeat(tmp_path):
    root = tmp_path / "source with spaces"
    root.mkdir()
    source(root)
    before = {p.relative_to(root): digest(p) for p in (root / "demo").rglob("*") if p.is_file()}
    proc = build(root)
    proc.check_returncode()
    store = root / "var/demo"
    pointer = store / "current.json"
    assert pointer.is_file()
    result = json.loads(pointer.read_bytes())
    target = store / "releases" / result["release"]
    wheel, = (root / "dist").glob("*.whl")
    assert result["wheel_sha256"] == digest(wheel) == digest(target / ".factorlab" / wheel.name)
    assert result["studio"] == "ok" and result["fills"] == 28
    assert result["project"] == "factorlab-demo"
    assert (target / "receipt.json").read_bytes() == pointer.read_bytes()
    python = target / ".venv/bin/python"
    module = subprocess.check_output(
        [python, "-I", "-c", "import factorlab; print(factorlab.__file__)"],
        cwd=target, env={"PATH":os.defpath,"PYTHONPATH":str(ROOT)}, text=True).strip()
    assert Path(module).is_relative_to(target / ".venv")
    assert json.loads(subprocess.check_output(
        [python, "-I", "-m", "factorlab", "verify", "--run", result["run_id"]],
        cwd=target))["run_id"] == result["run_id"]

    sentinel = target / "artifacts/keep"
    sentinel.write_text("keep")
    build(root).check_returncode()
    assert json.loads(pointer.read_bytes()) == result
    assert sentinel.read_text() == "keep"
    assert len(list((store / "releases").iterdir())) == 1
    assert {p.relative_to(root):digest(p) for p in (root / "demo").rglob("*") if p.is_file()} == before

    # An actual sample edit changes the selected installation even if the wheel is identical.
    config = root / "demo/configs/research.toml"
    config.write_text(config.read_text() + "\n# new demo input\n")
    build(root).check_returncode()
    other = json.loads(pointer.read_bytes())
    assert other["release"] != result["release"]
    assert other["demo_sha256"] != result["demo_sha256"]
    assert other["wheel_sha256"] == result["wheel_sha256"]
    assert sentinel.read_text() == "keep"
    assert not (store / "releases" / other["release"] / "artifacts/keep").exists()
