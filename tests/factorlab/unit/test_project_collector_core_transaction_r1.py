import shutil
import sqlite3
from contextlib import closing, contextmanager

import pytest
import test_project_collector_core_transaction_ports as ports

from factorlab.jobs.registry import Registry
from factorlab.production import collectors as api
from factorlab.runs import verify
from factorlab.six.studio import _bind

project, template = ports.project, ports.template
stage, observe, SPEC, CODE, PIN = ports.stage, ports.observe, ports.SPEC, ports.CODE, ports.PIN


@pytest.fixture
def bound(project):
    p, run = project
    state = p / "artifacts/state" / run
    _bind(state, verify(p), initialize=True)
    return p, run, Registry(state)


def test_bare(bound):
    p, run, registry = bound
    with registry._db() as db:
        db.execute("BEGIN IMMEDIATE")
        got = observe(stage, p, run, db)
        db.rollback()
    assert got == "SOURCE_INTEGRITY"


def test_swap(bound):
    p, run, registry = bound
    path = registry.path
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        path.rename(p / "old")
        with closing(sqlite3.connect(path)) as rival:
            rival.execute("BEGIN IMMEDIATE")
            got = observe(stage, p, run, db)
            db.rollback()
    assert got == "SOURCE_INTEGRITY" and not (p / ports.fixtures.PRE["script_path"]).exists()


def test_swapped_writer(bound):
    p, run, registry = bound
    path = registry.path
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO settings VALUES('ready','x','y')")
        path.rename(p / "old")
        shutil.copyfile(p / "old", path)
        with closing(sqlite3.connect(path)) as rival:
            rival.execute("BEGIN IMMEDIATE")
            got = observe(stage, p, run, db)
            db.rollback()
    assert got == "SOURCE_INTEGRITY" and not (p / ports.fixtures.PRE["script_path"]).exists()


def test_opening(bound):
    p, run, registry = bound

    @contextmanager
    def switched():
        registry.path.rename(p / "old")
        shutil.copyfile(p / "old", registry.path)
        with registry._db() as db:
            yield db

    def enter():
        with api.collector_database(p, run, switched):
            return "accepted"

    assert observe(enter) == "SOURCE_INTEGRITY"


def test_commit(bound):
    p, run, registry = bound

    def publish():
        with api.collector_database(p, run, registry._db) as db:
            db.execute("BEGIN IMMEDIATE")
            stage(p, run, db)
            registry.path.rename(p / "old")
            shutil.copyfile(p / "old", registry.path)

    got = observe(publish)
    with closing(sqlite3.connect(p / "old")) as old:
        table = old.execute(
            "SELECT 1 FROM sqlite_master WHERE name='collector_visibility'"
        ).fetchone()
    assert got == "SOURCE_INTEGRITY" and not table


def test_spill(bound):
    p, run, registry = bound
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        stage(p, run, db)
    with api.collector_database(p, run, registry._db) as db:
        db.execute("PRAGMA cache_size=2")
        db.execute("BEGIN IMMEDIATE")
        api.stage_collector(p, dict(SPEC, title="new"), CODE, run_id=run, tx=db)
        db.execute("INSERT INTO settings VALUES('x','y',zeroblob(200000))")
        detail = observe(api.get_collector, p, run, PIN)
        items = observe(api.list_collectors, p, run)
        db.rollback()
    assert (
        isinstance(detail, dict) and isinstance(items, list) and [x["pin"] for x in items] == [PIN]
    )


def test_ctime(bound):
    p, run, registry = bound
    import os

    with api.collector_database(p, run, registry._db) as db:
        db.execute("PRAGMA cache_size=2")
        db.execute("BEGIN IMMEDIATE")
        item = stage(p, run, db)
        db.execute("INSERT INTO settings VALUES('x','y',zeroblob(200000))")
        db.rollback()
    os.utime(registry.path, None)
    assert api.discard_staged_collector(p, PIN, run_id=run, stage_id=item["stage_id"])


def test_busy(bound):
    p, run, registry = bound
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        stage(p, run, db)
    with registry._db() as other:
        other.execute("BEGIN EXCLUSIVE")
        got = observe(api.get_collector, p, run, PIN)
    assert got == "COLLECTION_BUSY"
