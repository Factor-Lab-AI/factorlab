"""Crash-recoverable journal for locally injected, deterministic replay jobs."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path


def _encode(value: object) -> str:
    try:
        text = json.dumps(
            value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")
        )
        if json.loads(text) != value:
            raise ValueError("lossy encoding")
        return text
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("INVALID_JSON") from exc


def _sha(text: str) -> str:
    try:
        return hashlib.sha256(text.encode()).hexdigest()
    except AttributeError as exc:
        raise ValueError("JOURNAL_CORRUPT") from exc


def _id(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("INVALID_REQUEST_ID")
    return value


def _report(response: dict, request_id: str, sha: str) -> str:
    if not isinstance(response, dict) or not {"request_id", "request_sha256"}.intersection(response):
        raise ValueError("UNBOUND_REPORT")
    if (
        response.get("request_id", request_id) != request_id
        or response.get("request_sha256", sha) != sha
    ):
        raise ValueError("REPORT_MISMATCH")
    if response.get("ok", True) is not True or str(response.get("status", "completed")).lower() not in {
        "completed",
        "success",
        "ok",
        "done",
    }:
        raise ValueError("REPLAY_FAILED")
    return _encode(response)


def _index(db: sqlite3.Connection) -> str:
    # Detect removal or replacement of entire rows, including pending work.
    rows = db.execute("SELECT request_id,request_sha256,report_sha256 FROM replay ORDER BY request_id")
    return _sha(_encode([list(row) for row in rows]))


def _seal(db: sqlite3.Connection) -> None:
    db.execute("UPDATE binding SET jobs_sha256=?", (_index(db),))


def _validate(db: sqlite3.Connection, binding: str) -> None:
    meta = db.execute("SELECT binding_json,binding_sha256,jobs_sha256 FROM binding").fetchall()
    if len(meta) != 1 or meta[0][1] != _sha(meta[0][0]) or meta[0][2] != _index(db):
        raise ValueError("JOURNAL_CORRUPT")
    if meta[0][0] != binding:
        raise ValueError("BINDING_CONFLICT")
    for rid, req, digest, report, report_sha in db.execute(
        "SELECT request_id,request_json,request_sha256,report_json,report_sha256 FROM replay"
    ):
        if _sha(req) != digest:
            raise ValueError("JOURNAL_CORRUPT")
        data = json.loads(req)
        if not isinstance(data, dict) or data.get("request_id") != rid or _encode(data) != req:
            raise ValueError("JOURNAL_CORRUPT")
        if report is not None:
            if _sha(report) != report_sha or _report(json.loads(report), rid, digest) != report:
                raise ValueError("JOURNAL_CORRUPT")
        elif report_sha is not None:
            raise ValueError("JOURNAL_CORRUPT")


def _create(db: sqlite3.Connection, binding: str) -> None:
    db.execute(
        "CREATE TABLE replay(request_id TEXT PRIMARY KEY NOT NULL, request_json TEXT NOT NULL,"
        "request_sha256 TEXT NOT NULL,report_json TEXT,report_sha256 TEXT)"
    )
    db.execute(
        "CREATE TABLE binding(binding_json TEXT NOT NULL,binding_sha256 TEXT NOT NULL,"
        "jobs_sha256 TEXT NOT NULL)"
    )
    db.execute("INSERT INTO binding VALUES(?,?,?)", (binding, _sha(binding), _index(db)))


def _lookup(db: sqlite3.Connection, rid: str) -> tuple | None:
    return db.execute(
        "SELECT request_json,report_json FROM replay WHERE request_id=?", (rid,)
    ).fetchone()


class ReplayJournal:
    """Freeze each request before execution. Retry pending jobs after interruption.

    The callback must tolerate a retry if the process dies before its commit.
    All journal instances serialize callback execution via the SQLite writer lock.
    """

    def __init__(self, path: Path, binding: dict, replay: Callable[[dict], dict]) -> None:
        if not isinstance(binding, dict) or not binding or not callable(replay):
            raise ValueError("INVALID_BINDING")
        self._binding = _encode(binding)
        self._replay = replay
        path = Path(path).absolute()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._uri = path.as_uri()
        with self._transaction(create=not path.exists()):
            pass

    @contextmanager
    def _transaction(self, *, create: bool = False, write: bool = True) -> Iterator[sqlite3.Connection]:
        uri = self._uri + ("?mode=rwc" if create else "?mode=rw")
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=30)) as db, db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if create and not db.execute("SELECT 1 FROM sqlite_schema").fetchone():
                    _create(db, self._binding)
                _validate(db, self._binding)
                yield db
        except sqlite3.Error as exc:
            raise ValueError("JOURNAL_UNAVAILABLE") from exc

    def completed(self, request_id: str) -> tuple[dict, dict]:
        """Return detached copies, or raise KeyError for missing and pending requests."""
        with self._transaction(write=False) as db:
            row = _lookup(db, _id(request_id))
            if row is None or row[1] is None:
                raise KeyError(request_id)
            return json.loads(row[0]), json.loads(row[1])

    def __call__(self, request: dict) -> dict:
        rid = _id(request.get("request_id") if isinstance(request, dict) else None)
        frozen = _encode(request)
        sha = _sha(frozen)
        with self._transaction() as db:
            row = _lookup(db, rid)
            if row is None:
                db.execute("INSERT INTO replay VALUES(?,?,?,NULL,NULL)", (rid, frozen, sha))
                _seal(db)
            elif row[0] != frozen:
                raise ValueError("REQUEST_CONFLICT")
            elif row[1] is not None:
                return json.loads(row[1])

        # Another writer may have completed the exact request between transactions.
        with self._transaction() as db:
            row = _lookup(db, rid)
            if row is None or row[0] != frozen:
                raise ValueError("JOURNAL_CORRUPT")
            if row[1] is not None:
                return json.loads(row[1])
            detached = json.loads(frozen)
            report = _report(self._replay(detached), rid, sha)
            if _encode(detached) != frozen:
                raise ValueError("REQUEST_MUTATED")
            db.execute(
                "UPDATE replay SET report_json=?,report_sha256=? WHERE request_id=?",
                (report, _sha(report), rid),
            )
            _seal(db)
            return json.loads(report)
