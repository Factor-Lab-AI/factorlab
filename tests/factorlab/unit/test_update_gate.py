"""Project completeness, binding and live business lock gates leave zero changes."""

from __future__ import annotations

import fcntl
import shutil
from pathlib import Path

from tests.factorlab.unit.update_fixture import make_project, make_wheel, outcome, snapshot
from factorlab.locks import project_lock


def test_project_and_lock_gate_failures_leave_the_project_unchanged(tmp_path):
    wheel = make_wheel(tmp_path / "new", "0.2.0")
    cases = {}
    unchanged = {}

    def check(label, mutate):
        root = make_project(tmp_path, name=label)
        cleanup = mutate(root)
        before = snapshot(root)
        try:
            cases[label] = outcome(root, wheel)
            unchanged[label] = snapshot(root) == before
        finally:
            cleanup()

    def held(name, mode=fcntl.LOCK_EX):
        def mutate(root):
            folder = root / "artifacts"
            folder.mkdir(exist_ok=True)
            path = folder / name
            path.write_bytes(b"")
            stream = path.open("rb")
            fcntl.flock(stream.fileno(), mode | fcntl.LOCK_NB)
            return stream.close
        return mutate

    def remove(name):
        def mutate(root):
            (root / name).unlink()
            return lambda: None
        return mutate

    def remove_dir(name):
        def mutate(root):
            shutil.rmtree(root / name)
            return lambda: None
        return mutate

    check("missing_toml", remove("factorlab.toml"))
    check("missing_pyproject", remove("pyproject.toml"))
    check("missing_lock", remove("requirements.lock"))
    check("missing_marker", remove("framework-wheel.sha256"))
    check("missing_factorlab", remove_dir(".factorlab"))
    check("missing_python", remove(".venv/bin/python"))

    def broken_python(root):
        python = root / ".venv/bin/python"
        python.unlink()
        python.symlink_to(root / "missing-python")
        return lambda: None

    check("broken_python", broken_python)

    def symlink_factorlab(root):
        local = root / ".factorlab"
        moved = root / ".factorlab-real"
        local.rename(moved)
        local.symlink_to(moved, target_is_directory=True)
        return lambda: None

    check("symlink_factorlab", symlink_factorlab)

    def symlink_venv(root):
        venv = root / ".venv"
        moved = root / ".venv-real"
        venv.rename(moved)
        venv.symlink_to(moved, target_is_directory=True)
        return lambda: None

    check("symlink_venv", symlink_venv)

    def wrong_pin(root):
        path = root / "pyproject.toml"
        path.write_text(path.read_text().replace("==0.1.0", "==9.9.9"))
        return lambda: None

    check("wrong_pin", wrong_pin)

    def wrong_marker(root):
        (root / "framework-wheel.sha256").write_text("0" * 64 + "  x.whl\n", encoding="ascii")
        return lambda: None

    check("wrong_marker", wrong_marker)

    def tampered_wheel(root):
        wheel_path, = (root / ".factorlab").glob("*.whl")
        wheel_path.write_bytes(wheel_path.read_bytes() + b"tamper")
        return lambda: None

    check("tampered_wheel", tampered_wheel)

    def artifacts_symlink(root):
        outside = tmp_path / "outside-artifacts"
        outside.mkdir(exist_ok=True)
        (root / "artifacts").symlink_to(outside, target_is_directory=True)
        return lambda: None

    check("artifacts_symlink", artifacts_symlink)
    check("live_run_lock", held("run.lock"))
    check("live_studio_lock", held(".studio-run.lock"))

    root = make_project(tmp_path, name="busy_upgrade")
    before = snapshot(root)
    with project_lock(root, exclusive=True):
        cases["busy_upgrade"] = outcome(root, wheel)
        unchanged["busy_upgrade"] = snapshot(root) == before
    assert (cases, all(unchanged.values())) == ({
        "missing_toml": {"error": "PROJECT_INCOMPLETE"},
        "missing_pyproject": {"error": "PROJECT_INCOMPLETE"},
        "missing_lock": {"error": "PROJECT_INCOMPLETE"},
        "missing_marker": {"error": "PROJECT_INCOMPLETE"},
        "missing_factorlab": {"error": "PROJECT_INCOMPLETE"},
        "missing_python": {"error": "PROJECT_INCOMPLETE"},
        "broken_python": {"error": "PROJECT_INCOMPLETE"},
        "symlink_factorlab": {"error": "UNSAFE_PROJECT_PATH"},
        "symlink_venv": {"error": "UNSAFE_PROJECT_PATH"},
        "wrong_pin": {"error": "FRAMEWORK_MISMATCH"},
        "wrong_marker": {"error": "WHEEL_MISMATCH"},
        "tampered_wheel": {"error": "WHEEL_MISMATCH"},
        "artifacts_symlink": {"error": "UNSAFE_PROJECT_PATH"},
        "live_run_lock": {"error": "UPGRADE_BUSY"},
        "live_studio_lock": {"error": "UPGRADE_BUSY"},
        "busy_upgrade": {"error": "UPGRADE_BUSY"},
    }, True)
