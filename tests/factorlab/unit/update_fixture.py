"""Synthetic projects and wheels for framework upgrade tests."""

from __future__ import annotations

import base64
import hashlib
import io
import os
from pathlib import Path
import re
import sys
import zipfile

import factorlab
from factorlab.scaffold import create

SOURCE = Path(factorlab.__file__).resolve().parent
FULL_LOCK = (SOURCE / "starter" / "requirements.lock.in").read_bytes()


def wheel_sha(wheel: Path) -> str:
    return hashlib.sha256(wheel.read_bytes()).hexdigest()


def minimal_lock() -> bytes:
    """A hashed lock covering packages needed for a synthetic check."""
    text = FULL_LOCK.decode("utf-8").replace("\\\r\n", " ").replace("\\\n", " ")
    selected = [line.strip() for line in text.splitlines()
                if line.startswith(("packaging==", "numpy=="))]
    if len(selected) < 2:
        raise AssertionError("packaging and numpy pins missing")
    return ("\n".join(selected) + "\n").encode("ascii")


def _record_line(name: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{name},sha256={digest},{len(data)}\n"


def make_wheel(directory: Path, version: str = "0.2.0", *,
               lock_bytes: bytes | None = None,
               metadata_version: str | None = None,
               init_version: str | None = None,
               name: str | None = None,
               extra_members: dict[str, bytes] | None = None,
               omit: set[str] | None = None,
               sidecar_bytes: bytes | None = None,
               write_sidecar: bool = True,
               corrupt_payload: bool = False) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    lock = minimal_lock() if lock_bytes is None else lock_bytes
    members: dict[str, bytes] = {}
    omit = omit or set()
    for path in sorted(SOURCE.rglob("*")):
        rel = path.relative_to(SOURCE)
        if "__pycache__" in rel.parts or path.suffix in (".pyc", ".pyo") or path.name == ".DS_Store":
            continue
        if not path.is_file() or path.is_symlink():
            continue
        arc = "factorlab/" + rel.as_posix()
        data = path.read_bytes()
        if rel.as_posix() == "__init__.py":
            target = init_version or version
            updated, count = re.subn(rb'(?m)^__version__ = "[^"]*"',
                                     f'__version__ = "{target}"'.encode(), data)
            if count:
                data = updated
        elif rel.as_posix() == "starter/requirements.lock.in":
            data = lock
        members[arc] = data
    for arc in omit:
        members.pop(arc, None)
    dist = f"factorlab_framework-{metadata_version or version}.dist-info"
    metadata = (
        "Metadata-Version: 2.1\n"
        "Name: factorlab-framework\n"
        f"Version: {metadata_version or version}\n"
        "Requires-Python: >=3.11\n"
        "Provides-Extra: research\n"
        "Provides-Extra: studio\n"
        'Requires-Dist: packaging; extra == "research"\n'
        'Requires-Dist: packaging; extra == "studio"\n'
    ).encode()
    members[f"{dist}/METADATA"] = metadata
    members[f"{dist}/WHEEL"] = (
        "Wheel-Version: 1.0\nGenerator: factorlab-test\n"
        "Root-Is-Purelib: true\nTag: py3-none-any\n"
    ).encode()
    if extra_members:
        members.update(extra_members)
    record_name = f"{dist}/RECORD"
    record = "".join(_record_line(key, value) for key, value in sorted(members.items()))
    record += f"{record_name},,\n"
    members[record_name] = record.encode()
    filename = name or f"factorlab_framework-{version}-py3-none-any.whl"
    wheel = directory / filename
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for key, value in sorted(members.items()):
            archive.writestr(key, value)
    data = buffer.getvalue()
    if corrupt_payload:
        data = data[: len(data) // 2]
    wheel.write_bytes(data)
    if write_sidecar:
        pin = sidecar_bytes
        if pin is None:
            pin = f"{hashlib.sha256(data).hexdigest()}  {filename}\n".encode("ascii")
        Path(str(wheel) + ".sha256").write_bytes(pin)
    return wheel


def make_project(tmp_path: Path, *, version: str | None = None, name: str = "project") -> Path:
    version = version or factorlab.__version__
    root = tmp_path / name
    create(root, "upgrade-sample")
    local = root / ".factorlab"
    local.mkdir(exist_ok=True)
    wheel = make_wheel(local, version, lock_bytes=FULL_LOCK, write_sidecar=False)
    marker = f"{wheel_sha(wheel)}  {wheel.name}\n"
    (root / "framework-wheel.sha256").write_text(marker, encoding="ascii")
    python = root / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    return root


def snapshot(root: Path) -> dict:
    result = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            result[rel] = ("link", os.readlink(path))
        elif path.is_dir():
            result[rel] = ("dir", path.stat().st_mode & 0o7777)
        else:
            result[rel] = ("file", path.stat().st_mode & 0o7777,
                           hashlib.sha256(path.read_bytes()).hexdigest())
    return result


def outcome(root: Path, wheel: Path, offline: bool = True) -> dict:
    from factorlab import update_framework

    try:
        update_framework.upgrade(root, wheel, offline=offline)
        return {"ok": True}
    except update_framework.UpgradeError as exc:
        return {"error": exc.code}
