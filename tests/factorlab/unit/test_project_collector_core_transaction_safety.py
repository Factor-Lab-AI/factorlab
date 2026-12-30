import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing

import test_project_collector_core_transaction_ports as ports

from factorlab.production import collectors as api

active, project, template = ports.active, ports.project, ports.template
stage, observe, SPEC, PIN, CODE = ports.stage, ports.observe, ports.SPEC, ports.PIN, ports.CODE


def test_wrong_pin(active):
    p, run, db = active
    token = stage(*active)["stage_id"]
    db.rollback()
    assert not api.discard_staged_collector(p, PIN, run_id=None, stage_id=token)


def test_missing_marker(active):
    p, run, db = active
    first = stage(*active)
    db.commit()
    db.execute("DROP TABLE collector_visibility")
    db.commit()
    assert not api.discard_staged_collector(p, PIN, run_id=run, stage_id=first["stage_id"])


def test_dirty_tx(active):
    p, run, db = active
    db.rollback()
    db.execute("BEGIN")
    with closing(sqlite3.connect(p / "artifacts/state" / run / "studio.sqlite")) as rival:
        rival.execute("BEGIN IMMEDIATE")
        value = observe(stage, *active)
    assert value == "SOURCE_INTEGRITY" and not (p / ports.fixtures.PRE["script_path"]).exists()


def test_discard_active(active):
    p, run, db = active
    result = stage(*active)
    assert (
        not api.discard_staged_collector(p, PIN, run_id=run, stage_id=result["stage_id"])
        and (p / result["script_path"]).is_file()
    )


def test_marker_rejected(active):
    p, run, db = active
    db.execute(
        "CREATE TABLE collector_visibility(pin TEXT PRIMARY KEY,stage_id TEXT NOT NULL,binding TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TRIGGER ignore_marker BEFORE INSERT ON collector_visibility BEGIN SELECT RAISE(IGNORE); END"
    )
    assert observe(stage, *active) == "SOURCE_INTEGRITY" and db.in_transaction


def test_marker_before_files(active):
    p, run, db = active
    db.execute(
        "CREATE TABLE collector_visibility(pin TEXT PRIMARY KEY,stage_id TEXT NOT NULL,binding TEXT NOT NULL)"
    )
    db.execute("INSERT INTO collector_visibility VALUES (?,?,?)", (PIN, "stale", "stale"))
    assert (
        observe(stage, *active) == "SOURCE_INTEGRITY"
        and not (p / ports.fixtures.PRE["script_path"]).exists()
    )


def test_exact_token(active):
    p, run, db = active
    result = stage(*active)
    row = db.execute("SELECT * FROM collector_visibility WHERE pin=?", (PIN,)).fetchone()
    assert result["stage_id"] in tuple(row)


def test_cli_and_crash(active):
    p, run, db = active
    db.rollback()
    helper = """import json,os,sqlite3,sys
from pathlib import Path
from factorlab.production.collectors import stage_collector,collector_database
root,run,spec,code=json.loads(sys.stdin.read())
factory=lambda:sqlite3.connect(Path(root)/'artifacts/state'/run/'studio.sqlite')
with collector_database(Path(root),run,factory) as db:
    db.execute('BEGIN IMMEDIATE')
    item=stage_collector(Path(root),spec,code,run_id=run,tx=db)
    print(item['pin'],flush=True)
    os._exit(73)
"""
    crash = subprocess.run(
        [sys.executable, "-B", "-c", helper],
        text=True,
        capture_output=True,
        input=json.dumps([str(p), run, SPEC, CODE]),
        timeout=30,
    )
    assert crash.returncode == 73 and crash.stdout.strip() == PIN

    def cli():
        return subprocess.run(
            [sys.executable, "-B", "-m", "factorlab", "collect", PIN, "--project", str(p)],
            text=True,
            capture_output=True,
            timeout=30,
        )

    hidden = cli()
    assert hidden.returncode and "SOURCE_NOT_FOUND" in hidden.stderr + hidden.stdout
    db.execute("BEGIN IMMEDIATE")
    before = (db.row_factory, db.isolation_level)
    result = stage(*active)
    assert db.in_transaction and before == (db.row_factory, db.isolation_level)
    db.execute("INSERT INTO settings VALUES(?,?,?)", ("test", "collector", PIN))
    assert not api.list_collectors(p, run)
    db.commit()
    visible = cli()
    assert visible.returncode == 0 and json.loads(visible.stdout)["collected"]
    assert not api.discard_staged_collector(p, PIN, run_id=run, stage_id=result["stage_id"])
    db.execute("BEGIN IMMEDIATE")
    assert stage(*active) == dict(api.get_collector(p, run, PIN), stage_id=None)


