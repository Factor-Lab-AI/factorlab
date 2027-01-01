"""Project-wide shared runtime lock and exclusive upgrade lock without writes."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from factorlab.locks import live_business_locks, project_lock
from factorlab.scaffold import ProjectError

ROOT = Path(__file__).resolve().parents[3]

HOLDER = """
import fcntl, os, sys
path, mode = sys.argv[1], sys.argv[2]
fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
fcntl.flock(fd, fcntl.LOCK_EX if mode == "ex" else fcntl.LOCK_SH)
print("ready", flush=True)
sys.stdin.read()
"""


@contextlib.contextmanager
def hold_lock(path: Path, mode: str):
    proc = subprocess.Popen(
        [sys.executable, "-B", "-c", HOLDER, str(path), mode],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert proc.stdout.readline().strip() == "ready"
        yield proc
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


def business_result(root: Path) -> dict:
    try:
        return {"locks": live_business_locks(root)}
    except ProjectError as exc:
        return {"error": str(exc)}


def lock_result(root: Path, *, exclusive: bool, busy: str) -> dict:
    try:
        with project_lock(root, exclusive=exclusive, busy=busy):
            return {"acquired": True}
    except ProjectError as exc:
        return {"error": str(exc)}

CHILD = """
import json, sys
from factorlab.locks import project_lock
from factorlab.scaffold import ProjectError
root, exclusive, busy = sys.argv[1], sys.argv[2] == "1", sys.argv[3]
try:
    with project_lock(root, exclusive=exclusive, busy=busy):
        print(json.dumps({"acquired": True}))
except ProjectError as exc:
    print(json.dumps({"error": str(exc)}))
"""


def tree(root: Path) -> dict[str, tuple[str, str]]:
    result = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            result[relative] = ("link", os.readlink(path))
        elif path.is_dir():
            result[relative] = ("dir", "")
        else:
            result[relative] = ("file", hashlib.sha256(path.read_bytes()).hexdigest())
    return result


def child(root: Path, *, exclusive: bool, busy: str) -> dict:
    proc = subprocess.run(
        [sys.executable, "-B", "-c", CHILD, str(root), "1" if exclusive else "0", busy],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_project_lock_blocks_opposite_holder_and_writes_nothing(tmp_path):
    root = tmp_path / "project"
    (root / ".factorlab").mkdir(parents=True)
    (root / "factorlab.toml").write_text("x", encoding="utf-8")
    before = tree(root)
    report = {}
    with project_lock(root, exclusive=True):
        report["shared_while_exclusive"] = child(root, exclusive=False, busy="STUDIO_BUSY")
        report["exclusive_while_exclusive"] = child(root, exclusive=True, busy="UPGRADE_BUSY")
    with project_lock(root, exclusive=False):
        report["exclusive_while_shared"] = child(root, exclusive=True, busy="UPGRADE_BUSY")
        report["shared_while_shared"] = child(root, exclusive=False, busy="STUDIO_BUSY")
    report["unchanged"] = tree(root) == before
    assert report == {
        "shared_while_exclusive": {"error": "STUDIO_BUSY"},
        "exclusive_while_exclusive": {"error": "UPGRADE_BUSY"},
        "exclusive_while_shared": {"error": "UPGRADE_BUSY"},
        "shared_while_shared": {"acquired": True},
        "unchanged": True,
    }


def test_shared_project_lock_refuses_uncommitted_or_corrupt_journal(tmp_path):
    root = tmp_path / "project"
    (root / ".factorlab").mkdir(parents=True)
    journal = root / ".factorlab" / "upgrade-journal.json"
    report = {}
    journal.write_text('{"protocol": "factorlab.upgrade/1", "state": "switching"}', encoding="utf-8")
    report["switching_shared"] = lock_result(root, exclusive=False, busy="PROJECT_BUSY")
    report["switching_exclusive"] = lock_result(root, exclusive=True, busy="UPGRADE_BUSY")
    journal.write_text('{"protocol": "factorlab.upgrade/1", "state": "committed"}', encoding="utf-8")
    report["committed_shared"] = lock_result(root, exclusive=False, busy="PROJECT_BUSY")
    journal.write_text("{not json", encoding="utf-8")
    report["corrupt_shared"] = lock_result(root, exclusive=False, busy="PROJECT_BUSY")
    journal.unlink()
    journal.symlink_to(root / "missing")
    report["symlink_shared"] = lock_result(root, exclusive=False, busy="PROJECT_BUSY")
    assert report == {
        "switching_shared": {"error": "UPGRADE_RECOVERY_REQUIRED"},
        "switching_exclusive": {"acquired": True},
        "committed_shared": {"acquired": True},
        "corrupt_shared": {"error": "UPGRADE_RECOVERY_REQUIRED"},
        "symlink_shared": {"error": "UNSAFE_PROJECT_PATH"},
    }


def test_live_business_locks_detects_held_run_and_studio_locks(tmp_path):
    root = tmp_path / "project"
    report = {}
    report["missing_artifacts"] = business_result(root)
    artifacts = root / "artifacts"
    artifacts.mkdir(parents=True)
    run_lock = artifacts / "run.lock"
    run_lock.write_bytes(b"")
    studio = artifacts / ".studio-abc.lock"
    studio.write_bytes(b"")
    idle = artifacts / ".studio-idle.lock"
    idle.write_bytes(b"")
    report["all_idle"] = business_result(root)
    with hold_lock(run_lock, "sh"):
        report["run_shared_holder"] = business_result(root)
    with hold_lock(studio, "ex"):
        report["studio_exclusive_holder"] = business_result(root)
    link = artifacts / ".studio-link.lock"
    link.symlink_to(root / "missing")
    report["symlink_lock"] = business_result(root)
    assert report == {
        "missing_artifacts": {"locks": []},
        "all_idle": {"locks": []},
        "run_shared_holder": {"locks": ["run.lock"]},
        "studio_exclusive_holder": {"locks": [".studio-abc.lock"]},
        "symlink_lock": {"error": "UNSAFE_PROJECT_PATH"},
    }
