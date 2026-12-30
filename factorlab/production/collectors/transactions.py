"""Collector publication in the caller's run-state transaction."""

import json
import os
import sqlite3
import stat
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Callable, ContextManager, Iterator, NamedTuple

from . import store
from .schema import canonical, digest


def stage_collector(
    project: Path, spec: dict, code: str, *, run_id: str, tx: sqlite3.Connection
) -> dict:
    with store.boundary():
        store.require(
            type(tx) is sqlite3.Connection
            and _active.get() is not None
            and _active.get().db is tx
            and tx.in_transaction
            and type(run_id) is str,
            store.INTEGRITY,
        )
    preview = store.preview_collector(spec, code)
    pin = preview["pin"]
    with store.context(project, run_id) as ctx:
        store.require(_active.get().identity == _identity(ctx), store.INTEGRITY)
        store.require(
            tx.execute("PRAGMA database_list").fetchone()[2] == str(database(ctx)), store.INTEGRITY
        )
        with closing(
            sqlite3.connect(database(ctx).as_uri() + "?mode=rw&cache=private", uri=True, timeout=0)
        ) as probe:
            try:
                probe.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                store.require(exc.sqlite_errorcode == sqlite3.SQLITE_BUSY, store.INTEGRITY)
            else:
                raise store.CollectorError(store.INTEGRITY)
        # Busy alone may be a rival. Require this connection to own the
        # main writer before creating any project material.
        tx.execute("SELECT count(*) FROM main.sqlite_master").fetchone()
        tx.execute(
            "CREATE TABLE IF NOT EXISTS main.collector_visibility(pin TEXT PRIMARY KEY, stage_id TEXT NOT NULL, binding TEXT NOT NULL)"
        )
        tx.execute("DELETE FROM main.collector_visibility WHERE 0")
        return _stage(ctx, pin, preview, tx)


def _stage(ctx, pin, preview, tx):
    with (
        store.source(ctx, pin, writer=True, create=True) as fd,
        ctx.scripts(pin, create=True) as folder,
    ):
        if marker(tx, pin) is not None:
            store.require("receipt.json" in os.listdir(fd), store.INTEGRITY)
        old = None
        created = "collect.py" not in os.listdir(folder)
        if created and "receipt.json" in os.listdir(fd):
            _recover_script(ctx, fd, folder, preview, tx)
        store.ensure_script(ctx, fd, folder, preview)
        if "receipt.json" in os.listdir(fd):
            old, _ = ctx.load(fd, pin, staged=True)
            if "stage_id" not in old or published(ctx, old):
                return dict(store.detail(ctx, fd, pin), stage_id=None)
            store.require(
                not old["releases"] and old["last_attempt"] is None and marker(tx, pin) is None,
                store.INTEGRITY,
            )
        token = store.uuid4().hex
        receipt = dict(
            pin=pin,
            spec=preview["spec"],
            last_attempt=None,
            releases=[],
            stage_id=token,
            created_script=created,
        )
        if "receipt.json" in os.listdir(fd):
            store.write(fd, "receipt.json", ctx.envelope(receipt), replace=True)
        else:
            ctx.commit(fd, receipt)
        ctx.load(fd, pin, staged=True)
        stage_id = proof(ctx, receipt, fd, folder, _active.get().schema)
        seal = digest(canonical([binding(ctx, receipt), stage_id]))
        try:
            tx.execute(
                "INSERT INTO main.collector_visibility(pin,stage_id,binding) VALUES(?,?,?)",
                (pin, stage_id, seal),
            )
            store.require(marker(tx, pin) == (stage_id, seal), store.INTEGRITY)
        except (sqlite3.Error, store.CollectorError):
            if marker(tx, pin) is None:
                _undo(ctx, fd, folder, receipt, stage_id, _active.get().schema, old)
            raise
        return dict(
            preview,
            stage_id=stage_id,
            status="saved",
            collected=False,
            latest=None,
            last_attempt=None,
        )


def binding(ctx, receipt):
    return digest(
        canonical([str(ctx.root), ctx.owner, ctx.run, receipt["pin"], receipt["stage_id"]])
    )


def database(ctx):
    with store.directory(ctx.fd, "artifacts", "state", ctx.run) as folder:
        for leaf in (
            "studio.sqlite",
            "studio.sqlite-wal",
            "studio.sqlite-shm",
            "studio.sqlite-journal",
        ):
            if leaf == "studio.sqlite" or leaf in os.listdir(folder):
                info = os.stat(leaf, dir_fd=folder, follow_symlinks=False)
                store.require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, store.INTEGRITY)
        expected = {k: ctx.verified.summary[k] for k in ("project_id", "run_id", "releases")}
        store.require(json.loads(store.read(folder, "binding.json")) == expected, store.INTEGRITY)
    return ctx.root / "artifacts/state" / ctx.run / "studio.sqlite"


def marker(db, pin):
    if db.execute(
        "SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='collector_visibility'"
    ).fetchone():
        row = db.execute(
            "SELECT stage_id,binding FROM main.collector_visibility WHERE pin=?", (pin,)
        ).fetchone()
        if row:
            return tuple(row)


def published(ctx, receipt):
    try:
        with closing(
            sqlite3.connect(database(ctx).as_uri() + "?mode=ro&cache=private", uri=True, timeout=0)
        ) as db:
            row = marker(db, receipt["pin"])
            return row is not None and row[1] == digest(canonical([binding(ctx, receipt), row[0]]))
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise store.CollectorError("COLLECTION_BUSY") from None
        raise


