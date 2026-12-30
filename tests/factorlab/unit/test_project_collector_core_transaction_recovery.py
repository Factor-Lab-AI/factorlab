import test_project_collector_core_transaction_r1 as base

from factorlab.production import collectors as api

bound, project, template = base.bound, base.project, base.template
observe, stage, CODE, SPEC, PIN = base.observe, base.stage, base.CODE, base.SPEC, base.PIN


def orphan(p, run, registry):
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        item = stage(p, run, db)
        db.rollback()
    (p / item["script_path"]).unlink()
    return item


def test_orphan_stage(bound):
    p, run, registry = bound
    old = orphan(*bound)
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        result = observe(stage, p, run, db)
    assert (
        isinstance(result, dict)
        and result["stage_id"] != old["stage_id"]
        and api.get_collector(p, run, PIN)["script"] == CODE
    )


def test_orphan_local(bound):
    p, run, registry = bound
    item = orphan(*bound)
    result = observe(api.save_collector, p, SPEC, CODE)
    assert (
        result == PIN
        and api.get_collector(p, run, PIN)["script"] == CODE
        and not api.discard_staged_collector(p, PIN, run_id=run, stage_id=item["stage_id"])
    )


def test_insert_error(bound):
    p, run, registry = bound
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE collector_visibility(pin TEXT PRIMARY KEY,stage_id TEXT,binding TEXT)"
        )
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON collector_visibility BEGIN SELECT RAISE(ABORT,'fail'); END"
        )
        result = observe(stage, p, run, db)
        db.rollback()
    rec = p / "artifacts/state" / run / "production/collectors" / PIN / "receipt.json"
    assert (
        result == "SOURCE_INTEGRITY"
        and not rec.exists()
        and not (p / base.ports.fixtures.PRE["script_path"]).exists()
    )


def test_preserve_insert_failure(bound):
    p, run, registry = bound
    script = p / base.ports.fixtures.PRE["script_path"]
    script.parent.mkdir(parents=True)
    script.write_text(CODE)
    inode = script.stat().st_ino
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE collector_visibility(pin TEXT PRIMARY KEY,stage_id TEXT,binding TEXT)"
        )
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON collector_visibility BEGIN SELECT RAISE(IGNORE); END"
        )
        assert observe(stage, p, run, db) == "SOURCE_INTEGRITY"
        db.rollback()
    assert script.stat().st_ino == inode and script.read_text() == CODE
    assert api.list_collectors(p, run) == []
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        assert stage(p, run, db)["stage_id"]
    assert api.get_collector(p, run, PIN)["pin"] == PIN


def test_no_repair_committed(bound):
    p, run, registry = bound
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        item = stage(p, run, db)
    f = p / item["script_path"]
    f.unlink()
    assert observe(api.save_collector, p, SPEC, CODE) == "SOURCE_INTEGRITY"
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        assert observe(stage, p, run, db) == "SOURCE_INTEGRITY"
    assert not f.exists()


def test_orphan_restore_prior_after_error(bound):
    p, run, registry = bound
    item = orphan(*bound)
    rec = p / "artifacts/state" / run / "production/collectors" / PIN / "receipt.json"
    prior = rec.read_bytes()
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE collector_visibility(pin TEXT PRIMARY KEY,stage_id TEXT,binding TEXT)"
        )
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON collector_visibility BEGIN SELECT RAISE(ABORT,'fail'); END"
        )
        assert observe(stage, p, run, db) == "SOURCE_INTEGRITY"
        db.rollback()
    assert rec.read_bytes() == prior and not (p / item["script_path"]).exists()
    assert api.list_collectors(p, run) == []


def test_marker_uncertain_preserves_files(bound):
    p, run, registry = bound
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE collector_visibility(pin TEXT PRIMARY KEY,stage_id TEXT,binding TEXT)"
        )
        db.execute(
            "CREATE TRIGGER alter_marker AFTER INSERT ON collector_visibility BEGIN "
            "UPDATE collector_visibility SET binding='unexpected'; END"
        )
        assert observe(stage, p, run, db) == "SOURCE_INTEGRITY"
        db.rollback()
    assert (p / base.ports.fixtures.PRE["script_path"]).read_text() == CODE
    assert api.list_collectors(p, run) == []


def test_damaged_marker_is_not_busy(bound):
    p, run, registry = bound
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        stage(p, run, db)
    with registry._db() as db:
        db.execute("ALTER TABLE collector_visibility RENAME COLUMN binding TO damaged")
    assert observe(api.get_collector, p, run, PIN) == "SOURCE_INTEGRITY"
