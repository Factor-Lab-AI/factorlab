"""Collector registry for the verified local project."""

import ctypes
import fcntl
import json
import os
import re
import stat
import sys
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import tomllib

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from factorlab import runs

from .schema import CollectorError, _validated_script, canonical, digest, preview_collector, require
from factorlab.locks import project_lock

MAX_RECEIPT_BYTES = 8 << 20
INTEGRITY = "SOURCE_INTEGRITY"
PIN = re.compile("[a-f0-9]{64}")
ABSENT = "SOURCE_NOT_FOUND"


@contextmanager
def boundary(error=INTEGRITY):
    try:
        yield
    except CollectorError:
        raise
    except Exception:  # noqa: BLE001 - public boundary never exposes internal exceptions
        raise CollectorError(error) from None


@dataclass
class Context:
    root: Path
    fd: int
    run: str
    owner: str
    lock: int
    verified: "runs.Run"

    def check(self):
        with directory(None, *self.root.parts) as current:
            require(os.path.sameopenfile(current, self.fd), INTEGRITY)

        with directory(self.fd, "artifacts") as folder:
            lock = os.stat("run.lock", dir_fd=folder, follow_symlinks=False)
            require(lock.st_nlink == 1 and os.path.samestat(lock, os.fstat(self.lock)), INTEGRITY)

        require(
            tomllib.loads(read(self.fd, "factorlab.toml").decode())["project_id"] == self.owner,
            INTEGRITY,
        )
        self.verified.check_current(self.root)

    def bound(self, fd, pin):
        self.check()
        with self.sources(pin) as current:
            require(os.path.sameopenfile(current, fd), INTEGRITY)

    def read_receipt(self, fd, pin):
        self.bound(fd, pin)
        try:
            raw = read(fd, "receipt.json", MAX_RECEIPT_BYTES)
        except OSError:
            # A concurrent atomic receipt replacement can detach the opened inode.
            # Retry only this mutable file once, with the same validation.
            self.bound(fd, pin)
            raw = read(fd, "receipt.json", MAX_RECEIPT_BYTES)
        receipt = json.loads(raw)["receipt"]
        require(raw == self.envelope(receipt), INTEGRITY)
        self._validate_history(receipt, pin)
        return receipt

    def load(self, fd, pin, *, staged=False):
        receipt = self.read_receipt(fd, pin)
        if not staged and "stage_id" in receipt:
            from .transactions import published
            require(published(self, receipt), ABSENT)
        with self.scripts(pin) as folder:
            script = read(folder, "collect.py").decode()
        try:
            # Historical registrations retain the original identity and integrity checks.
            preview, _ = _validated_script(receipt["spec"], script)
        except CollectorError:
            raise CollectorError(INTEGRITY) from None
        require(preview["script"] == script and preview["pin"] == pin, INTEGRITY)
        return receipt, preview

    def _validate_history(self, receipt, pin):
        attempt = receipt["last_attempt"]
        if attempt is not None:
            require(
                set(attempt) == {"status", "at", "error_code"}
                and datetime.fromisoformat(attempt["at"]).tzinfo,
                INTEGRITY,
            )
            if attempt["status"] == "failed":
                require(
                    attempt["error_code"]
                    in {
                        "COLLECTION_FAILED",
                        "ARTIFACT_INTEGRITY",
                        "INVALID_OUTPUT",
                        "INCOMPLETE_OUTPUT",
                        "SOURCE_INTEGRITY",
                        "COLLECTION_BUSY",
                        "INVALID_SPEC",
                        "INVALID_SCRIPT",
                        "SOURCE_CONFLICT",
                        "SOURCE_NOT_FOUND",
                    },
                    INTEGRITY,
                )
            else:
                require(
                    attempt["status"] in ("running", "collected") and attempt["error_code"] is None,
                    INTEGRITY,
                )
        history = receipt["releases"]
        require(type(history) is list and (not history or attempt is not None), INTEGRITY)
        require(not attempt or attempt["status"] != "collected" or history, INTEGRITY)
        seen = set()
        for entry in history:
            require(
                set(entry) == {"source_id", "owner", "release_sha256", "collected_at"}
                and entry["source_id"] == pin
                and entry["owner"] == self.owner
                and datetime.fromisoformat(entry["collected_at"]).tzinfo
                and PIN.fullmatch(entry["release_sha256"])
                and entry["release_sha256"] not in seen,
                INTEGRITY,
            )
            seen.add(entry["release_sha256"])

    def envelope(self, receipt):
        seal = digest(canonical([str(self.root), self.owner, self.run, receipt]))
        return canonical({"receipt": receipt, "seal": seal})

    def commit(self, fd, receipt):
        self.bound(fd, receipt["pin"])
        raw = self.envelope(receipt)
        require(len(raw) <= MAX_RECEIPT_BYTES, "COLLECTION_FAILED")
        write(fd, "receipt.json", raw, replace=receipt["last_attempt"] is not None)

    def scripts(self, pin, create=False):
        return directory(self.fd, "production", "collectors", pin, create=create)

    def sources(self, *parts, create=False):
        return directory(
            self.fd,
            "artifacts",
            "state",
            self.run,
            "production",
            "collectors",
            *parts,
            create=create,
        )


