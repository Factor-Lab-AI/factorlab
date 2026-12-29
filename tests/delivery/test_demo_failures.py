"""Keep the previous wheel and the selected demo intact across validation failures."""

import json
import subprocess
import sys

import pytest

from scripts import demo
from .conftest import source


@pytest.mark.parametrize("fault, code", [
    ("venv", "DEMO_ENVIRONMENT_FAILED"),
    ("install", "DEMO_INSTALL_FAILED"),
    ("check", "DEMO_FIRST_RUN_FAILED"),
    ("run", "DEMO_FIRST_RUN_FAILED"),
    ("verify", "DEMO_FIRST_RUN_FAILED"),
    ("check_studio.py", "DEMO_STUDIO_CHECK_FAILED"),
    ("unittest", "DEMO_TEST_FAILED"),
    ("zero", "DEMO_TESTS_INCOMPLETE"),
    ("skipped", "DEMO_TESTS_INCOMPLETE"),
])
def test_stage_failure_is_fatal_before_switch(tmp_path, monkeypatch, wheel, fault, code):
    # Use the real installer and artifact checks, injecting failures only at the process boundary.
    root, stage = tmp_path / "checkout", tmp_path / "candidate"
    root.mkdir()
    stage.mkdir()
    source(root)
    pointer = root / "var/demo/current.json"
    pointer.parent.mkdir(parents=True)
    pointer.write_bytes(b"old")
    pin = root / "dist" / wheel.name
    pin.parent.mkdir()
    pin.write_bytes(b"old")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", "PRIVATE_MARKER")
    result = dict(run_id="demo-run", project_id="sample", framework="0.1.0", fills=28,
                  releases={kind: "ref" for kind in ("dataset", "factor", "model", "strategy", "simulation")})
    def boundary(args, env, **kwargs):
        args = list(map(str, args))
        if args[0] == "uv":
            value = "install" if "install" in args else "venv" if "venv" in args else "other"
            out = "python"
        else:
            assert env["FACTORLAB_ENABLE_MODEL_CALLS"] == "0"
            assert "PRIVATE_MARKER" not in json.dumps(env)
            value = ("unittest" if "unittest" in args else "check_studio.py"
                     if any(a.endswith("check_studio.py") for a in args) else args[-1])
            out = json.dumps(result)
        if value == fault:
            raise subprocess.CalledProcessError(1, args, stderr=b"PRIVATE_DIAGNOSTIC")
        err = b"Ran 0 tests" if fault == "zero" else b"OK (skipped=1)"
        return subprocess.CompletedProcess(args, 0, out, err)
    monkeypatch.setattr(subprocess, "run", boundary)
    with pytest.raises(SystemExit) as failure:
        demo.publish(root, stage, wheel, True, demo.source_digest(root))
    assert str(failure.value) == code
    assert pointer.read_bytes() == pin.read_bytes() == b"old"
    assert not (root / "var/demo/releases").exists()


def test_demo_lock_and_receipt_change_are_checked_before_switch(tmp_path, wheel):
    src = tmp_path / "src"
    src.mkdir()
    source(src)
    (src / "demo/requirements.lock").write_text("invalid")
    with pytest.raises(SystemExit, match="DEMO_LOCK_MISMATCH"):
        demo.validate(src, tmp_path / "project", wheel, True)


def test_unsafe_output_paths_and_foreign_wheel_names_are_rejected(tmp_path):
    with pytest.raises(SystemExit, match="DEMO_INVALID_WHEEL"):
        demo._targets(tmp_path, "../other.whl")
    (tmp_path / "dist").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(SystemExit, match="DEMO_UNSAFE_PATH"):
        with demo.locked(tmp_path):
            pytest.fail("linked output")
    (tmp_path / "dist").unlink()
    pending = tmp_path / "var/demo/pending"
    pending.parent.mkdir(parents=True)
    pending.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(SystemExit, match="DEMO_UNSAFE_PATH"):
        demo._recover(tmp_path)


def test_same_digest_keeps_verified_demo_and_rechecks_existing_install(tmp_path, wheel, monkeypatch):
    root = tmp_path / "checkout"
    root.mkdir()
    source(root)
    inputs = demo.source_digest(root)
    stage = tmp_path / "stage"
    stage.mkdir()
    record = demo._release(root, stage, wheel, True, inputs)
    active = root / "var/demo/releases" / record["release"]
    assert record["run_id"] == json.loads((active / "artifacts/current.json").read_bytes())["run_id"]
    assert not (root / "var/demo/current.json").exists()
    again = tmp_path / "second"
    again.mkdir()
    assert demo._release(root, again, wheel, True, inputs) == record
    env = demo.runtime_env(tmp_path)
    assert subprocess.run([active / ".venv/bin/python", "-I", "-B", "-m", "factorlab",
                           "verify", "--run", record["run_id"]], env=env, cwd=active,
                          capture_output=True, timeout=30).returncode == 0

    monkeypatch.setattr(demo, "__file__", str(root / "scripts/demo.py"))
    monkeypatch.setattr(sys, "argv", ["demo.py", "--release", record["release"], "--check"])
    assert demo.main() == 0
    (active / "receipt.json").write_text("broken")
    with pytest.raises(SystemExit, match="DEMO_INVALID_INSTALLATION"):
        demo.main()
    monkeypatch.setattr(sys, "argv", ["demo.py", "--port", "65536"])
    with pytest.raises(SystemExit) as rejected:
        demo.main()
    assert rejected.value.code == 2
