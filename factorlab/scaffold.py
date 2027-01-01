"""Publish an initialized business repository only after local checks succeed."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path

from . import __version__

_FILES = (
    "factorlab.toml", "pyproject.toml", "requirements.lock", "README.md", "AGENTS.md",
    "gitignore", "production/prices.py", "factors/drift.py", "models/regression.py",
    "strategies/leaders.py", "configs/research.toml", "configs/replay.toml",
    "tests/test_project.py", "start.sh", "update-framework.sh",
)


class ProjectError(ValueError):
    """Only framework-defined errors cross the CLI boundary."""


def _empty(target: Path) -> None:
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ProjectError("INVALID_TARGET")
    if target.exists() and any(target.iterdir()):
        raise ProjectError("TARGET_NOT_EMPTY")
    # Linked worktrees use a .git file. Recheck after preparation as well.
    for parent in target.parents:
        marker = parent / ".git"
        if (marker.exists() or marker.is_symlink()
                or ((parent / "HEAD").is_file() and (parent / "objects").is_dir()
                    and (parent / "refs").is_dir())):
            raise ProjectError("TARGET_IN_GIT")


def _render(stage: Path, name: str) -> None:
    root = files("factorlab").joinpath("starter")
    identity = uuid.uuid4().hex
    for item in _FILES:
        path = stage / (".gitignore" if item == "gitignore" else item)
        path.parent.mkdir(exist_ok=True, parents=True)
        content = root.joinpath(*(item + ".in").split("/")).read_text(encoding="utf-8")
        path.write_text(content.replace("@NAME@", name).replace("@VERSION@", __version__).replace("@ID@", identity), encoding="utf-8")
        if item in ("start.sh", "update-framework.sh"):
            path.chmod(0o755)


def _git(stage: Path) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        subprocess.run(["git", "init", "-q", "-b", "main", "--template="],
                       cwd=stage, check=True, env=env, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        raise ProjectError("GIT_INIT_FAILED") from None


def create(target: Path, name: str | None = None, *,
           prepare: Callable[[Path], dict] | None = None) -> dict:
    """Build beside the destination, then atomically replace an empty directory."""
    target = target.expanduser().absolute()
    # Darwin exposes the system temporary directories as root-owned aliases.
    aliases = {Path("/tmp"), Path("/var")} if sys.platform == "darwin" else set()
    if any(p not in aliases and p.is_symlink() for p in target.parents):
        raise ProjectError("INVALID_TARGET")
    _empty(target)
    if not target.parent.is_dir() or target.name in ("", ".", ".."):
        raise ProjectError("INVALID_TARGET")
    if name is None:
        name = re.sub(r"[^a-z0-9]+", "-", target.name.lower()).strip("-") or "research"
    if not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9_-]{0,62}[a-zA-Z0-9])?", name):
        raise ProjectError("INVALID_PROJECT_NAME")
    lock = target.parent / (".factorlab-init-" + target.name)
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError:
        raise ProjectError("TARGET_BUSY") from None
    try:
        _empty(target)
        with tempfile.TemporaryDirectory(prefix=".factorlab-tmp-", dir=target.parent) as tmp:
            stage = Path(tmp)
            _render(stage, name)
            _git(stage)
            result = prepare(stage) if prepare else {}
            _empty(target)
            stage.rename(target)
            return {"project": name, "framework": __version__, **result}
    finally:
        lock.rmdir()