@contextmanager
def directory(parent, *names, create=False):
    with ExitStack() as stack:
        for name in names:
            require(
                (parent is None and name == "/")
                or (name not in (".", "..", "") and "/" not in name),
                INTEGRITY,
            )
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass
            parent = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, parent)
        yield parent


@contextmanager
def context(project, run_id):
    require(isinstance(project, Path), INTEGRITY)
    root = project.absolute()
    with project_lock(root, busy="COLLECTION_BUSY", error=CollectorError), boundary(), directory(None, *root.parts) as fd, run_context(root, fd, run_id) as ctx:
        yield ctx


@contextmanager
def run_context(root, fd, run_id):
    from factorlab import runs

    with directory(fd, "artifacts") as artifacts:
        handle = os.open("run.lock", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=artifacts)
        with os.fdopen(handle, "rb"):
            info = os.fstat(handle)
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, INTEGRITY)
            try:
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                raise CollectorError("COLLECTION_BUSY") from None
            run = runs.verify(root)
            require(run_id is None or run_id == run.summary["run_id"], INTEGRITY)
            ctx = Context(root, fd, run.summary["run_id"], run.summary["project_id"], handle, run)
            ctx.check()
            yield ctx
            ctx.check()


def _leaf(name):
    require(
        type(name) is str and name not in ("", ".", "..") and "/" not in name and "\0" not in name,
        INTEGRITY,
    )


def move_new(fd: int, temp: str, name: str):
    """Publish files and nonempty release directories without a check-then-rename race."""
    _leaf(temp)
    _leaf(name)
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        move, exclusive = libc.renameatx_np, 4
    else:
        move, exclusive = libc.renameat2, 1
    if move(fd, os.fsencode(temp), fd, os.fsencode(name), exclusive):
        raise OSError(ctypes.get_errno(), "rename")


def write(fd, name, data, *, replace=False):
    _leaf(name)
    temp = "." + uuid4().hex
    handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
    info = os.fstat(handle)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(handle)
            info = os.fstat(handle)
        if (
            not os.path.samestat(info, os.stat(temp, dir_fd=fd, follow_symlinks=False))
            or info.st_nlink != 1
        ):
            raise OSError("substituted")
        if replace:
            old = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISREG(old.st_mode) or old.st_nlink != 1:
                raise OSError("unsafe destination")
            os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
        else:
            move_new(fd, temp, name)
        os.fsync(fd)
    finally:
        try:
            if os.path.samestat(info, os.stat(temp, dir_fd=fd, follow_symlinks=False)):
                os.unlink(temp, dir_fd=fd)
        except FileNotFoundError:
            pass


