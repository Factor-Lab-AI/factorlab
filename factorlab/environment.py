"""Bind a business run to its active dependency pins and framework contents."""

from __future__ import annotations

import hashlib
from importlib import metadata
from pathlib import Path
import re
import sys

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from .scaffold import ProjectError

_PACKAGE = Path(__file__).resolve().parent


def _pins(lock: bytes) -> dict[str, str]:
    """Accept hashed, exact requirements with PEP 508 environment markers."""
    pins = {}
    try:
        for raw in re.sub(r"\\\r?\n", " ", lock.decode("utf-8")).splitlines():
            line = raw.partition("#")[0].strip()
            if not line:
                continue
            spec, *hashes = re.split(r"\s+--hash=", line)
            req = Requirement(spec)
            pin, = req.specifier
            if (pin.operator != "==" or "*" in pin.version or not hashes
                    or any(not re.fullmatch("sha256:[0-9a-f]{64}", h.strip()) for h in hashes)):
                raise ValueError
            if req.marker and not req.marker.evaluate():
                continue
            name = canonicalize_name(req.name)
            if name in pins:
                raise ValueError
            pins[name] = pin.version
    except ValueError:
        raise ProjectError("INVALID_LOCK") from None
    return pins


def _framework() -> str:
    """Hash the installed payload, independent of its path and bytecode caches."""
    result = hashlib.sha256()
    for path in sorted(_PACKAGE.rglob("*")):
        rel = path.relative_to(_PACKAGE)
        if "__pycache__" in rel.parts or path.name == ".DS_Store" or path.suffix in (".pyc", ".pyo"):
            continue
        if path.is_symlink():
            raise ProjectError("FRAMEWORK_MISMATCH")
        if path.is_file():
            result.update(rel.as_posix().encode() + b"\0")
            result.update(hashlib.sha256(path.read_bytes()).digest())
    return result.hexdigest()


def _installed(names: dict[str, str]) -> dict[str, str]:
    try:
        return {name: metadata.version(name) for name in names}
    except metadata.PackageNotFoundError:
        raise ProjectError("DEPENDENCY_MISSING") from None


def _python() -> str:
    return f"{sys.implementation.name}-{sys.version.split()[0]}"


def bind(lock: bytes) -> dict:
    pins = _pins(lock)
    if not _pins((_PACKAGE / "starter/requirements.lock.in").read_bytes()).keys() <= pins.keys():
        raise ProjectError("INVALID_LOCK")
    installed = _installed(pins)
    if installed != pins:
        raise ProjectError("DEPENDENCY_MISMATCH")
    return dict(framework_sha256=_framework(), python=_python(), packages=installed)


def check(binding: dict) -> None:
    """Use the receipt's own pins even when the current business lock has changed."""
    if _framework() != binding["framework_sha256"]:
        raise ProjectError("FRAMEWORK_MISMATCH")
    pins = binding["packages"]
    if binding["python"] != _python() or _installed(pins) != pins:
        raise ProjectError("DEPENDENCY_MISMATCH")
