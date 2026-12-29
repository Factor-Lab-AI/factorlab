"""Safe, bounded JSONL segment storage for project-local diagnostics logs."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
import re
import secrets
import stat
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from . import clock, limits, schema

SEGMENT_RE = re.compile(r"app-(\d{8}T\d{6}Z)-([0-9a-f]{16})\.jsonl")
HEADER_FORMAT = "factorlab-log/1"
LOCK_NAME = ".lock"
HEALTH_NAME = ".health.json"
TEMP_RE = re.compile(r"\.health-[0-9a-f]{16}\.tmp")
_OPEN_FLAGS = os.O_RDONLY | os.O_CLOEXEC
_UNSAFE_ERRNOS = {errno.ELOOP, errno.ENOTDIR, errno.EISDIR}


class LogPathUnsafe(Exception):
    """A linked or replaced path must never be followed."""


class LogUnavailable(Exception):
    """The logs directory cannot be accessed safely right now."""


@dataclass(frozen=True, slots=True)
class Segment:
    name: str
    seg_id: str
    created_sec: int
    created_iso: str
    size: int
    ino: int
    dev: int


_REGISTRY_LOCK = threading.Lock()
_MUTEXES: dict[str, threading.RLock] = {}
_PENDING_LOCK = threading.Lock()
_PENDING: dict[str, dict] = {}


def _mutex_for(key: str) -> threading.RLock:
    with _REGISTRY_LOCK:
        lock = _MUTEXES.get(key)
        if lock is None:
            lock = threading.RLock()
            _MUTEXES[key] = lock
        return lock


def root_key(root: object) -> str:
    try:
        return os.path.abspath(os.fspath(root))  # type: ignore[arg-type]
    except TypeError:
        return str(root)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise OSError(errno.EIO, "short write")
        view = view[written:]


def _created_from_name(stamp: str) -> datetime | None:
    try:
        return datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def marker_line(created: datetime, seg_id: str) -> bytes:
    return json.dumps(
        {"format": HEADER_FORMAT, "id": seg_id, "created_at": schema.format_seconds(created)},
        separators=(",", ":"),
    ).encode("ascii") + b"\n"


def parse_marker(raw: bytes) -> dict | None:
    try:
        document = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(document, dict) or set(document) != {"format", "id", "created_at"}:
        return None
    if document["format"] != HEADER_FORMAT:
        return None
    if not isinstance(document["id"], str) or not re.fullmatch(r"[0-9a-f]{16}", document["id"]):
        return None
    if not isinstance(document["created_at"], str):
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", document["created_at"]):
        return None
    return document


def _valid_marker(raw: bytes, seg_id: str, created: datetime) -> bool:
    document = parse_marker(raw)
    return (document is not None and document["id"] == seg_id
            and document["created_at"] == schema.format_seconds(created))


def _read_marker(fd: int) -> bytes | None:
    try:
        data = os.read(fd, 512)
    except OSError:
        return None
    end = data.find(b"\n")
    if end <= 0:
        return None
    return data[:end]


@contextlib.contextmanager
def logs_fd(root: Path, *, create: bool = False) -> Iterator[int | None]:
    """Yield a directory fd for <root>/artifacts/logs without following links."""
    try:
        root_path = Path(root)
        os.fspath(root_path)
    except (TypeError, ValueError):
        raise LogPathUnsafe from None
    try:
        root_fd = os.open(os.fspath(root_path), _OPEN_FLAGS | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno in _UNSAFE_ERRNOS | {errno.ENOENT}:
            raise LogPathUnsafe from None
        raise LogUnavailable from None
    artifacts_fd = None
    logs = None
    try:
        try:
            artifacts_fd = os.open("artifacts", _OPEN_FLAGS | os.O_DIRECTORY | os.O_NOFOLLOW,
                                   dir_fd=root_fd)
        except FileNotFoundError:
            if not create:
                yield None
                return
            try:
                os.mkdir("artifacts", 0o700, dir_fd=root_fd)
            except FileExistsError:
                pass
            try:
                artifacts_fd = os.open("artifacts", _OPEN_FLAGS | os.O_DIRECTORY | os.O_NOFOLLOW,
                                       dir_fd=root_fd)
            except OSError as exc:
                if exc.errno in _UNSAFE_ERRNOS:
                    raise LogPathUnsafe from None
                raise LogUnavailable from None
        except OSError as exc:
            if exc.errno in _UNSAFE_ERRNOS:
                raise LogPathUnsafe from None
            raise LogUnavailable from None
        try:
            created = False
            try:
                logs = os.open("logs", _OPEN_FLAGS | os.O_DIRECTORY | os.O_NOFOLLOW,
                               dir_fd=artifacts_fd)
            except FileNotFoundError:
                if not create:
                    yield None
                    return
                try:
                    os.mkdir("logs", 0o700, dir_fd=artifacts_fd)
                except FileExistsError:
                    pass
                try:
                    logs = os.open("logs", _OPEN_FLAGS | os.O_DIRECTORY | os.O_NOFOLLOW,
                                   dir_fd=artifacts_fd)
                except OSError as exc:
                    if exc.errno in _UNSAFE_ERRNOS:
                        raise LogPathUnsafe from None
                    raise LogUnavailable from None
                created = True
            except OSError as exc:
                if exc.errno in _UNSAFE_ERRNOS:
                    raise LogPathUnsafe from None
                raise LogUnavailable from None
            if created:
                try:
                    os.fchmod(logs, 0o700)
                except OSError:
                    pass
            yield logs
        finally:
            if logs is not None:
                os.close(logs)
    finally:
        if artifacts_fd is not None:
            os.close(artifacts_fd)
        os.close(root_fd)


def _acquire_lock(logs: int) -> int:
    fd = -1
    last: OSError | None = None
    # macOS can transiently report ENOENT for O_CREAT lookups racing in a fresh
    # directory; an immediate retry succeeds on the same directory fd.
    for attempt in range(6):
        try:
            fd = os.open(LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=logs)
            break
        except OSError as exc:
            if exc.errno in _UNSAFE_ERRNOS:
                raise LogPathUnsafe from None
            last = exc
            if exc.errno != errno.ENOENT:
                raise LogUnavailable from None
            time.sleep(0.002 * (attempt + 1))
    if fd < 0:
        raise LogUnavailable from last
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise LogPathUnsafe
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _release_lock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def _entry_size(logs: int, name: str) -> int:
    try:
        info = os.stat(name, dir_fd=logs, follow_symlinks=False)
    except OSError:
        return 0
    return info.st_size if stat.S_ISREG(info.st_mode) else 0


def scan_logs(logs: int) -> tuple[list[Segment], int, int]:
    """Enumerate managed segments; non-managed/linked/forged entries are never read."""
    managed: list[Segment] = []
    ignored_files = 0
    ignored_bytes = 0
    count = 0
    with os.scandir(logs) as entries:
        for entry in entries:
            count += 1
            if count > limits.MAX_DIR_ENTRIES:
                raise LogUnavailable("LOG_DIR_TOO_LARGE")
            name = entry.name
            if name == LOCK_NAME or name == HEALTH_NAME or TEMP_RE.fullmatch(name):
                continue
            match = SEGMENT_RE.fullmatch(name)
            if not match:
                ignored_files += 1
                ignored_bytes += _entry_size(logs, name)
                continue
            stamp, seg_id = match.group(1), match.group(2)
            created = _created_from_name(stamp)
            if created is None:
                ignored_files += 1
                ignored_bytes += _entry_size(logs, name)
                continue
            try:
                info = os.stat(name, dir_fd=logs, follow_symlinks=False)
            except OSError:
                ignored_files += 1
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                ignored_files += 1
                ignored_bytes += info.st_size if stat.S_ISREG(info.st_mode) else 0
                continue
            fd = -1
            try:
                fd = os.open(name, _OPEN_FLAGS | os.O_NOFOLLOW, dir_fd=logs)
                opened = os.fstat(fd)
                if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                        or opened.st_ino != info.st_ino or opened.st_dev != info.st_dev):
                    ignored_files += 1
                    ignored_bytes += opened.st_size if stat.S_ISREG(opened.st_mode) else 0
                    continue
                marker = _read_marker(fd)
                if marker is None or not _valid_marker(marker, seg_id, created):
                    ignored_files += 1
                    ignored_bytes += opened.st_size
                    continue
                managed.append(Segment(name=name, seg_id=seg_id,
                                       created_sec=int(created.timestamp()),
                                       created_iso=schema.format_seconds(created),
                                       size=opened.st_size, ino=opened.st_ino,
                                       dev=opened.st_dev))
            except OSError:
                ignored_files += 1
                ignored_bytes += _entry_size(logs, name)
            finally:
                if fd >= 0:
                    os.close(fd)
    managed.sort(key=lambda segment: (segment.created_sec, segment.seg_id))
    return managed, ignored_files, ignored_bytes


def open_segment(logs: int, segment: Segment) -> int:
    try:
        fd = os.open(segment.name, _OPEN_FLAGS | os.O_NOFOLLOW, dir_fd=logs)
    except OSError as exc:
        if exc.errno in _UNSAFE_ERRNOS:
            raise LogPathUnsafe from None
        raise
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_ino != segment.ino or info.st_dev != segment.dev):
            raise LogPathUnsafe
        return fd
    except BaseException:
        os.close(fd)
        raise


def _unlink(logs: int, name: str) -> None:
    os.unlink(name, dir_fd=logs)


def _health_safe_target(logs: int) -> bool:
    try:
        info = os.stat(HEALTH_NAME, dir_fd=logs, follow_symlinks=False)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def read_health_file(logs: int | None) -> dict:
    empty = {"write_failures": 0, "last_write_error": "", "last_failure_ts": ""}
    if logs is None:
        return empty
    try:
        info = os.stat(HEALTH_NAME, dir_fd=logs, follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 2048):
            return empty
        fd = os.open(HEALTH_NAME, _OPEN_FLAGS | os.O_NOFOLLOW, dir_fd=logs)
        try:
            raw = os.read(fd, 2049)
        finally:
            os.close(fd)
    except OSError:
        return empty
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return empty
    if not isinstance(document, dict) or document.get("v") != 1:
        return empty
    failures = document.get("write_failures")
    error = document.get("last_write_error")
    stamp = document.get("last_failure_ts")
    if (type(failures) is not int or failures < 0
            or not isinstance(error, str)
            or (error and not schema.CODE_RE.fullmatch(error))
            or not isinstance(stamp, str)
            or (stamp and not schema.valid_ts(stamp))):
        return empty
    return {"write_failures": failures, "last_write_error": error, "last_failure_ts": stamp}


def pending_health(key: str) -> dict:
    with _PENDING_LOCK:
        entry = _PENDING.get(key)
        return dict(entry) if entry else {"write_failures": 0, "last_write_error": "",
                                          "last_failure_ts": ""}


def health_snapshot(root: Path, logs: int | None) -> dict:
    durable = read_health_file(logs)
    pending = pending_health(root_key(root))
    failures = durable["write_failures"] + pending["write_failures"]
    error = durable["last_write_error"]
    stamp = durable["last_failure_ts"]
    if pending["write_failures"] and (not durable["write_failures"]
                                      or pending["last_failure_ts"] >= stamp):
        error = pending["last_write_error"]
        stamp = pending["last_failure_ts"]
    return {"write_failures": failures, "last_write_error": error, "last_failure_ts": stamp}


def _persist_failure(root: Path, code: str, stamp: str) -> bool:
    key = root_key(root)
    temp = None
    try:
        with _mutex_for(key):
            with logs_fd(root, create=True) as logs:
                lock = _acquire_lock(logs)
                try:
                    if not _health_safe_target(logs):
                        return False
                    current = read_health_file(logs)
                    payload = json.dumps(
                        {"v": 1, "write_failures": current["write_failures"] + 1,
                         "last_write_error": code, "last_failure_ts": stamp},
                        separators=(",", ":"),
                    ).encode("utf-8")
                    temp = f".health-{secrets.token_hex(8)}.tmp"
                    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                                 | os.O_CLOEXEC, 0o600, dir_fd=logs)
                    try:
                        os.fchmod(fd, 0o600)
                        _write_all(fd, payload)
                    finally:
                        os.close(fd)
                    os.replace(temp, HEALTH_NAME, src_dir_fd=logs, dst_dir_fd=logs)
                    temp = None
                    return True
                finally:
                    _release_lock(lock)
    except Exception:
        if temp is not None:
            try:
                # Best-effort cleanup of our own temporary file.
                with logs_fd(root, create=False) as cleanup_logs:
                    if cleanup_logs is not None:
                        os.unlink(temp, dir_fd=cleanup_logs)
            except Exception:
                pass
        return False


def record_failure(root: Path, code: str) -> None:
    stamp = schema.format_ms(clock.now())
    if _persist_failure(root, code, stamp):
        return
    key = root_key(root)
    with _PENDING_LOCK:
        entry = _PENDING.setdefault(key, {"write_failures": 0, "last_write_error": "",
                                          "last_failure_ts": ""})
        entry["write_failures"] += 1
        entry["last_write_error"] = code
        entry["last_failure_ts"] = stamp


def _same_hour(created_sec: int, moment: datetime) -> bool:
    created = datetime.fromtimestamp(created_sec, tz=timezone.utc)
    return created.strftime("%Y%m%d%H") == moment.strftime("%Y%m%d%H")


def _append_locked(logs: int, line: bytes) -> str:
    if len(line) > limits.MAX_LINE_BYTES:
        return "LOG_TOO_LARGE"
    moment = clock.now().astimezone(timezone.utc)
    now_sec = int(moment.timestamp())
    segments, _ignored, _bytes = scan_logs(logs)
    remaining: list[Segment] = []
    for segment in segments:
        if now_sec - segment.created_sec > limits.RETENTION_SECONDS:
            _unlink(logs, segment.name)
        else:
            remaining.append(segment)
    total = sum(segment.size for segment in remaining)
    cap = limits.MAX_TOTAL_BYTES
    segment_max = limits.MAX_SEGMENT_BYTES
    latest = remaining[-1] if remaining else None
    if (latest is not None and _same_hour(latest.created_sec, moment)
            and latest.size + len(line) <= segment_max
            and latest.size + len(line) <= cap):
        projected = total + len(line)
        while projected > cap and len(remaining) > 1:
            oldest = remaining.pop(0)
            _unlink(logs, oldest.name)
            projected -= oldest.size
        fd = os.open(latest.name, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC,
                     dir_fd=logs)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_ino != latest.ino or info.st_dev != latest.dev):
                raise LogPathUnsafe
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
            _write_all(fd, line)
        finally:
            os.close(fd)
        return ""
    created = moment.replace(microsecond=0)
    new_id = secrets.token_hex(8)
    header = marker_line(created, new_id)
    new_size = len(header) + len(line)
    if new_size > segment_max or new_size > cap:
        return "LOG_TOO_LARGE"
    projected = total + new_size
    while projected > cap and remaining:
        oldest = remaining.pop(0)
        _unlink(logs, oldest.name)
        projected -= oldest.size
    for _attempt in range(8):
        name = f"app-{created.strftime('%Y%m%dT%H%M%SZ')}-{new_id}.jsonl"
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                         | os.O_CLOEXEC, 0o600, dir_fd=logs)
        except FileExistsError:
            new_id = secrets.token_hex(8)
            header = marker_line(created, new_id)
            continue
        try:
            os.fchmod(fd, 0o600)
            _write_all(fd, header + line)
        except BaseException:
            os.close(fd)
            try:
                _unlink(logs, name)
            except OSError:
                pass
            raise
        os.close(fd)
        return ""
    return "LOG_WRITE_FAILED"


def append_line(root: Path, line: bytes) -> str:
    """Append one validated line under the shared per-project lock."""
    key = root_key(root)
    try:
        with _mutex_for(key):
            with logs_fd(root, create=True) as logs:
                if logs is None:  # pragma: no cover - create=True always opens a directory
                    return "LOG_PATH_UNSAFE"
                lock = _acquire_lock(logs)
                try:
                    return _append_locked(logs, line)
                finally:
                    _release_lock(lock)
    except LogPathUnsafe:
        return "LOG_PATH_UNSAFE"
    except LogUnavailable:
        return "LOG_UNAVAILABLE"
    except OSError:
        return "LOG_WRITE_FAILED"
    except Exception:
        return "LOG_WRITE_FAILED"


def sweep(root: Path) -> dict:
    result = {
        "ok": True, "errors": [], "removed": 0, "removed_bytes": 0,
        "removed_expired": 0, "removed_oversize": 0, "retained": 0, "managed_bytes": 0,
        "ignored_files": 0, "ignored_bytes": 0, "oldest_segment_ts": "",
        "newest_segment_ts": "", "max_bytes": limits.MAX_TOTAL_BYTES,
        "retention_days": limits.RETENTION_SECONDS // 86400,
    }
    try:
        key = root_key(root)
        with _mutex_for(key):
            with logs_fd(root, create=False) as logs:
                if logs is None:
                    return result
                try:
                    lock = _acquire_lock(logs)
                except LogPathUnsafe:
                    result["ok"] = False
                    result["errors"] = ["LOG_PATH_UNSAFE"]
                    return result
                except LogUnavailable:
                    result["ok"] = False
                    result["errors"] = ["LOG_UNAVAILABLE"]
                    return result
                try:
                    segments, ignored_files, ignored_bytes = scan_logs(logs)
                    result["ignored_files"] = ignored_files
                    result["ignored_bytes"] = ignored_bytes
                    moment = clock.now().astimezone(timezone.utc)
                    now_sec = int(moment.timestamp())
                    keep: list[Segment] = []
                    for segment in segments:
                        if now_sec - segment.created_sec > limits.RETENTION_SECONDS:
                            try:
                                _unlink(logs, segment.name)
                            except OSError:
                                result["errors"].append("LOG_CLEANUP_FAILED")
                                keep.append(segment)
                                continue
                            result["removed"] += 1
                            result["removed_expired"] += 1
                            result["removed_bytes"] += segment.size
                        else:
                            keep.append(segment)
                    total = sum(segment.size for segment in keep)
                    while total > limits.MAX_TOTAL_BYTES and keep:
                        oldest = keep[0]
                        try:
                            _unlink(logs, oldest.name)
                        except OSError:
                            result["errors"].append("LOG_CLEANUP_FAILED")
                            break
                        keep.pop(0)
                        total -= oldest.size
                        result["removed"] += 1
                        result["removed_oversize"] += 1
                        result["removed_bytes"] += oldest.size
                    result["retained"] = len(keep)
                    result["managed_bytes"] = total
                    if keep:
                        result["oldest_segment_ts"] = keep[0].created_iso
                        result["newest_segment_ts"] = keep[-1].created_iso
                except LogUnavailable as exc:
                    code = str(exc) or "LOG_UNAVAILABLE"
                    result["errors"].append(code if code in ("LOG_UNAVAILABLE", "LOG_DIR_TOO_LARGE")
                                            else "LOG_UNAVAILABLE")
                except LogPathUnsafe:
                    result["errors"].append("LOG_PATH_UNSAFE")
                except OSError:
                    result["errors"].append("LOG_UNAVAILABLE")
                finally:
                    _release_lock(lock)
    except LogPathUnsafe:
        result["errors"].append("LOG_PATH_UNSAFE")
    except LogUnavailable:
        result["errors"].append("LOG_UNAVAILABLE")
    except OSError:
        result["errors"].append("LOG_UNAVAILABLE")
    if result["errors"]:
        result["ok"] = False
    return result