def ensure_script(ctx, fd, folder, preview):
    pin=preview["pin"]
    data = preview["script"].encode()
    if "collect.py" in os.listdir(folder):
        require(read(folder, "collect.py") == data, "SOURCE_CONFLICT")
    else:
        require("receipt.json" not in os.listdir(fd), INTEGRITY)
        write(folder, "collect.py", data)
    ctx.check()
    with ctx.scripts(pin) as bound:
        require(
            os.path.sameopenfile(bound, folder) and read(bound, "collect.py") == data, INTEGRITY
        )


def save_collector(project: Path, spec: dict, code: str, *, run_id: str | None = None) -> str:
    preview = preview_collector(spec, code)
    pin = preview["pin"]
    with (
        context(project, run_id) as ctx,
        source(ctx, pin, writer=True, create=True) as fd,
        ctx.scripts(pin, create=True) as folder,
    ):
        if "collect.py" not in os.listdir(folder) and "receipt.json" in os.listdir(fd):
            from .transactions import claim_local
            receipt = ctx.read_receipt(fd,pin)
            require("stage_id" in receipt,INTEGRITY)
            claim_local(ctx,fd,receipt,restore=(folder,preview))
            return pin
        ensure_script(ctx, fd, folder, preview)
        if "receipt.json" in os.listdir(fd):
            receipt, actual = ctx.load(fd, pin, staged=True)
            require(actual == preview, INTEGRITY)
            if "stage_id" in receipt:
                from .transactions import claim_local
                claim_local(ctx, fd, receipt)
            return pin
        ctx.commit(fd, {"pin": pin, "spec": preview["spec"], "releases": [], "last_attempt": None})
    return pin


def read(fd, name, limit=65536):
    _leaf(name)
    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(handle, "rb") as stream:
        info = os.fstat(handle)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError("unsafe file")
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise OSError("size")
        after = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (
            not os.path.samestat(info, after)
            or info.st_ctime_ns != after.st_ctime_ns
            or len(data) != info.st_size
        ):
            raise OSError("changed")
        return data


def detail(ctx, fd, pin):
    receipt, preview = ctx.load(fd, pin)
    attempt = receipt["last_attempt"]
    status = attempt["status"] if attempt else "saved"
    if status == "running":
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            try:
                receipt, preview = ctx.load(fd, pin)
                attempt = receipt["last_attempt"]
                status = attempt["status"]
                if status == "running":
                    status = "failed"
                    attempt.update(status=status, error_code="COLLECTION_FAILED")
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    from .snapshot import latest

    releases = receipt["releases"]
    current = None
    for entry in reversed(releases):
        try:
            current = latest(ctx, fd, receipt, entry)
            break
        except CollectorError as exc:
            if str(exc) != "ARTIFACT_INTEGRITY":
                raise
            status = "integrity_error"
    return dict(
        preview,
        status=status,
        collected=current is not None and status != "integrity_error",
        latest=current,
        last_attempt=receipt["last_attempt"],
    )


@contextmanager
def source(ctx, pin, *, writer=False, create=False):
    require(type(pin) is str and PIN.fullmatch(pin))
    with ExitStack() as stack:
        try:
            fd = stack.enter_context(ctx.sources(pin, create=create))
        except FileNotFoundError:
            raise CollectorError(ABSENT) from None
        if not create:
            require("receipt.json" in os.listdir(fd), ABSENT)
        if writer:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise CollectorError("COLLECTION_BUSY") from None
        yield fd


def get_collector(project: Path, run_id: str, pin: str) -> dict:
    with context(project, run_id) as ctx, source(ctx, pin) as fd:
        return detail(ctx, fd, pin)


def list_collectors(project: Path, run_id: str) -> list[dict]:
    with context(project, run_id) as ctx, ExitStack() as stack:
        try:
            fd = stack.enter_context(ctx.sources())
        except FileNotFoundError:
            return []
        result = []
        for pin in sorted(os.listdir(fd)):
            if not PIN.fullmatch(pin):
                continue
            with directory(fd, pin) as folder:
                if "receipt.json" in os.listdir(folder):
                    try:
                        record = detail(ctx, folder, pin)
                    except CollectorError as exc:
                        if str(exc) != ABSENT:
                            raise
                        continue
                    record.pop("script")
                    result.append(record)
        return result
