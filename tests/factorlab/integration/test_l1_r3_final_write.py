"""Cross-table trigger faults must fail before collector publication commits."""

import pytest

from factorlab.production.collectors import list_collectors, save_collector
from test_l1_inference import channel as channel, original as original, workspace as workspace
from test_l1_legacy_yfinance_transfer import _direct, _legacy
from test_l1_r1_collector_transaction import _collector_draft, _scope
from test_l1_collector_cli import CODE


def _rows(db):
    tables = ("production_transfers", "production_collector_revisions", "journal",
              "changes", "collector_visibility")
    existing = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {
        table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
        for table in tables if table in existing
    }


@pytest.mark.parametrize("sql,existing,timing", [
    ("DELETE FROM production_transfers", False, "journal"),
    ("UPDATE production_collector_revisions SET revision=revision+10", False, "journal"),
    ("UPDATE journal SET response='{}' WHERE seq=NEW.seq", False, "journal"),
    ("UPDATE collector_visibility SET binding='wrong' WHERE pin=NEW.object_id", False, "journal"),
    ("DELETE FROM production_transfers", True, "journal"),
    ("UPDATE journal SET request_sha='wrong' WHERE action='transfer_source'", False, "changes"),
    ("UPDATE journal SET actor='wrong' WHERE action='transfer_source'", False, "changes"),
], ids=["mapping", "revision", "receipt", "marker", "existing-content", "late-request", "late-actor"])
def test_journal_trigger_rolls_back_transfer(channel, monkeypatch, sql, existing, timing):
    app, client, _, _, _ = channel
    runtime = app.state.studio
    _, _, saved = _legacy(client, monkeypatch)
    scope = _scope(client)
    preview = _direct(client, "preview_transfer_source", scope | {"pin": saved["source_id"]},
                      "r3-preview").json()["preview"]
    payload = scope | {key: preview[key] for key in ("draft_id", "pin", "legacy_pin")}
    script = runtime.project.root / preview["script_path"]
    if existing:
        save_collector(runtime.project.root, preview["spec"], preview["script"], run_id=scope["run_id"])
    visible = list_collectors(runtime.project.root, scope["run_id"])
    original_script = script.read_bytes() if existing else None
    when = "NEW.action='transfer_source'" if timing == "journal" else "NEW.resource='records'"
    with runtime.production.db() as db:
        before = _rows(db)
        db.execute(f"CREATE TRIGGER r3_fault AFTER INSERT ON {timing} WHEN {when} BEGIN {sql}; END")
    failed = _direct(client, "transfer_source", payload, "r3-transfer")
    with runtime.production.db() as db:
        after = _rows(db)
        db.execute("DROP TRIGGER r3_fault")
    observed = list_collectors(runtime.project.root, scope["run_id"])
    remaining_script = script.read_bytes() if script.exists() else None
    retry = _direct(client, "transfer_source", payload, "r3-transfer")
    assert (failed.json().get("code"), after, observed, remaining_script, retry.status_code) == (
        "PRODUCTION_UNAVAILABLE", before, visible, original_script, 200
    )


def test_save_rejects_marker_deleted_by_receipt_trigger(channel, monkeypatch):
    app, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    runtime = app.state.studio
    payload = _collector_draft(client, output, body, "r3-save-draft", CODE)
    with runtime.production.db() as db:
        db.execute("""CREATE TRIGGER r3_save_fault AFTER INSERT ON journal
                   WHEN NEW.action='save_collector' BEGIN
                   DELETE FROM collector_visibility WHERE pin=NEW.object_id; END""")
    failed = _direct(client, "save_collector", payload, "r3-save")
    with runtime.production.db() as db:
        db.execute("DROP TRIGGER r3_save_fault")
    after = client.get("/api/studio/collectors").json()["collectors"]
    file_exists = (runtime.project.root / "production" / "collectors" / payload["pin"] / "collect.py").exists()
    retry = _direct(client, "save_collector", payload, "r3-save")
    assert (failed.json().get("code"), after, file_exists, retry.status_code) == (
        "PRODUCTION_UNAVAILABLE", [], False, 200
    )
