"""Per-run L1 receipts. The only publication point is a committed release row."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from factorlab.project import digest

from .inputs import require, sha
from .versions import INVALID_DRAFT, SCOPE

SCHEMA = """
CREATE TABLE IF NOT EXISTS production_releases(
    revision INTEGER PRIMARY KEY, release_sha TEXT UNIQUE NOT NULL, meta TEXT NOT NULL,
    seal TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS production_sources(
    revision INTEGER PRIMARY KEY, source_id TEXT UNIQUE NOT NULL,
    spec TEXT NOT NULL, script_sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS production_calls(
    command_id TEXT PRIMARY KEY, model TEXT NOT NULL, skill TEXT NOT NULL, prompt_sha TEXT,
    state TEXT NOT NULL, cost_usd REAL
);
CREATE TABLE IF NOT EXISTS production_stops(
    actor TEXT NOT NULL, target TEXT NOT NULL, PRIMARY KEY(actor, target)
);
CREATE TABLE IF NOT EXISTS production_transfers(
    legacy_source_id TEXT PRIMARY KEY, pin TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS production_collector_revisions(
    revision INTEGER PRIMARY KEY, action TEXT NOT NULL, pin TEXT NOT NULL, UNIQUE(action, pin)
);
UPDATE production_calls SET state='interrupted' WHERE state='pending';
"""


def _parse(row: sqlite3.Row) -> dict:
    meta = json.loads(row["meta"])
    require(
        digest([row["revision"], meta]) == row["seal"]
        and meta["release"]["release_sha256"] == row["release_sha"]
        and sha(row["release_sha"]),
        INVALID_DRAFT,
    )
    return meta


def releases(db) -> list[dict]:
    return [
        _parse(row)["release"]
        for row in db.execute("SELECT * FROM production_releases ORDER BY revision")
    ]


def resolve(db, pin: str) -> dict:
    row = db.execute("SELECT * FROM production_releases WHERE release_sha=?", (pin,)).fetchone()
    require(row is not None, SCOPE)
    return _parse(row)


def revision(db) -> int:
    return db.execute(
        "SELECT max(coalesce((SELECT max(revision) FROM production_releases), 0),"
        " coalesce((SELECT max(revision) FROM production_sources), 0),"
        " coalesce((SELECT max(revision) FROM production_collector_revisions), 0))"
    ).fetchone()[0]


def expect_revision(db, expected: int) -> None:
    require(type(expected) is int)
    require(expected == revision(db), "STALE_REVISION")


def _verify_value(actual: object, expected: object) -> None:
    if actual != expected:
        raise sqlite3.DatabaseError("PRODUCTION_UNAVAILABLE")


def _verify_write(cursor: sqlite3.Cursor, row: sqlite3.Row | tuple | None, expected: tuple) -> None:
    if cursor.rowcount != 1:
        raise sqlite3.DatabaseError("PRODUCTION_UNAVAILABLE")
    _verify_value(None if row is None else tuple(row), expected)


def collector_revision(db, action: str, pin: str) -> tuple | None:
    row = db.execute(
        "SELECT revision,action,pin FROM production_collector_revisions WHERE action=? AND pin=?",
        (action, pin),
    ).fetchone()
    return None if row is None else tuple(row)


def advance_collector_revision(db, action: str, pin: str) -> None:
    existing = collector_revision(db, action, pin)
    if existing is not None:
        return
    expected = (revision(db) + 1, action, pin)
    cursor = db.execute("INSERT INTO production_collector_revisions VALUES(?,?,?)", expected)
    _verify_write(cursor, collector_revision(db, action, pin), expected)


def _source(row: sqlite3.Row) -> dict:
    spec = json.loads(row["spec"])
    require(digest([spec, row["script_sha256"]]) == row["source_id"], INVALID_DRAFT)
    return dict(source_id=row["source_id"], spec=spec, script_sha256=row["script_sha256"], collected=False)


def sources(db) -> list[dict]:
    return [_source(row) for row in db.execute("SELECT * FROM production_sources ORDER BY revision DESC")]


def source(db, pin: str) -> dict:
    row = db.execute("SELECT * FROM production_sources WHERE source_id=?", (pin,)).fetchone()
    require(row is not None, SCOPE)
    return _source(row)


def register_source(db, definition: dict) -> int:
    pin = definition["source_id"]
    current = revision(db)
    if db.execute("SELECT 1 FROM production_sources WHERE source_id=?", (pin,)).fetchone():
        source(db, pin)
        return current
    db.execute("INSERT INTO production_sources VALUES(?,?,?,?)", (
        current + 1, pin, json.dumps(definition["spec"]), definition["script_sha256"],
    ))
    db.execute("INSERT INTO changes VALUES(NULL,'production',?)", (pin,))
    return current + 1


def transfer_of(db, legacy_pin: str) -> str | None:
    row = db.execute(
        "SELECT pin FROM production_transfers WHERE legacy_source_id=?", (legacy_pin,)
    ).fetchone()
    return None if row is None else row["pin"]


def register_transfer(db, legacy_pin: str, pin: str) -> str:
    existing = transfer_of(db, legacy_pin)
    if existing is not None:
        require(existing == pin, "SOURCE_CONFLICT")
        return pin
    expected = (legacy_pin, pin)
    cursor = db.execute("INSERT INTO production_transfers VALUES(?,?)", expected)
    row = db.execute(
        "SELECT legacy_source_id,pin FROM production_transfers WHERE legacy_source_id=?", (legacy_pin,)
    ).fetchone()
    _verify_write(cursor, row, expected)
    advance_collector_revision(db, "transfer", legacy_pin)
    db.execute("INSERT INTO changes VALUES(NULL,'production',?)", (legacy_pin,))
    return pin


def register(db, revision: int, meta: dict) -> None:
    db.execute(
        "INSERT INTO production_releases VALUES(?,?,?,?)",
        (revision, meta["release"]["release_sha256"], json.dumps(meta), digest([revision, meta])),
    )
    db.execute("INSERT INTO changes VALUES(NULL,'production',?)", (meta["release"]["release_sha256"],))


def lookup(db, actor: str, key: str, checksum: str) -> dict | None:
    row = db.execute(
        "SELECT actor,request_sha,response FROM journal WHERE resource='production' AND command_id=?",
        (key,),
    ).fetchone()
    if row is None:
        return None
    require(row["actor"] == actor, SCOPE)
    require(row["request_sha"] == checksum, "IDEMPOTENCY_CONFLICT")
    response = json.loads(row["response"])
    if "error" in response:
        raise ValueError(response["error"])
    return response


def _journal_entry(db, key: str) -> sqlite3.Row | None:
    return db.execute(
        "SELECT at,resource,action,object_id,command_id,request_sha,response,actor "
        "FROM journal WHERE resource='production' AND command_id=?",
        (key,),
    ).fetchone()


def record(db, actor: str, key: str, checksum: str, action: str, obj: str, response: dict) -> None:
    expected = (
        datetime.now(timezone.utc).isoformat(), "production", action, obj,
        key, checksum, json.dumps(response), actor,
    )
    cursor = db.execute(
        "INSERT INTO journal(at,resource,action,object_id,command_id,request_sha,response,actor) "
        "VALUES(?,?,?,?,?,?,?,?)",
        expected,
    )
    _verify_write(cursor, _journal_entry(db, key), expected)
    db.execute("INSERT INTO changes VALUES(NULL,'records',?)", (checksum,))


def verify_collector_write(db, *, revision_row: tuple, latest_revision: int, transfer: tuple | None,
                           actor: str, key: str, checksum: str, action: str, pin: str,
                           result: dict) -> None:
    row = _journal_entry(db, key)
    receipt = ("production", action, pin, key, checksum, json.dumps(result), actor)
    _verify_value(None if row is None else tuple(row)[1:], receipt)
    _verify_value(collector_revision(db, *revision_row[1:]), revision_row)
    _verify_value(revision(db), latest_revision)
    if transfer is not None:
        legacy_pin, collector_pin = transfer
        _verify_value(transfer_of(db, legacy_pin), collector_pin)


def stopped(db, actor: str, target: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM production_stops WHERE actor=? AND target=?", (actor, target)
        ).fetchone()
        is not None
    )


def cancel(db, actor: str, target: str) -> None:
    row = db.execute(
        "SELECT actor,action FROM journal WHERE resource='production' AND command_id=?", (target,)
    ).fetchone()
    require(not row or (row["actor"] == actor and row["action"] == "generate"), SCOPE)
    db.execute("INSERT OR IGNORE INTO production_stops VALUES(?,?)", (actor, target))


def claim(db, actor, key, checksum, model, skill_pin) -> None:
    # A crash past this commit is ambiguous, so identical requests never call out a second time.
    record(db, actor, key, checksum, "generate", "", {"error": "PRODUCTION_UNKNOWN"})
    db.execute(
        "INSERT INTO production_calls VALUES(?,?,?,NULL,'pending',NULL)", (key, digest(model), skill_pin)
    )


def finish(db, key: str, response: dict, cost: float | None = None) -> None:
    # Raw messages, CSV, model output and previews never enter the persistent operation log.
    receipt = {k: v for k, v in response.items() if k not in ("preview", "answer")}
    obj = response.get("preview", {}).get("draft_id", "")
    if obj:
        receipt["draft_id"] = obj
    previous = _journal_entry(db, key)
    if previous is None:
        raise sqlite3.DatabaseError("PRODUCTION_UNAVAILABLE")
    encoded = json.dumps(receipt)
    expected = (*tuple(previous)[:3], obj, key, previous["request_sha"], encoded, previous["actor"])
    cursor = db.execute(
        "UPDATE journal SET response=?,object_id=? WHERE resource='production' AND command_id=?",
        (encoded, obj, key),
    )
    _verify_write(cursor, _journal_entry(db, key), expected)
    db.execute(
        "UPDATE production_calls SET state=?,cost_usd=? WHERE command_id=?",
        (response.get("status", "failed"), cost, key),
    )
    db.execute("INSERT INTO changes VALUES(NULL,'records',?)", (digest(receipt),))
