"""SQLite trigger and extended lock behavior using real connections."""

import json
import sqlite3
from contextlib import closing, contextmanager

import pytest

from test_l1_collector_intent import CODE, SPEC, _post
from test_l1_inference import channel as channel, original as original, workspace as workspace
from test_l1_legacy_yfinance_transfer import _direct
from test_l1_r1_collector_transaction import _scope


@pytest.mark.parametrize("trigger", [
    "BEFORE UPDATE ON journal BEGIN SELECT RAISE(IGNORE); END",
    "AFTER UPDATE ON journal BEGIN UPDATE journal SET actor='wrong' WHERE seq=NEW.seq; END",
])
def test_ignored_or_changed_receipt_update_keeps_original_claim(channel, monkeypatch, trigger):
    app, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    factory = app.state.studio.production.db
    with factory() as db:
        db.execute("CREATE TRIGGER r2_receipt_failure " + trigger)
    output.write_text(json.dumps({"kind": "collector", "spec": SPEC, "code": CODE}))
    payload = body | dict(source="auto", release="", message="用 Fixture 写采集脚本")
    response = _post(client, "generate", payload, "r2-receipt-update")
    assert response.json()["code"] == "PRODUCTION_UNAVAILABLE"
    with factory() as db:
        row = db.execute("SELECT object_id,response,actor FROM journal WHERE command_id=?",
                         ("r2-receipt-update",)).fetchone()
        assert row["object_id"] == "" and json.loads(row["response"]) == {"error": "PRODUCTION_UNKNOWN"}
        assert row["actor"] != "wrong"
    assert client.get("/api/studio/collectors").json()["collectors"] == []


def test_sqlite_busy_snapshot_is_projected_as_state_locked(channel, monkeypatch, tmp_path):
    app, client, _, _, _ = channel
    scope = _scope(client)
    errors = []
    path = tmp_path / "synthetic-wal.sqlite"
    with closing(sqlite3.connect(path)) as setup:
        assert setup.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        setup.execute("CREATE TABLE synthetic(value INTEGER)")
        setup.commit()

    @contextmanager
    def snapshot_conflict():
        with closing(sqlite3.connect(path)) as reader, closing(sqlite3.connect(path)) as writer:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM synthetic").fetchall()
            with writer:
                writer.execute("INSERT INTO synthetic VALUES (1)")
            try:
                reader.execute("INSERT INTO synthetic VALUES (2)")
            except sqlite3.OperationalError as exc:
                errors.append(exc.sqlite_errorcode)
                raise
            yield reader

    monkeypatch.setattr(app.state.studio.production, "db", snapshot_conflict)
    result = _direct(client, "cancel", scope | {"target": "missing"}, "r2-snapshot-conflict")
    assert errors == [sqlite3.SQLITE_BUSY_SNAPSHOT]
    assert result.status_code == 422
    assert result.json()["code"] == "STATE_LOCKED"
    assert str(path) not in result.text


def test_multiple_explicit_providers_require_clarification():
    from factorlab.six.authoring.sources import intent

    request = intent("用 BlueFeed API 采集日线，使用 OtherFeed API 写采集脚本", {})
    assert request.kind == "clarify"
    assert request.fields == {}


def test_existing_revision_is_preserved_and_missing_receipt_is_rejected(channel):
    from factorlab.six.authoring import ledger

    app, _, _, _, _ = channel
    with app.state.studio.production.db() as db:
        db.execute("BEGIN IMMEDIATE")
        ledger.advance_collector_revision(db, "save", "existing")
        revision = ledger.revision(db)
        ledger.advance_collector_revision(db, "save", "existing")
        assert ledger.revision(db) == revision
        with pytest.raises(sqlite3.DatabaseError, match="^PRODUCTION_UNAVAILABLE$"):
            ledger.finish(db, "missing-claim", {"status": "collector_ready"})
        assert db.execute("SELECT count(*) FROM production_collector_revisions").fetchone()[0] == 1
