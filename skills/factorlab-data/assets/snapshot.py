"""Strict local input boundary shared by the web and single-tick CSV adapters."""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
from io import StringIO
import json
import math
import os
from pathlib import Path
import tempfile

BAR_FIELDS = {
    "sid", "bar_end", "available_at", "open_at", "open_available_at",
    "open", "close", "volume", "execution_open", "split_ratio",
}


class SnapshotError(ValueError):
    """Only fixed identifiers may cross the CLI error boundary."""

    def __init__(self, public_code: str):
        self.public_code = public_code
        super().__init__(public_code)


def project_file(root: Path, relative: str, folders: tuple[str, ...], suffix: str) -> Path:
    if not isinstance(relative, str):
        raise ValueError("INVALID_PATH")
    name = Path(relative)
    if len(name.parts) != 2 or name.parts[0] not in folders or name.suffix != suffix:
        raise ValueError("INVALID_PATH")
    path = root / name
    if path.parent.is_symlink() or path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("INVALID_PATH")
    return path


def read_config(project: Path, relative: str, fields: set[str]) -> dict:
    def unique(pairs: list[tuple]) -> dict:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("DUPLICATE_KEY")
        return result

    path = project_file(project, relative, ("data", "configs"), ".json")
    config = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(config, dict) or config.keys() != fields:
        raise ValueError("INVALID_CONFIG")
    return config


def instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("INVALID_INSTANT")
    when = datetime.fromisoformat(value)
    if when.tzinfo is None:
        raise ValueError("NAIVE_INSTANT")
    return when.astimezone(timezone.utc)


def _rows(records: Iterable[list[str]], fields: set[str]) -> Iterator[dict[str, str]]:
    it = iter(records)
    names = next(it, [])
    if len(names) != len(fields) or set(names) != fields:
        raise ValueError("INVALID_HEADER")
    for values in it:
        yield dict(zip(names, values, strict=True))


def calendar(project: Path) -> dict[datetime, datetime]:
    path = project_file(project, "data/sessions.csv", ("data",), ".csv")
    sessions = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        for row in _rows(rows, {"open_at", "bar_end", "available_at"}):
            start = instant(row["open_at"])
            end = instant(row["bar_end"])
            if not instant(row["available_at"]) <= start < end or end in sessions:
                raise ValueError("INVALID_SESSION")
            sessions[end] = start
    return sessions


def _positive(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError("INVALID_PRICE")
    return number


def _opening(row: dict[str, str]) -> tuple[float, float, float]:
    return _positive(row["open"]), _positive(row["execution_open"]), _positive(row["split_ratio"])


def validate_bars(payload: bytes, sessions: dict[datetime, datetime], output: Path, *,
                  close: datetime | None = None, now: datetime | None = None) -> dict:
    records = csv.reader(StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    seen = set()
    opens = {}
    for row in _rows(records, BAR_FIELDS):
        sid = row["sid"]
        start = instant(row["open_at"])
        end = instant(row["bar_end"])
        known = instant(row["available_at"])
        if sessions.get(end) != start or instant(row["open_available_at"]) != start or known < end:
            raise ValueError("INVALID_CLOCK")
        if (close and end > close) or (now and known > now):
            raise ValueError("FUTURE_INPUT")
        key = (sid, end, known)
        if not sid.strip() or key in seen:
            raise ValueError("INVALID_KEY")
        seen.add(key)
        volume = row["volume"]
        if not volume.isascii() or not volume.isdecimal() or len(volume) > 19 or int(volume) >= 2**63:
            raise SnapshotError("INVALID_VOLUME")
        if row["close"]:
            _positive(row["close"])
        quote = _opening(row)
        if opens.setdefault((sid, start), quote) != quote:
            raise ValueError("CONFLICTING_OPEN")
    if not seen:
        raise ValueError("EMPTY_BARS")
    if output.exists():
        # New full snapshots may add sessions and revisions; previously collected
        # observations cannot silently vanish or acquire a different opening print.
        with output.open(encoding="utf-8-sig", newline="") as stream:
            previous = csv.DictReader(stream, strict=True)
            if set(previous.fieldnames or []) == BAR_FIELDS:
                for old in previous:
                    sid, end = old["sid"], instant(old["bar_end"])
                    old_quote = _opening(old)
                    if ((sid, end, instant(old["available_at"])) not in seen
                            or opens.get((sid, instant(old["open_at"]))) != old_quote):
                        raise ValueError("INCOMPLETE_HISTORY")
    return {"rows": len(seen), "sha256": sha256(payload).hexdigest()}


def atomic_write(path: Path, payload: bytes) -> None:
    staged = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(staged.name)
    try:
        with staged:
            staged.write(payload)
            staged.flush()
            os.fsync(staged.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def locked_output(project: Path, relative: str) -> Iterator[tuple[Path, Path]]:
    path = project_file(project, relative, ("data",), ".csv")
    if path.name.casefold() in {"sessions.csv", "membership.csv", "reports.csv"}:
        raise ValueError("PROTECTED_INPUT")
    state = project / "var" / "refresh"
    if state.parent.is_symlink() or state.is_symlink():
        raise ValueError("INVALID_STATE")
    # Lock the directory because atomic replacement changes bars.csv's inode.
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        receipt = state / (path.name + ".json")
        pending = receipt.with_suffix(".pending")
        if receipt.is_symlink() or pending.is_symlink():
            raise ValueError("INVALID_STATE")
        # Recovery is shared by both entry points so even an intervening web
        # refresh cannot erase the fact that a scheduled snapshot was committed.
        if pending.exists():
            payload = json.loads(pending.read_bytes())
            if path.exists() and sha256(path.read_bytes()).hexdigest() == payload["sha256"]:
                os.replace(pending, receipt)
            else:
                pending.unlink()
        yield path, receipt
    finally:
        os.close(fd)


def publish_bars(project: Path, relative: str, records: Iterable[list[str]]) -> dict:
    text = StringIO(newline="")
    csv.writer(text).writerows(records)
    payload = text.getvalue().encode("utf-8-sig")
    with locked_output(project, relative) as (path, _):
        receipt = validate_bars(payload, calendar(project), path)
        atomic_write(path, payload)
        return receipt
