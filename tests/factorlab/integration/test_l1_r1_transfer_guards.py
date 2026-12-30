"""Real persisted legacy identity and mapping conflicts through Studio HTTP."""

from test_l1_collector_cli import CODE, SPEC
from test_l1_inference import channel as channel, original as original, workspace as workspace
from test_l1_legacy_yfinance_transfer import _direct, _legacy

from factorlab.production.collectors import save_collector
from factorlab.project import digest


def test_wrong_mappings_and_forged_legacy_templates_are_rejected_before_writing(channel, monkeypatch):
    app, client, _, _, _ = channel
    info, legacy, saved = _legacy(client, monkeypatch)
    production = app.state.studio.production
    root = app.state.studio.project.root
    scope = {"run_id": info["run_id"], "revision": info["revision"]}
    legacy_pin = saved["source_id"]
    draft = _direct(client, "preview_transfer_source", scope | {"pin": legacy_pin}, "preview").json()["preview"]
    confirm = scope | {key: draft[key] for key in ("draft_id", "pin", "legacy_pin")}
    unrelated = save_collector(root, SPEC, CODE, run_id=info["run_id"])
    with production.db() as db:
        db.execute("INSERT INTO production_transfers VALUES (?, ?)", (legacy_pin, unrelated))
        row = db.execute("SELECT spec FROM production_sources WHERE source_id=?", (legacy_pin,)).fetchone()
        import json

        spec = json.loads(row["spec"])
        fake_sha = "d" * 64
        forged = digest([spec, fake_sha])
        db.execute("UPDATE production_sources SET source_id=?, script_sha256=? WHERE source_id=?",
                   (forged, fake_sha, legacy_pin))
    forged_preview = _direct(client, "preview_transfer_source", scope | {"pin": forged}, "forged")
    with production.db() as db:
        db.execute("UPDATE production_sources SET source_id=?, script_sha256=? WHERE source_id=?",
                   (legacy_pin, legacy["script_sha256"], forged))
    readback = client.get(f"/api/studio/production/sources/{legacy_pin}")
    conflict = _direct(client, "transfer_source", confirm, "conflict")
    entries = client.get("/api/studio/collectors").json()["collectors"]
    assert (forged_preview.json().get("code"), readback.json().get("code"),
            conflict.json().get("code"), [row["pin"] for row in entries]) == (
                "PRODUCTION_INVALID_DRAFT", "ARTIFACT_UNAVAILABLE", "REQUEST_CONFLICT", [unrelated]
            )
