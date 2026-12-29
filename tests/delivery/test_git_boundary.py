"""Protect enclosing Git worktrees and existing files, including linked checkouts."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from factorlab.scaffold import ProjectError, create
from .conftest import ROOT

SCRIPT = ROOT / "skills/factorlab-init/scripts/create.py"


def inventory(root):
    return {p.relative_to(root): (p.stat().st_ino, p.stat().st_mtime_ns,
                                  hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None)
            for p in root.rglob("*")}


def git(path, *args):
    return subprocess.check_output(["git", "--no-optional-locks", "-C", path, *args],
                                   text=True, stderr=subprocess.PIPE)


@pytest.mark.parametrize("linked", [False, True])
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("port", ["cli", "skill"])
def test_no_nested_repository_even_below_linked_worktree(tmp_path, wheel, linked, existing, port):
    parent = tmp_path / "parent"
    parent.mkdir()
    git(parent, "init", "-b", "main", "--template=")
    root = parent
    if linked:
        root = tmp_path / "other"
        git(parent, "worktree", "add", "--orphan", "-b", "experiment", root)
        assert (root / ".git").is_file()
    folder = root / "research"
    folder.mkdir()
    (folder / ".keep").write_text("owned")
    target = folder / "new"
    if existing:
        target.mkdir()
    command = ([sys.executable, "-B", "-m", "factorlab", "init", target] if port == "cli"
               else [sys.executable, "-I", SCRIPT, target, "--offline", "--wheel", wheel])
    before = inventory(tmp_path)
    status = git(root, "status", "--porcelain", "--untracked-files=all")
    for _ in range(2):
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=90)
        assert proc.returncode == 1 and not proc.stdout
        assert json.loads(proc.stderr) == {"error": "TARGET_IN_GIT"}
        assert git(root, "status", "--porcelain", "--untracked-files=all") == status
        assert inventory(tmp_path) == before


def test_parent_becoming_a_worktree_during_preparation_prevents_publish(tmp_path):
    target = tmp_path / "new"

    def changing(stage):
        git(tmp_path, "init", "-b", "main", "--template=")
        return {}

    with pytest.raises(ProjectError, match="TARGET_IN_GIT"):
        create(target, prepare=changing)
    assert [p.name for p in tmp_path.iterdir()] == [".git"]
    assert not git(tmp_path, "status", "--porcelain")


def test_broken_archive_cannot_import_the_callers_installed_package(tmp_path, wheel):
    archive = tmp_path / wheel.name
    archive.write_bytes(b"wrong archive")
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".whl.sha256").write_text(f"{checksum}  {wheel.name}\n")
    target = tmp_path / "new"
    tree = inventory(tmp_path)
    env = dict(os.environ, PATH="")
    proc = subprocess.run([sys.executable, "-I", SCRIPT, target, "--offline", "--wheel", archive],
                          env=env, capture_output=True, text=True)
    assert proc.returncode == 1 and json.loads(proc.stderr) == {"error": "WHEEL_UNVERIFIED"}
    assert inventory(tmp_path) == tree


@pytest.mark.parametrize("existing", [False, True])
def test_studio_failure_in_a_detached_skill_leaves_no_project(tmp_path, existing, wheel):
    # Run the real dependency installer, research, verify and the final probe subprocess.
    import shutil

    skill = tmp_path / "detached"
    shutil.copytree(SCRIPT.parent, skill)
    (skill / "check_studio.py").write_text("raise SystemExit('PRIVATE_SENTINEL')\n")
    target = tmp_path / "account"
    if existing:
        target.mkdir()
    sentinel = tmp_path / ".keep"
    sentinel.write_text("first")
    before = inventory(tmp_path)
    proc = subprocess.run([sys.executable, "-I", skill / "create.py", target, "--offline", "--wheel", wheel],
                          cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 1 and not proc.stdout
    assert json.loads(proc.stderr) == {"error": "STUDIO_CHECK_FAILED"}
    assert inventory(tmp_path) == before
