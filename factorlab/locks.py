"""Project-level coordination between framework upgrades and runtime writers."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import stat
from collections.abc import Iterator
from pathlib import Path

from .scaffold import ProjectError

JOURNAL_RELATIVE = Path(".factorlab") / "upgrade-journal.json"


def upgrade_journal_path(root: Path) -> Path:
    return Path(root) / JOURNAL_RELATIVE


def _guard_shared(path: Path, error: type[Exception]) -> None:
    folder = path / ".factorlab"
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise error("UNSAFE_PROJECT_PATH")
    journal = folder / JOURNAL_RELATIVE.name
    if journal.is_symlink():
        raise error("UNSAFE_PROJECT_PATH")
    if not journal.exists():
        return
    try:
        data = json.loads(journal.read_bytes())
    except (OSError, ValueError):
        raise error("UPGRADE_RECOVERY_REQUIRED") from None
    if not isinstance(data, dict) or data.get("state") != "committed":
        raise error("UPGRADE_RECOVERY_REQUIRED")


@contextlib.contextmanager
def project_lock(root: Path, *, exclusive: bool = False, busy: str = "PROJECT_BUSY",
                 error: type[Exception] = ProjectError) -> Iterator[None]:
    """Acquire a non-blocking project-wide lock without writing project files."""
    path = Path(root).expanduser().absolute()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise error("UNSAFE_PROJECT_PATH") from None
    try:
        operation = (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB
        try:
            fcntl.flock(fd, operation)
        except BlockingIOError:
            raise error(busy) from None
        try:
            if not exclusive:
                _guard_shared(path, error)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def live_business_locks(root: Path) -> list[str]:
    """Return the names of business lock files currently held or unsafe."""
    artifacts = Path(root).expanduser().absolute() / "artifacts"
    if artifacts.is_symlink():
        raise ProjectError("UNSAFE_PROJECT_PATH")
    if not artifacts.exists():
        return []
    if not artifacts.is_dir():
        raise ProjectError("UNSAFE_PROJECT_PATH")
    busy = []
    for entry in sorted(artifacts.iterdir()):
        if entry.name != "run.lock" and not (
                entry.name.startswith(".studio-") and entry.name.endswith(".lock")):
            continue
        if entry.is_symlink():
            raise ProjectError("UNSAFE_PROJECT_PATH")
        try:
            fd = os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            continue
        except OSError:
            raise ProjectError("UNSAFE_PROJECT_PATH") from None
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ProjectError("UNSAFE_PROJECT_PATH")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                busy.append(entry.name)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    return sorted(busy)
