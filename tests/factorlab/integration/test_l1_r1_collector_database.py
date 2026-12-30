"""Studio collector commit rejects a swapped database and can retry the reviewed source."""

import os

from test_l1_collector_cli import CODE
from test_l1_inference import channel as channel, original as original, workspace as workspace
from test_l1_legacy_yfinance_transfer import _direct
from test_l1_r1_collector_transaction import _cli_result, _collector_draft

from factorlab.production.collectors import list_collectors
from factorlab.six.authoring import ledger


def test_studio_save_does_not_commit_to_a_replaced_database(channel, monkeypatch):
    app, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    runtime = app.state.studio
    payload = _collector_draft(client, output, body, "db-identity-draft", CODE)
    db_path = runtime.registry.path
    parked = db_path.with_name("fixture-parked.sqlite")
    replacement = db_path.with_name("fixture-replacement.sqlite")
    replacement.write_bytes(db_path.read_bytes())
    recorded = ledger.record

    def swap_after_record(*args):
        recorded(*args)
        os.replace(db_path, parked)
        os.replace(replacement, db_path)

    with monkeypatch.context() as fault:
        fault.setattr(ledger, "record", swap_after_record)
        rejected = _direct(client, "save_collector", payload, "db-identity-save")
    swapped = parked.exists()
    try:
        registered = list_collectors(runtime.project.root, body["run_id"])
        cli = _cli_result(runtime.project.root, payload["pin"])
    finally:
        if swapped:
            os.replace(parked, db_path)
    replay = _direct(client, "save_collector", payload, "db-identity-save")
    assert (swapped, rejected.status_code, rejected.json().get("code"), registered, cli, replay.status_code) == (
        True, 422, "ARTIFACT_UNAVAILABLE", [], (1, "", {"error": "SOURCE_NOT_FOUND"}), 200
    )
