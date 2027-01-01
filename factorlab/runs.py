"""Immutable local run directories with a single atomically updated history index."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import io
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from . import __version__, environment
from .io.artifacts import describe
from .locks import project_lock
from .project import Project, digest, identity, safe
from .scaffold import ProjectError

_SHA = re.compile(r"[0-9a-f]{64}")


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _inventory(base: Path) -> dict:
    files = {}
    for path in sorted(base.rglob("*")):
        if path.is_symlink() or (not path.is_dir() and not path.is_file()):
            raise ProjectError("RUN_CORRUPT")
        if path.is_file() and path != base / "receipt.json":
            files[path.relative_to(base).as_posix()] = _sha(path)
    return files


def _write(path: Path, obj: dict) -> None:
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        part = Path(f.name)
        try:
            json.dump(obj, f, allow_nan=False, sort_keys=True, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)


def _index(artifacts: Path, owner: str, *, empty: bool = False) -> dict:
    path = safe(artifacts, "current.json")
    if not path.exists():
        if empty:
            return {"project_id": owner, "runs": {}}
        raise ProjectError("NO_RUN")
    try:
        index = json.loads(path.read_bytes())
        if (index["project_id"] == owner and index["run_id"] in index["runs"]
                and all(_SHA.fullmatch(k) and _SHA.fullmatch(v) for k, v in index["runs"].items())):
            return index
    except (AttributeError, KeyError, ValueError, TypeError):
        pass
    raise ProjectError("RUN_CORRUPT")


@dataclass(frozen=True, slots=True)
class Run:
    base: Path
    receipt: dict

    @property
    def root(self) -> Path:
        return self.base / "published"

    @property
    def summary(self) -> dict:
        return self.receipt["summary"]

    def check_current(self, root: Path) -> None:
        """Check the active index and receipt without rehashing unrelated private files."""
        artifacts = safe(root, "artifacts")
        key = self.summary["run_id"]
        index = _index(artifacts, self.summary["project_id"])
        base = safe(artifacts, "runs", key)
        receipt = safe(base, "receipt.json").read_bytes()
        if (index["run_id"] != key or base != self.base or self.receipt != json.loads(receipt)
                or hashlib.sha256(receipt).hexdigest() != index["runs"][key]):
            raise ProjectError("RUN_MISMATCH")

    def release(self, kind: str, name: str | None = None) -> Path:
        paths = [k for k in self.summary["releases"] if k.split("/")[0] == kind
                 and (name is None or k.split("/")[1] == name)]
        path, = paths
        return self.root / path

    def plans(self) -> dict:
        from .six.local import plans

        book = self.release("simulation")
        catalog = plans(self.root, book, self.summary["releases"][book.relative_to(self.root).as_posix()])
        prices = self.release("dataset", self.receipt["config"]["source"]["id"])
        domain = next(t["domain"] for t in describe(prices)["tables"] if t["name"] == "bars")
        for _, request in catalog.values():
            request["project"] = {k: self.summary[k] for k in (
                "project_id", "run_id", "framework", "project_sha256", "source_sha256"
            )}
            request.update(timezone=domain["timezone"], calendar=domain["calendar"])
        return catalog


def _validate(run: Run) -> None:
    pins = run.summary["releases"]
    manifests = {}
    for key, pin in pins.items():
        kind, name, version = key.split("/")
        path = safe(run.root, kind, name, version)
        manifest = describe(path, expected_sha=pin)
        if (manifest["kind"], manifest["name"], manifest["version"]) != (kind, name, version):
            raise ValueError("KEY_MISMATCH")
        manifests[key] = manifest
    for m in manifests.values():
        for ref in m["inputs"] + m["roots"]:
            other = manifests["{kind}/{name}/{version}".format(**ref)]
            if any(other[k] != ref[k] for k in ("release_sha256", "content_sha256")):
                raise ValueError("REFERENCE_MISMATCH")
    run.plans()


def _verify(base: Path, owner: str, run_id: str, pin: str | None) -> Run:
    try:
        path = safe(base, "receipt.json")
        if pin is not None and _sha(path) != pin:
            raise ValueError("RECEIPT_MISMATCH")
        run = Run(base, json.loads(path.read_bytes()))
        summary = run.summary
        if (summary["project_id"] != owner or summary["run_id"] != run_id
                or digest({"project": summary["project_sha256"], "source": summary["source_sha256"]}) != run_id
                or digest({"framework": summary["framework"], "files": run.receipt["code"],
                           "environment": run.receipt["environment"]})
                != summary["project_sha256"] or _inventory(base) != run.receipt["files"]):
            raise ValueError("BINDING_MISMATCH")
        _validate(run)
    except Exception:
        raise ProjectError("RUN_CORRUPT") from None
    if run.summary["framework"] != __version__:
        raise ProjectError("FRAMEWORK_MISMATCH")
    environment.check(run.receipt["environment"])
    return run


def verify(root: Path, run_id: str | None = None) -> Run:
    """Verify a named run without executing any of today's business plugins."""
    owner = identity(root)["project_id"]
    if run_id is not None and not _SHA.fullmatch(run_id):
        raise ProjectError("INVALID_RUN_ID")
    artifacts = safe(root.resolve(), "artifacts")
    index = _index(artifacts, owner)
    key = run_id or index["run_id"]
    if key not in index["runs"]:
        raise ProjectError("RUN_NOT_FOUND")
    return _verify(safe(artifacts, "runs", key), owner, key, index["runs"][key])


