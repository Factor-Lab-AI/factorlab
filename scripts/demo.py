#!/usr/bin/env python3
"""Build-time checks and local Studio entry point for the in-tree sample."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

SKILL_RESOURCES = {
    "skills/factorlab-data/SKILL.md": "factorlab/data_skill/SKILL.md",
    "skills/factorlab-data/references/daily-csv.md": "factorlab/data_skill/references/daily-csv.md",
    "skills/factorlab-data/references/collector.md": "factorlab/data_skill/references/collector.md",
    **{f"skills/factorlab-{slug}/SKILL.md": f"factorlab/layer_skills/factorlab-{slug}/SKILL.md"
       for slug in ("factors", "models", "strategies", "replay")},
}


def demo_files(directory: Path) -> list[Path]:
    """Only these business inputs belong in a demo installation."""
    scripts = [directory / name for name in ("start.sh", "update-framework.sh")]
    files = [directory / name for name in (
        "factorlab.toml", "pyproject.toml", "requirements.lock", "README.md", "AGENTS.md",
    )] + scripts
    for layer in ("configs", "production", "factors", "models", "strategies", "tests"):
        folder = directory / layer
        if folder.is_symlink() or not folder.is_dir():
            raise SystemExit("DEMO_INVALID_SOURCE")
        files += sorted(folder.glob("*.toml" if layer == "configs" else "*.py"))
    if directory.is_symlink() or any(p.is_symlink() or not p.is_file() for p in files):
        raise SystemExit("DEMO_INVALID_SOURCE")
    if any((p.stat().st_mode & 0o111) == 0 for p in scripts):
        raise SystemExit("DEMO_INVALID_SOURCE")
    return files


def copy_demo(source: Path, project: Path) -> None:
    """Copy validated demo inputs and keep executable script permissions."""
    for item in demo_files(source):
        dest = project / item.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(item.read_bytes())
        dest.chmod(item.stat().st_mode & 0o777)


def runtime_env(home: Path) -> dict[str, str]:
    """No inherited credentials, model commands or user profile in a demo."""
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": str(home),
        "CODEX_HOME": str(home / "codex"),
        "LANG": "en_US.UTF-8",
        "FACTORLAB_ENABLE_MODEL_CALLS": "0",
        "FACTORLAB_HTTP_MODELS": json.dumps({"DEMO": [
            {"id": "demo-small", "efforts": ["low", "medium"]},
            {"id": "demo-large", "efforts": ["medium", "high"]},
        ]}),
    }


def preview_env(home: Path, root: Path | None = None) -> dict[str, str]:
    """Pass directories for stat-only discovery to the interactive preview, never to builds."""
    env = runtime_env(home)
    # Only a deliberate, metadata-only export is shared with this preview.
    # Never pass through the operator's normal registration or execution settings.
    catalog = os.getenv("FACTORLAB_DEMO_CATALOG")
    if catalog is None and root is not None:
        directory = root / "var/demo/agent-catalog"
        if os.path.lexists(directory):
            # An explicit export belongs to this demo across published releases.
            # An empty or damaged export must not make a retired model reappear.
            catalog = "" if directory.is_symlink() else str(directory / "models.json")
    if catalog is not None:
        env["FACTORLAB_ORCA_CATALOG"] = catalog if os.path.isabs(catalog) else ""
    directories = os.environ.get("PATH", "").split(os.pathsep)
    directories.extend(os.environ.get("FACTORLAB_AGENT_PATH", "").split(os.pathsep))
    base = os.environ.get("HOME", "")
    if os.path.isabs(base):
        directories.extend(str(Path(base) / suffix) for suffix in (
            ".local/bin", ".npm-global/bin", ".volta/bin", ".bun/bin", ".cargo/bin", ".cursor/bin",
        ))
    env["FACTORLAB_DEMO_AGENT_DIRS"] = json.dumps(
        list(dict.fromkeys(d for d in directories if os.path.isabs(d)))
    )
    return env


def validate(root: Path, project: Path, wheel: Path, offline: bool) -> dict:
    """Install the candidate and run the checked-in sample, outside the source tree."""
    source = root / "demo"
    project.mkdir()
    copy_demo(source, project)
    if (project / "requirements.lock").read_bytes() != (root / "factorlab/starter/requirements.lock.in").read_bytes():
        raise SystemExit("DEMO_LOCK_MISMATCH")
    home = project.parent / "demo-home"
    home.mkdir()
    env = runtime_env(home)
    installer = runpy.run_path(str(root / "skills/factorlab-init/scripts/create.py"))
    try:
        package, checksum = installer["wheel_copy"](wheel, project.parent)
        receipt = installer["prepare"](project, package, checksum, offline, runtime_env=env)
    except installer["Failure"] as exc:
        raise SystemExit("DEMO_" + str(exc)) from None
    python = project / ".venv/bin/python"
    try:
        result = subprocess.run([python, "-I", "-B", "-m", "unittest", "discover", "-s", "tests"],
                                cwd=project, env=env, capture_output=True, timeout=120, check=True)
    except (OSError, subprocess.SubprocessError):
        raise SystemExit("DEMO_TEST_FAILED") from None
    if b"Ran 0 tests" in result.stderr or b"skipped=" in result.stderr:
        raise SystemExit("DEMO_TESTS_INCOMPLETE")
    return receipt


def _encode(value: dict) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tree(root: Path, files: list[Path]) -> str:
    result = {}
    for path in files:
        if path.is_symlink():
            raise SystemExit("DEMO_UNSAFE_INPUT")
        result[path.relative_to(root).as_posix()] = _digest(path.read_bytes())
    return _digest(_encode(result))


def demo_digest(project: Path) -> str:
    return _tree(project, demo_files(project))


def source_digest(root: Path) -> str:
    """Published code, toolchain, validation inputs and the sample, independent of cwd."""
    files = demo_files(root / "demo")
    for name in SKILL_RESOURCES:
        item = root / name
        if not item.is_file() or any((root / p).is_symlink() for p in Path(name).parents):
            raise SystemExit("DEMO_UNSAFE_INPUT")
        files.append(item)
    for dirname in ("factorlab", "frontend/src", "scripts", "skills/factorlab-init/scripts"):
        for path in (root / dirname).rglob("*"):
            parts = path.relative_to(root).parts
            if "__pycache__" in parts or path.suffix == ".pyc" or path.name == ".DS_Store":
                continue
            if path.is_symlink() or path.is_file():
                files.append(path)
    files.extend(root / p for p in (
        "pyproject.toml", "uv.lock", "frontend/package.json", "frontend/pnpm-lock.yaml",
        "frontend/index.html", "frontend/tsconfig.json", "frontend/vite.config.ts",
    ))
    return _tree(root, files)


def _check_wheel(wheel: Path, pin: Path, expected: dict) -> None:
    digest = expected["wheel_sha256"]
    if (wheel.parent.is_symlink() or wheel.is_symlink() or pin.is_symlink()
            or not wheel.is_file() or not pin.is_file() or _digest(wheel.read_bytes()) != digest
            or pin.read_text().split() != [digest, expected["wheel"]]):
        raise SystemExit("DEMO_WHEEL_CHANGED")


def _checked_project(project: Path, expected: dict) -> None:
    """Check both the current run and its exact pin in the installed interpreter."""
    if (project.is_symlink() or demo_digest(project) != expected["demo_sha256"]
            or (project / "receipt.json").read_bytes() != _encode(expected)):
        raise SystemExit("DEMO_PROJECT_CHANGED")
    _check_wheel(project / ".factorlab" / expected["wheel"], project / "framework-wheel.sha256", expected)
    with tempfile.TemporaryDirectory() as home:
        def cli(*args: str) -> dict:
            proc = subprocess.run(
                [project / ".venv/bin/python", "-I", "-B", "-m", "factorlab", *args],
                cwd=project, capture_output=True, env=runtime_env(Path(home)), timeout=120,
            )
            if proc.returncode:
                raise SystemExit("DEMO_VERIFY_FAILED")
            return json.loads(proc.stdout)

        check = cli("check")
        actual = cli("verify")
        if (check["project_id"] != expected["project_id"] or actual["run_id"] != expected["run_id"]
                or actual != cli("verify", "--run", expected["run_id"])
                or actual["fills"] != expected["fills"]):
            raise SystemExit("DEMO_RUN_MISMATCH")


def _release(root: Path, stage: Path, wheel: Path, offline: bool, inputs: str) -> dict:
    project = stage / "installed"
    result = validate(root, project, wheel, offline)
    result.update(project="factorlab-demo", wheel=wheel.name, demo_sha256=demo_digest(project),
                  source_sha256=inputs)
    if source_digest(root) != inputs or demo_digest(root / "demo") != result["demo_sha256"]:
        raise SystemExit("DEMO_INPUT_CHANGED")
    result["release"] = _digest(_encode(result))
    (project / "receipt.json").write_bytes(_encode(result))
    releases = root / "var/demo/releases"
    releases.mkdir(parents=True, exist_ok=True)
    target = releases / result["release"]
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=releases) as scratch:
            temp = Path(scratch) / "project"
            shutil.move(project, temp)
            _checked_project(temp, result)
            temp.rename(target)
    else:
        # The just-tested clean install must not reset this release's Studio state.
        _checked_project(target, result)
    return result


def _targets(root: Path, wheel: str) -> tuple[Path, ...]:
    if not re.fullmatch(r"factorlab_framework-[0-9A-Za-z.+_]+-py3-none-any\.whl", wheel):
        raise SystemExit("DEMO_INVALID_WHEEL")
    return (root / "frontend/dist", root / "dist" / wheel, root / "dist" / (wheel + ".sha256"))


def _recover(root: Path) -> None:
    """The atomic rename of current.json is the commit point. Roll back earlier swaps."""
    txn = root / "var/demo/pending"
    if txn.is_symlink():
        raise SystemExit("DEMO_UNSAFE_PATH")
    if not txn.exists():
        return
    targets = _targets(root, (txn / "wheel").read_text())
    if (txn / "current.json").exists():
        for i, dest in enumerate(targets):
            old, new = txn / f"old-{i}", txn / f"new-{i}"
            if not new.exists() and dest.exists():
                dest.replace(new)
            if old.exists():
                old.replace(dest)
    # Retire the journal in one rename, so a second interruption is also recoverable.
    with tempfile.TemporaryDirectory(dir=txn.parent) as trash:
        txn.rename(Path(trash) / "retired")


@contextmanager
def locked(root: Path):
    for item in ("var", "var/demo", "var/demo/releases", "frontend", "dist"):
        if (root / item).is_symlink():
            raise SystemExit("DEMO_UNSAFE_PATH")
    store = root / "var/demo"
    store.mkdir(parents=True, exist_ok=True)
    fd = os.open(store / "build.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("DEMO_BUSY") from None
        _recover(root)
        yield


def publish(root: Path, stage: Path, wheel: Path, offline: bool, inputs: str) -> None:
    receipt = _release(root, stage, wheel, offline, inputs)
    store = root / "var/demo"
    targets = _targets(root, wheel.name)
    (root / "dist").mkdir(exist_ok=True)
    txn = store / "pending"
    with tempfile.TemporaryDirectory(dir=store) as scratch:
        draft = Path(scratch)
        (draft / "wheel").write_text(wheel.name)
        (draft / "current.json").write_bytes(_encode(receipt))
        for i, path in enumerate((stage / "frontend/dist", wheel, wheel.with_suffix(".whl.sha256"))):
            shutil.move(path, draft / f"new-{i}")
        _check_wheel(draft / "new-1", draft / "new-2", receipt)
        if source_digest(root) != inputs:
            raise SystemExit("DEMO_INPUT_CHANGED")
        draft.rename(txn)
    try:
        for i, dest in enumerate(targets):
            if dest.is_symlink():
                raise SystemExit("DEMO_UNSAFE_PATH")
            if dest.exists():
                dest.replace(txn / f"old-{i}")
            (txn / f"new-{i}").replace(dest)
        (txn / "current.json").replace(store / "current.json")
    finally:
        _recover(root)
    print(f"Demo verified   {receipt['release']}   {receipt['fills']} fills")


def select(root: Path, release: str | None = None) -> tuple[Path, dict]:
    """Never substitute an older version for an unbuilt or invalid checkout."""
    store = root / "var/demo"
    with locked(root):
        if release is not None and not re.fullmatch("[0-9a-f]{64}", release):
            raise SystemExit("DEMO_INVALID_RELEASE")
        path = store / "current.json" if release is None else store / "releases" / release / "receipt.json"
        if not path.exists():
            raise SystemExit("DEMO_NOT_BUILT")
        if path.is_symlink() or path.parent.is_symlink():
            raise SystemExit("DEMO_UNSAFE_PATH")
        record = json.loads(path.read_bytes())
        tag = record.pop("release")
        if tag != _digest(_encode(record)) or (release is not None and tag != release):
            raise SystemExit("DEMO_INVALID_RECEIPT")
        record["release"] = tag
        project = store / "releases" / tag
        _, wheel, pin = _targets(root, record["wheel"])
        if release is None:
            if source_digest(root) != record["source_sha256"]:
                raise SystemExit("DEMO_REBUILD_REQUIRED")
            _check_wheel(wheel, pin, record)
        _checked_project(project, record)
        return project, record


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            # Uvicorn's second signal closes long-lived streams during shutdown.
            process.send_signal(signal.SIGINT)
            process.wait(timeout=10)


def serve(root: Path, active: tuple[Path, dict], port: int, follow: bool, stop: threading.Event) -> int:
    """Continue serving the last good build until a new receipt has been verified."""
    marker = root / "var/demo/current.json"
    while True:
        project, record = active
        previous = _encode(record)
        rejected = None
        with tempfile.TemporaryDirectory(prefix="factorlab-demo-") as home:
            process = subprocess.Popen(
                [project / ".venv/bin/python", "-I", "-B", "-m", "factorlab",
                 "studio", "--port", str(port)], cwd=project, env=preview_env(Path(home), root),
                start_new_session=True,
            )
            try:
                while not stop.wait(0.5):
                    if process.poll() is not None:
                        return process.returncode
                    if not follow:
                        continue
                    try:
                        with marker.open("rb") as stream:
                            candidate = stream.read()
                            publication = (os.fstat(stream.fileno()).st_ino, candidate)
                    except OSError:
                        continue
                    if candidate == previous or publication == rejected:
                        continue
                    try:
                        new = select(root)
                    except (SystemExit, OSError, ValueError, KeyError, TypeError, AttributeError,
                            subprocess.SubprocessError) as exc:
                        if isinstance(exc, SystemExit) and exc.code == "DEMO_BUSY":
                            continue
                        print("DEMO_UPDATE_REJECTED", file=sys.stderr, flush=True)
                        # A later successful build can republish the same bytes via a new inode.
                        rejected = publication
                        continue
                    if new[0] != project:
                        active = new
                        print(json.dumps(active[1], sort_keys=True), flush=True)
                        break
                    previous = candidate
                else:
                    return 0
            finally:
                _stop(process)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8131)
    parser.add_argument("--check", action="store_true", help="verify and print the receipt without serving")
    parser.add_argument("--release", help="pin this previously verified release instead of following builds")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("INVALID_PORT")
    root = Path(__file__).resolve().parents[1]
    try:
        project, record = select(root, args.release)
        print(json.dumps(record, sort_keys=True), flush=True)
        if not args.check:
            stop = threading.Event()
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stop.set())
            return serve(root, (project, record), args.port, args.release is None, stop)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        raise SystemExit("DEMO_INVALID_INSTALLATION") from None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
