"""An optional business-code draft for additions, registration changes and parameter edits.

Keep the original modules at their paths. Only a checked draft may add modules or
replace the three project configuration files. Never modify a run or its pointer.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import tempfile
import tomllib

from verify_project import Failure, require


GROUPS = ("production", "factors", "models", "strategies")
CONFIG = ("configs/research.toml", "configs/replay.toml", "factorlab.toml")


def _file(path: Path, code: str) -> bytes:
    require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1, code, "draft")
    return path.read_bytes()


def _directory(path: Path, code: str) -> None:
    require(not path.is_symlink() and path.is_dir(), code, "draft")


def _inventory(root: Path, code: str, *, draft: bool = False) -> dict[str, bytes]:
    _directory(root, code)
    _directory(root / "configs", code)
    files = {name: _file(root / name, code) for name in CONFIG}
    if draft:
        require({p.name for p in root.iterdir()} == {*GROUPS, "configs", "factorlab.toml"}, code, "draft")
        require({p.name for p in (root / "configs").iterdir()} == {"replay.toml", "research.toml"}, code, "draft")
    for group in GROUPS:
        folder = root / group
        _directory(folder, code)
        for path in sorted(folder.iterdir()):
            if draft:
                require(bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}\.py", path.name)), code, "draft")
            elif path.suffix.lower() != ".py":
                continue
            files[f"{group}/{path.name}"] = _file(path, code)
    require(len({name.casefold() for name in files}) == len(files), code, "draft")
    return files


def _digests(files: dict[str, bytes]) -> dict[str, str]:
    return {name: sha256(content).hexdigest() for name, content in files.items()}


def _registration(files: dict[str, bytes]) -> tuple[tuple[str, ...], dict[str, str]]:
    doc = tomllib.loads(files["factorlab.toml"].decode("utf-8"))
    identity = tuple(doc[k] for k in ("project_id", "name", "protocol"))
    entries = {"production": [doc["source"]], **{key: doc[key] for key in GROUPS[1:]}}
    modules = {f"{group}/{plugin['module']}.py": plugin["id"]
               for group, items in entries.items() for plugin in items}
    return identity, modules


def begin(root: Path, evidence: Path) -> dict[str, str]:
    """Save private originals, then prepare only the editable configuration and empty plugin directories."""
    files = _inventory(root, "UNSAFE_DRAFT")
    for kind in ("originals", "draft"):
        folder = evidence / kind
        folder.mkdir(mode=0o700)
        for group in (*GROUPS, "configs"):
            (folder / group).mkdir()
        for name, data in files.items():
            if kind == "originals" or name in CONFIG:
                with (folder / name).open("xb") as stream:
                    stream.write(data)
    return _digests(files)


def _write(path: Path, value: bytes, prior: bytes | None) -> None:
    """Use an exclusive link for additions. Compare existing configuration again just before replacing it."""
    _directory(path.parent, "SOURCE_CHANGED")
    handle = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        if prior is None:
            os.link(temp, path)
        else:
            require(_file(path, "SOURCE_CHANGED") == prior, "SOURCE_CHANGED", "draft")
            temp.chmod(path.stat().st_mode & 0o777)
            os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


@dataclass
class Draft:
    root: Path
    evidence: Path
    before: dict[str, bytes]
    candidate: dict[str, bytes]

    @classmethod
    def load(cls, root: Path, evidence: Path, expected: dict[str, str]) -> Draft:
        before = _inventory(evidence / "originals", "EVIDENCE_CHANGED")
        require(_digests(before) == expected, "EVIDENCE_CHANGED", "draft")
        candidate = _inventory(evidence / "draft", "UNSAFE_DRAFT", draft=True)
        require(_inventory(root, "UNSAFE_DRAFT") == before, "SOURCE_CHANGED", "draft")
        identity, previous = _registration(before)
        changed_identity, selected = _registration(candidate)
        require(identity == changed_identity, "PROJECT_CHANGED", "draft")
        protected = {name.casefold() for name in before}
        for name in candidate.keys() - set(CONFIG):
            require(name.casefold() not in protected, "SOURCE_CONFLICT", "draft")
            require(name in selected, "UNREGISTERED_DRAFT", "draft")
        for name, plugin in selected.items():
            if name.casefold() in protected:
                require(previous.get(name) == plugin, "SOURCE_CONFLICT", "draft")
            else:
                require(name in candidate, "DRAFT_MODULE_MISSING", "draft")
        return cls(root, evidence, before, candidate)

    def stage(self, destination: Path) -> None:
        """Overlay only validated files on the disposable test project."""
        for name, data in self.candidate.items():
            with (destination / name).open("wb" if name in CONFIG else "xb") as stream:
                stream.write(data)

    def install(self, tested: Path) -> list[str]:
        """Apply after Studio and the full business suite, with registration last."""
        require(_inventory(self.evidence / "draft", "UNSAFE_DRAFT", draft=True) == self.candidate,
                "DRAFT_CHANGED", "draft")
        planned = {**self.before, **self.candidate}
        require(_inventory(tested, "UNSAFE_DRAFT") == planned, "DRAFT_CHANGED", "draft")
        require(_inventory(self.root, "UNSAFE_DRAFT") == self.before, "SOURCE_CHANGED", "draft")
        additions = sorted(self.candidate.keys() - set(CONFIG))
        changed = additions + [k for k in CONFIG if self.candidate[k] != self.before[k]]
        applied = []
        try:
            for name in changed:
                _write(self.root / name, self.candidate[name], self.before.get(name))
                applied.append(name)
            require(_inventory(self.root, "UNSAFE_DRAFT") == planned, "SOURCE_CHANGED", "draft")
        except (OSError, Failure):
            # Never roll back a user's concurrent edit. Only undo our own confirmed writes.
            for name in reversed(applied):
                path = self.root / name
                try:
                    _directory(path.parent, "SOURCE_CHANGED")
                    if _file(path, "SOURCE_CHANGED") == self.candidate[name]:
                        if name in self.before:
                            _write(path, self.before[name], self.candidate[name])
                        else:
                            path.unlink()
                except (OSError, Failure):
                    continue
            raise Failure("DRAFT_INSTALL_FAILED", "draft") from None
        return changed
