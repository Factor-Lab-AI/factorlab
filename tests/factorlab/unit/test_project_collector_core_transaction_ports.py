import sqlite3
from contextlib import closing

import pytest
import test_project_collector_core_independent_store as fixtures

from factorlab.production import collectors as api

project = fixtures.project
template = fixtures.template
SPEC, CODE, PIN = fixtures.SPEC, fixtures.CODE, fixtures.PIN
observe = fixtures.observe


@pytest.fixture
def active(project):
    from factorlab.jobs.registry import Registry
    from factorlab.runs import verify
    from factorlab.six.studio import _bind

    p, run = project
    state = p / "artifacts/state" / run
    _bind(state, verify(p), initialize=True)
    registry = Registry(state)
    with api.collector_database(p, run, registry._db) as db:
        db.execute("BEGIN IMMEDIATE")
        yield p, run, db
        db.rollback()


def stage(p, run, db):
    return api.stage_collector(p, SPEC, CODE, run_id=run, tx=db)


def test_stage(active):
    p, run, db = active
    assert hasattr(api, "stage_collector") and stage(*active)["pin"] == PIN and db.in_transaction


def test_hidden(active):
    p, run, db = active
    stage(*active)
    assert observe(api.get_collector, p, run, PIN) == "SOURCE_NOT_FOUND"


def test_committed(active):
    p, run, db = active
    result = stage(*active)
    db.commit()
    token = result.pop("stage_id")
    assert token and observe(api.get_collector, p, run, PIN) == result


def test_listing(active):
    p, run, db = active
    old = api.save_collector(p, dict(SPEC, title="prior"), CODE)
    stage(*active)
    items = observe(api.list_collectors, p, run)
    assert isinstance(items, list) and [x["pin"] for x in items] == [old]


def test_replay(active):
    p, run, db = active
    first = stage(*active)
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    assert observe(stage, *active) == dict(first, stage_id=None)


def test_rollback(active):
    p, run, db = active
    first = stage(*active)
    db.rollback()
    invisible = observe(api.get_collector, p, run, PIN)
    db.execute("BEGIN IMMEDIATE")
    second = observe(stage, *active)
    db.commit()
    assert (
        invisible == "SOURCE_NOT_FOUND"
        and isinstance(second, dict)
        and second["stage_id"] != first["stage_id"]
        and api.get_collector(p, run, PIN)["pin"] == PIN
    )


def test_nontransaction(active):
    p, run, db = active
    db.rollback()
    assert (
        observe(stage, *active) == "SOURCE_INTEGRITY"
        and not (p / fixtures.PRE["script_path"]).exists()
    )


def test_wrong_db(active):
    p, run, db = active
    with closing(sqlite3.connect(p / "other.sqlite")) as other:
        other.execute("BEGIN IMMEDIATE")
        assert (
            observe(stage, p, run, other) == "SOURCE_INTEGRITY"
            and not (p / fixtures.PRE["script_path"]).exists()
        )


def test_deferred(active):
    p, run, db = active
    db.rollback()
    db.execute("BEGIN")
    assert (
        observe(stage, *active) == "SOURCE_INTEGRITY"
        and not (p / fixtures.PRE["script_path"]).exists()
    )


def test_state_binding(active):
    p, run, db = active
    f = p / "artifacts/state" / run / "binding.json"
    f.write_text("{}")
    assert (
        observe(stage, *active) == "SOURCE_INTEGRITY"
        and not (p / fixtures.PRE["script_path"]).exists()
    )


def test_link(active):
    p, run, db = active
    path = p / "artifacts/state" / run / "studio.sqlite"
    alternate = path.rename(p / "moved")
    path.symlink_to(alternate)
    assert (
        observe(stage, *active) == "SOURCE_INTEGRITY"
        and not (p / fixtures.PRE["script_path"]).exists()
    )


def test_discard(active):
    p, run, db = active
    result = stage(*active)
    db.rollback()
    assert (
        hasattr(api, "discard_staged_collector")
        and api.discard_staged_collector(p, PIN, run_id=run, stage_id=result["stage_id"])
        and not (p / result["script_path"]).exists()
    )


def test_preserve(active):
    p, run, db = active
    script = p / fixtures.PRE["script_path"]
    script.parent.mkdir(parents=True)
    script.write_text(CODE)
    result = stage(*active)
    db.rollback()
    api.discard_staged_collector(p, PIN, run_id=run, stage_id=result["stage_id"])
    assert script.exists() and script.read_text() == CODE


def test_replacement(active):
    p, run, db = active
    result = stage(*active)
    db.rollback()
    script = p / result["script_path"]
    script.rename(p / "prior")
    script.write_text(CODE)
    assert (
        not api.discard_staged_collector(p, PIN, run_id=run, stage_id=result["stage_id"])
        and script.exists()
    )


def test_local_claim(active):
    p, run, db = active
    result = stage(*active)
    db.rollback()
    got = observe(api.save_collector, p, SPEC, CODE)
    assert (
        got == PIN
        and api.get_collector(p, run, PIN)["status"] == "saved"
        and not api.discard_staged_collector(p, PIN, run_id=run, stage_id=result["stage_id"])
    )


def test_competing(active):
    p, run, db = active
    stage(*active)
    assert (
        observe(api.save_collector, p, SPEC, CODE) == "COLLECTION_BUSY"
        and observe(api.collect_source, p, PIN) == "SOURCE_NOT_FOUND"
        and observe(api.collection_rows, p, run, PIN) == "SOURCE_NOT_FOUND"
    )


def test_orphan(active):
    p, run, db = active
    prior = api.save_collector(p, dict(SPEC, title="local"), CODE)
    result = stage(*active)
    db.rollback()
    (p / result["script_path"]).unlink()
    listed = observe(api.list_collectors, p, run)
    assert isinstance(listed, list) and [item["pin"] for item in listed] == [prior]
