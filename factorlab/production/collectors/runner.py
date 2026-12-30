"""Local execution of explicitly reviewed collectors."""


from contextlib import suppress
from datetime import UTC, datetime
from importlib import metadata
import json
import os
import signal
import socket
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic

from .output import MAX_BYTES
from .schema import CollectorError, canonical, require


TIMEOUT = 120


def execute(ctx, preview):
    for requirement in preview["spec"]["dependencies"]:
        name, _, expected = requirement.partition("==")
        try:
            version = metadata.version(name)
        except metadata.PackageNotFoundError:
            raise CollectorError("COLLECTION_FAILED") from None
        if not version or expected and expected != version:
            raise CollectorError("COLLECTION_FAILED")
    package = Path(__file__).resolve().parents[3]
    bootstrap = (
        f"import sys; sys.path.insert(0, {str(package)!r}); "
        "from factorlab.production.collectors.child import main; main()"
    )
    with TemporaryFile() as request, TemporaryFile() as result:
        request.write(canonical(preview))
        request.seek(0)
        reader, writer = socket.socketpair()
        with reader, writer:
            handles = (ctx.fd, request.fileno(), result.fileno(), writer.fileno())
            ctx.check()
            deadline = monotonic() + TIMEOUT
            proc = subprocess.Popen(
                [sys.executable, "-I", "-B", "-c", bootstrap, *map(str, handles)],
                pass_fds=handles, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
            try:
                writer.close()
                ctx.check()
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError
                reader.settimeout(remaining)
                reader.sendall(b"1")
                if reader.recv(1) != b"1" or monotonic() > deadline:
                    raise CollectorError("COLLECTION_FAILED")
            except OSError:
                raise CollectorError("COLLECTION_FAILED") from None
            finally:
                # Keep the leader unreaped until after signalling its private
                # group. Its PID cannot be recycled between these operations.
                try:
                    with suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                except PermissionError:
                    # Darwin may report EPERM when only a zombie remains.
                    if sys.platform != "darwin" or proc.poll() is None:
                        raise CollectorError("COLLECTION_FAILED") from None
                finally:
                    proc.wait()
        result.seek(0)
        raw = result.read(MAX_BYTES + 1)
        require(len(raw) <= MAX_BYTES, "INVALID_OUTPUT")
        rows = json.loads(raw)
        require(monotonic() <= deadline, "COLLECTION_FAILED")
        if rows in ("INVALID_OUTPUT", "INCOMPLETE_OUTPUT"):
            raise CollectorError(rows)
        return rows


def collect_source(project: Path, pin: str, *, run_id: str | None = None) -> dict:
    from . import snapshot, store

    with store.context(project, run_id) as ctx, store.source(ctx, pin, writer=True) as fd:
        def check_directory():
            with store.boundary():
                ctx.bound(fd, pin)

        receipt, preview = ctx.load(fd, pin)
        receipt["last_attempt"] = dict(status="running", at=datetime.now(UTC).isoformat(), error_code=None)
        with store.boundary("COLLECTION_FAILED"):
            ctx.commit(fd, receipt)
        check_directory()
        try:
            with store.boundary("COLLECTION_FAILED"):
                require(ctx.load(fd, pin) == (receipt, preview), "SOURCE_INTEGRITY")
                rows = execute(ctx, preview)
                at = datetime.now(UTC).isoformat()
                releases = snapshot.publish(ctx, fd, receipt, rows, at)
                snapshot.checked(ctx, fd, receipt, releases[-1])
                current, reviewed = ctx.load(fd, pin)
                require(current == receipt and reviewed == preview, "SOURCE_INTEGRITY")
                attempt = dict(status="collected", at=at, error_code=None)
                completed = dict(receipt, releases=releases, last_attempt=attempt)
                require(len(ctx.envelope(completed)) <= store.MAX_RECEIPT_BYTES, "COLLECTION_FAILED")
        except CollectorError as error:
            receipt["last_attempt"] = dict(status="failed", at=datetime.now(UTC).isoformat(),
                                           error_code=str(error))
            ctx.commit(fd, receipt)
            raise
        check_directory()
        with store.boundary("COLLECTION_FAILED"):
            ctx.commit(fd, completed)
        return store.detail(ctx, fd, pin)


def collection_rows(project: Path, run_id: str, pin: str, *, page: int = 1, page_size: int = 50,
                    release_sha256: str | None = None) -> dict:
    from . import snapshot, store

    with store.context(project, run_id) as ctx, store.source(ctx, pin) as fd:
        require(type(page) is int and page >= 1, "INVALID_PAGE")
        require(type(page_size) is int and 1 <= page_size <= 100, "INVALID_PAGE")
        receipt, _ = ctx.load(fd, pin)
        candidates = [e for e in receipt["releases"]
                      if release_sha256 is None or e["release_sha256"] == release_sha256]
        require(candidates, "SOURCE_NOT_FOUND")
        entry = candidates[-1]
        doc, rows = snapshot.checked(ctx, fd, receipt, entry, page, page_size)
        return dict(release_sha256=entry["release_sha256"], table=doc["table"],
                    columns=doc["columns"], rows=rows, page=page, page_size=page_size,
                    total=doc["row_count"])
