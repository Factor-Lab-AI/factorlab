"""Standalone collector snapshots, separate from L1 research releases."""
from contextlib import closing, suppress
import os
import re
from uuid import uuid4
import json
import sqlite3

from factorlab.io.artifacts import DB, MANIFEST
from . import store
from .output import validate, validate_stored
from .schema import CollectorError, canonical, digest, require

CORRUPT = "ARTIFACT_INTEGRITY"
MAX_SNAPSHOT = 100 << 20


def ddl(spec):
    fields = spec["columns"]
    definition = ", ".join(f'"{c["name"]}" {c["type"]}' for c in fields)
    return f'CREATE TABLE "{spec["table"]}" ({definition})'


def database(spec, rows):
    fields = spec["columns"]
    marks = ", ".join("?" for _ in fields)
    table = spec["table"]
    def value(row, column):
        raw = row[column["name"]]
        return float(raw) if column["type"] == "REAL" and raw is not None else raw

    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(ddl(spec))
        db.executemany(f'INSERT INTO "{table}" VALUES ({marks})',
                       ([value(row, c) for c in fields] for row in rows))
        db.commit()
        return db.serialize()


def publish(ctx, fd, receipt, rows, at):
    spec = receipt["spec"]
    start, end = validate(spec, rows)
    data = database(spec, rows)
    _, preview = ctx.load(fd, receipt["pin"])
    manifest = dict(spec=spec, source_id=receipt["pin"], start=start, end=end, owner=ctx.owner, run_id=ctx.run, pin=receipt["pin"],
                    script_sha256=preview["script_sha256"], table=spec["table"],
                    columns=spec["columns"], row_count=len(rows), file_sha256=digest(data))
    raw = canonical(manifest)
    require(len(data) + len(raw) <= MAX_SNAPSHOT, "INVALID_OUTPUT")
    release = digest(raw)
    history = list(receipt["releases"])
    for entry in history:
        if entry["release_sha256"] == release:
            checked(ctx, fd, receipt, entry)
            history.remove(entry)
            return history + [entry]
    updated = history + [dict(owner=ctx.owner, source_id=receipt["pin"],
                              release_sha256=release, collected_at=at)]
    try:
        os.stat(release, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        checked(ctx, fd, receipt, updated[-1])
        return updated
    stage = ".stage-" + uuid4().hex
    os.mkdir(stage, 0o700, dir_fd=fd)
    try:
        with store.directory(fd, stage) as target:
            store.write(target, DB, data)
            store.write(target, MANIFEST, raw)
            with store.boundary(CORRUPT):
                require(store.read(target, DB, MAX_SNAPSHOT - len(raw)) == data, CORRUPT)
                require(store.read(target, MANIFEST) == raw, CORRUPT)
            ctx.check()
            store.move_new(fd, stage, release)
            os.fsync(fd)
    finally:
        with suppress(FileNotFoundError), store.directory(fd, stage) as temp:
            for name in (DB, MANIFEST):
                with suppress(FileNotFoundError):
                    os.unlink(name, dir_fd=temp)
            os.rmdir(stage, dir_fd=fd)
    return updated


def inspect(fd, entry, spec, page=None, size=None):
    release = entry["release_sha256"]
    require(isinstance(release, str) and re.fullmatch("[0-9a-f]{64}", release), CORRUPT)
    with store.boundary(CORRUPT), store.directory(fd, entry["release_sha256"]) as target:
        raw = store.read(target, MANIFEST)
        require(digest(raw) == entry["release_sha256"], CORRUPT)
        doc = json.loads(raw)
        binding = digest(canonical(dict(spec=spec, script_sha256=doc["script_sha256"])))
        require(binding == entry["source_id"] == doc["source_id"] == doc["pin"], CORRUPT)
        require(canonical(doc["spec"]) == canonical(spec)
                and doc["table"] == spec["table"] and doc["columns"] == spec["columns"], CORRUPT)
        data = store.read(target, DB, MAX_SNAPSHOT - len(raw))
    with store.boundary(CORRUPT), closing(sqlite3.connect(":memory:")) as db:
        require(digest(data) == doc["file_sha256"], CORRUPT)
        db.deserialize(data)
        schema = db.execute("SELECT sql FROM sqlite_master").fetchmany(2)
        require(schema == [(ddl(spec),)], CORRUPT)
        count = db.execute(f'SELECT COUNT(*) FROM "{spec["table"]}"').fetchone()[0]
        require(type(doc["row_count"]) is int and count == doc["row_count"], CORRUPT)
        require(0 < count <= 100000, CORRUPT)
        db.row_factory = sqlite3.Row
        rows = [dict(r) for r in db.execute(f'SELECT * FROM "{spec["table"]}" LIMIT 100001')]
        try:
            bounds = validate_stored(spec, rows)
        except CollectorError:
            raise CollectorError(CORRUPT) from None
        require((doc["start"], doc["end"]) == bounds, CORRUPT)
        if page is None:
            return doc
        offset = (page - 1) * size
        return doc, rows[offset:offset + size]


def checked(ctx, fd, receipt, entry, page=None, size=None):
    require(entry["owner"] == ctx.owner and entry["source_id"] == receipt["pin"], CORRUPT)
    result = inspect(fd, entry, receipt["spec"], page, size)
    doc = result if page is None else result[0]
    require(doc["run_id"] == ctx.run and doc["owner"] == ctx.owner, CORRUPT)
    return result


def latest(ctx, fd, receipt, entry):
    doc = checked(ctx, fd, receipt, entry)
    base = f'artifacts/state/{ctx.run}/production/collectors/{receipt["pin"]}/{entry["release_sha256"]}'
    return dict(files=[f"{base}/{DB}", f"{base}/{MANIFEST}"],
                release_sha256=entry["release_sha256"], table=doc["table"],
                start=doc["start"], end=doc["end"],
                columns=doc["columns"], row_count=doc["row_count"], collected_at=entry["collected_at"])