def discard_staged_collector(project: Path, pin: str, *, run_id: str, stage_id: str | None) -> bool:
    if type(stage_id) is not str or not stage_id or type(run_id) is not str:
        return False
    try:
        with (
            store.context(project, run_id) as ctx,
            closing(
                sqlite3.connect(
                    database(ctx).as_uri() + "?mode=rw&cache=private", uri=True, timeout=0
                )
            ) as db,
        ):
            db.execute("BEGIN IMMEDIATE")
            if marker(db, pin) is not None:
                return False
            with store.source(ctx, pin, writer=True) as fd, ctx.scripts(pin) as folder:
                receipt, _ = ctx.load(fd, pin, staged=True)
                return _undo(ctx, fd, folder, receipt, stage_id, _schema(db))
    except store.CollectorError:
        return False


def fingerprint(parent, name):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    store.require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, store.INTEGRITY)
    return [info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns]


def proof(ctx, receipt, fd, folder, schema):
    state = database(ctx).stat()
    return digest(
        canonical(
            [
                binding(ctx, receipt),
                state.st_dev,
                state.st_ino,
                schema,
                fingerprint(fd, "receipt.json"),
                fingerprint(folder, "collect.py"),
            ]
        )
    )


def claim_local(ctx, fd, receipt, *, restore=None):
    if published(ctx, receipt):
        store.require(restore is None, store.INTEGRITY)
        return
    with closing(
        sqlite3.connect(database(ctx).as_uri() + "?mode=rw&cache=private", uri=True, timeout=0)
    ) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise store.CollectorError("COLLECTION_BUSY") from None
            raise
        pin = receipt["pin"]
        store.require(
            marker(db, pin) is None and not receipt["releases"] and receipt["last_attempt"] is None,
            store.INTEGRITY,
        )
        ctx.bound(fd, pin)
        if restore is not None:
            folder, preview = restore
            _recover_script(ctx, fd, folder, preview, db)
            store.ensure_script(ctx, fd, folder, preview)
        del receipt["stage_id"], receipt["created_script"]
        store.write(fd, "receipt.json", ctx.envelope(receipt), replace=True)


class _Session(NamedTuple):
    db: sqlite3.Connection
    identity: tuple
    schema: int


_active = ContextVar("collector_db", default=None)


@contextmanager
def _factory_queries() -> Iterator[None]:
    """Translate only our own lock errors, never the caller's transaction body."""
    try:
        yield
    except sqlite3.OperationalError as exc:
        if getattr(exc, "sqlite_errorcode", 0) & 255 in (
            sqlite3.SQLITE_BUSY,
            sqlite3.SQLITE_LOCKED,
        ):
            raise store.CollectorError("COLLECTION_BUSY") from None
        raise


@contextmanager
def collector_database(
    project: Path, run_id: str, db_factory: Callable[[], ContextManager[sqlite3.Connection]]
) -> Iterator[sqlite3.Connection]:
    """Pin the main file around the factory's transaction, leaving rollback to its owner."""

    with store.context(project, run_id) as ctx:
        identity = _identity(ctx)
    with db_factory() as db:
        with store.context(project, run_id) as ctx, _factory_queries():
            store.require(
                type(db) is sqlite3.Connection
                and not db.in_transaction
                and identity == _identity(ctx)
                and db.execute("PRAGMA database_list").fetchone()[2] == str(database(ctx)),
                store.INTEGRITY,
            )
            # In rollback journal mode spilling dirty pages blocks independent readers.
            db.execute("PRAGMA cache_spill=OFF")
        with _factory_queries():
            schema = _schema(db)
        token = _active.set(_Session(db, identity, schema))
        try:
            yield db
            if db.in_transaction:
                with store.context(project, run_id) as ctx, _factory_queries():
                    store.require(identity == _identity(ctx), store.INTEGRITY)
        finally:
            _active.reset(token)


def _identity(ctx):
    info = database(ctx).stat(follow_symlinks=False)
    return (ctx.root, ctx.owner, ctx.run, info.st_dev, info.st_ino)


def _schema(db):
    return db.execute("PRAGMA main.schema_version").fetchone()[0]


def _recover_script(ctx, fd, folder, preview, db):
    pin = preview["pin"]
    old = ctx.read_receipt(fd, pin)
    store.require(
        old.get("stage_id")
        and old["pin"] == pin
        and old["spec"] == preview["spec"]
        and not old["releases"]
        and old["last_attempt"] is None
        and marker(db, pin) is None,
        store.INTEGRITY,
    )
    store.write(folder, "collect.py", preview["script"].encode())


def _undo(ctx, fd, folder, receipt, stage_id, schema, old=None):
    pin = receipt["pin"]
    ctx.bound(fd, pin)
    script = fingerprint(folder, "collect.py")
    if "stage_id" not in receipt or proof(ctx, receipt, fd, folder, schema) != stage_id:
        return False
    if old is None:
        os.unlink("receipt.json", dir_fd=fd)
    else:
        store.write(fd, "receipt.json", ctx.envelope(old), replace=True)
    if receipt["created_script"]:
        with ctx.scripts(pin) as current:
            if not os.path.sameopenfile(current, folder) or script != fingerprint(
                current, "collect.py"
            ):
                return False
            os.unlink("collect.py", dir_fd=current)
    return True