def _pending_pin(marker: Path, owner: str, key: str) -> str:
    # A directory alone is insufficient proof of an interrupted publication.
    try:
        intent = json.loads(marker.read_bytes())
        sha = intent["receipt_sha256"]
        if intent["run_id"] == key and intent["project_id"] == owner and _SHA.fullmatch(sha):
            return sha
    except (OSError, ValueError, TypeError, KeyError):
        pass
    raise ProjectError("UNINDEXED_RUN")


def _run(project: Project, artifacts: Path) -> Run:
    from .workflow import publish_run

    owner = project.config["project_id"]
    index = _index(artifacts, owner, empty=True)
    data = project.source()
    try:
        source = digest(asdict(data))
    except (TypeError, ValueError):
        raise ProjectError("INVALID_DAILY_DATA") from None
    key = digest({"project": project.project_sha256, "source": source})
    runs = safe(artifacts, "runs")
    runs.mkdir(exist_ok=True)
    final = safe(runs, key)
    marker = safe(artifacts, ".pending-" + key)
    pin = index["runs"].get(key)
    if pin is not None:
        result = _verify(final, owner, key, pin)
        if key == index["run_id"]:
            project.check_files()
            return result
    elif final.exists():
        pin = _pending_pin(marker, owner, key)
        result = _verify(final, owner, key, pin)
    else:
        with tempfile.TemporaryDirectory(prefix=".staging-", dir=runs) as tmp:
            base = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                output = publish_run(base, project, data, key)
            summary = dict(**project.summary(), run_id=key, source_sha256=source, **output)
            receipt = dict(summary=summary, config=project.config, code=project.files,
                           environment=project.runtime,
                           research=project.research, replay=project.replay, files=_inventory(base))
            _write(base / "receipt.json", receipt)
            pin = _sha(base / "receipt.json")
            _verify(base, owner, key, pin)
            project.check_files()
            _write(marker, dict(project_id=owner, run_id=key, receipt_sha256=pin))
            base.rename(final)
            result = Run(final, receipt)
    project.check_files()
    index["run_id"] = key
    index["runs"][key] = pin
    _write(artifacts / "current.json", index)
    with contextlib.suppress(OSError):
        marker.unlink(missing_ok=True)
    return result


def execute(project: Project) -> Run:
    with project_lock(project.root, busy="RUN_BUSY"):
        project.check_files()
        environment.check(project.runtime)
        artifacts = safe(project.root, "artifacts")
        artifacts.mkdir(exist_ok=True)
        with safe(artifacts, "run.lock").open("ab") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ProjectError("RUN_BUSY") from None
            return _run(project, artifacts)