def test_legacy(active):
    p, run, db = active
    api.save_collector(p, SPEC, CODE)
    old = api.get_collector(p, run, PIN)
    assert stage(*active) == dict(old, stage_id=None)
    db.rollback()
    assert api.get_collector(p, run, PIN) == old
    assert not api.discard_staged_collector(p, PIN, run_id=run, stage_id=None)


def test_discard_swap(active, monkeypatch):
    p, run, db = active
    item = stage(*active)
    db.rollback()
    script = p / item["script_path"]
    unlink = os.unlink

    def swap(name, *args, **kwargs):
        unlink(name, *args, **kwargs)
        if name == "receipt.json":
            script.rename(p / "old")
            script.write_text("external")

    monkeypatch.setattr(os, "unlink", swap)
    result = api.discard_staged_collector(p, PIN, run_id=run, stage_id=item["stage_id"])
    assert not result and script.read_text() == "external"


def test_competing_connection(active):
    from concurrent.futures import ThreadPoolExecutor

    p, run, db = active
    staged = stage(*active)

    def direct():
        return observe(api.save_collector, p, SPEC, CODE)

    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(direct).result(timeout=5) == "COLLECTION_BUSY"
        assert pool.submit(api.list_collectors, p, run).result(timeout=5) == []
        db.commit()
        assert pool.submit(direct).result(timeout=5) == PIN
    assert not api.discard_staged_collector(p, PIN, run_id=run, stage_id=staged["stage_id"])


def test_rollback_old_token(active):
    p, run, db = active
    first = stage(*active)
    db.rollback()
    db.execute("BEGIN IMMEDIATE")
    second = stage(*active)
    db.rollback()
    assert not api.discard_staged_collector(p, PIN, run_id=run, stage_id=first["stage_id"])
    assert api.discard_staged_collector(p, PIN, run_id=run, stage_id=second["stage_id"])


def test_wrong_context(active):
    p, run, db = active
    assert observe(stage, p, run, None) == "SOURCE_INTEGRITY"
    assert observe(stage, p, "0" * 64, db) == "SOURCE_INTEGRITY"
    assert not (p / ports.fixtures.PRE["script_path"]).exists()


def test_read_integrity(active):
    p, run, db = active
    result = stage(*active)
    db.commit()
    db.execute("UPDATE collector_visibility SET stage_id='other'")
    db.commit()
    assert observe(api.get_collector, p, run, PIN) == "SOURCE_NOT_FOUND"
    assert not api.discard_staged_collector(p, PIN, run_id=run, stage_id=result["stage_id"])


def test_uncertain_cleanup(active):
    p, run, db = active
    token = stage(*active)["stage_id"]
    db.rollback()
    state = p / "artifacts/state" / run
    registration = state / "production/collectors" / PIN / "receipt.json"
    old = registration.rename(p / "old")
    registration.write_bytes(old.read_bytes())
    assert not api.discard_staged_collector(p, PIN, run_id=run, stage_id=token)
    assert registration.exists()


def test_corrupt_published(active):
    p, run, db = active
    result = stage(*active)
    db.commit()
    (p / result["script_path"]).write_text("changed")
    assert observe(api.list_collectors, p, run) == "SOURCE_INTEGRITY"


def test_claim_io_failure(active, monkeypatch):
    p, run, db = active
    stage(*active)
    db.rollback()
    connect = sqlite3.connect

    class Fault(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == "BEGIN IMMEDIATE":
                error = sqlite3.OperationalError("synthetic")
                error.sqlite_errorcode = sqlite3.SQLITE_IOERR
                raise error
            return super().execute(sql, *args)

    def inject(*args, **kwargs):
        return connect(*args, factory=Fault, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", inject)
    assert observe(api.save_collector, p, SPEC, CODE) == "SOURCE_INTEGRITY"
    assert observe(api.get_collector, p, run, PIN) == "SOURCE_NOT_FOUND"
