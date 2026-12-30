"""Shared v1 envelope through Studio HTTP, with an offline model and market fixture."""
import json
from pathlib import Path

from test_l1_inference import channel as channel
from test_l1_inference import original as original
from test_l1_inference import workspace as workspace
from test_project_studio import client as new_session

from factorlab.production.collectors import collect_source, preview_collector
from factorlab.six.authoring import ledger, legacy, service


def _wire():
    return json.loads(Path(__file__).with_name("fixtures").joinpath("collector-wire-v1.json").read_bytes())


def _post(client, action, payload, key):
    return client.post("/api/studio/production", json=dict(action=action, payload=payload, command_id=key))


def _compare(response, expected, status=200):
    assert response.status_code == status, response.text
    assert response.json() == expected
    print(json.dumps(dict(status=status, response=response.json()), ensure_ascii=False))


def test_canonical_collector_wire(channel, monkeypatch):
    app, client, body, output, calls = channel
    wire = _wire()
    generate = wire["generate_collector_ready"]
    draft = generate["preview"]
    canonical = wire["canonical"]
    fixture_run = wire["save_collector"]["request"]["payload"]["run_id"]
    assert fixture_run == "run-fixture-1"
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    from types import SimpleNamespace

    output.write_text(json.dumps(dict(kind="collector", spec=draft["spec"], code=draft["script"])))
    prepare = body | dict(source="auto", release="", message="新建来源并采集 Fixture 提供的行情数据")
    production = app.state.studio.production
    with production.db() as db:
        db.execute("INSERT INTO production_sources VALUES(1, ?, '{}', ?)", ("f" * 64, "f" * 64))
    prepare["revision"] = 1
    monkeypatch.setattr(service, "secrets", SimpleNamespace(token_hex=lambda _: canonical["draft_id"]))
    _compare(_post(client, "generate", prepare, "generate-wire"), generate)

    request = wire["save_collector"]["request"]
    save = request["payload"] | {"run_id": body["run_id"]}
    errors = wire["errors"]
    for name, payload in (
        ("wrong_run", request["payload"]),
        ("stale_revision", save | {"revision": 0}),
    ):
        _compare(_post(client, "save_collector", payload, name), errors[name]["body"], errors[name]["http"])
    result = _post(client, "save_collector", save | {"script": draft["script"]}, "injected")
    assert result.json() == errors["invalid_draft"]["body"]
    _compare(result, errors["invalid_draft"]["body"], errors["invalid_draft"]["http"])
    for extra in ({"spec": {}}, {"code": draft["script"], "path": "forged.py"}, {"pin": "0" * 64}):
        denied = _post(client, "save_collector", save | extra, "extra-" + next(iter(extra)))
        _compare(denied, errors["invalid_draft"]["body"], errors["invalid_draft"]["http"])
    with new_session(app) as other:
        denied = _post(other, "save_collector", save, "other-session")
        _compare(denied, errors["invalid_draft"]["body"], errors["invalid_draft"]["http"])
    _compare(_post(client, "save_collector", save, request["command_id"]), wire["save_collector"]["response"])
    path = "/api/studio/collectors"
    detail = path + "/" + canonical["pin"]
    _compare(client.get(path), wire["readback"]["list"])
    _compare(client.get(detail), wire["readback"]["detail"])

    # The wire fixture uses a fictional provider and placeholder legacy id.
    # The separate legacy suite covers storage binding and actual yfinance conversion.
    monkeypatch.setattr(production, "_verified_legacy",
                        lambda db, pin: {"source_id": pin, "spec": {"fixture": True}})
    monkeypatch.setattr(legacy, "preview_for", lambda spec: preview_collector(draft["spec"], draft["script"]))
    # The pinned wire fixture seeds a placeholder source row, so listing would
    # try to verify a fictional legacy digest. Real legacy listing has its own tests.
    with production.db() as db:
        transfer_revision = ledger.revision(db)
    assert transfer_revision == prepare["revision"] + 1
    for action in ("preview_transfer_source", "transfer_source"):
        case = wire[action]
        request = case["request"]
        payload = request["payload"] | {"run_id": body["run_id"], "revision": transfer_revision}
        expected = case["response"]
        if "preview" in expected:
            expected = expected | {"preview": expected["preview"] | {"revision": transfer_revision}}
        _compare(_post(client, action, payload, request["command_id"]), expected)

    root = app.state.studio.project.root
    latest = collect_source(root, canonical["pin"], run_id=body["run_id"])["latest"]
    expected_rows = wire["readback"]["rows_latest"] | {"release_sha256": latest["release_sha256"]}
    for query in ({"page_size": 5}, {"page_size": 5, "release_sha256": latest["release_sha256"]}):
        _compare(client.get(detail + "/rows", params=query), expected_rows)
    (root / latest["files"][1]).write_text("{}")
    broken = client.get(detail).json()
    assert (broken["status"], broken["collected"]) == ("integrity_error", False)
    failed_rows = client.get(detail + "/rows")
    assert failed_rows.status_code == 422
    assert failed_rows.json()["code"] == "ARTIFACT_INTEGRITY"
    print(json.dumps(dict(status=failed_rows.status_code, response=failed_rows.json()), ensure_ascii=False))


def test_http_failed_attempt_and_corrupt_latest_keep_history_readable(workspace):
    import pytest
    from test_project_studio import client, open_app

    from factorlab.production.collectors import CollectorError, save_collector

    root, _ = workspace
    app = open_app(workspace)
    run_id = app.state.studio.run.summary["run_id"]
    fixture = _wire()["generate_collector_ready"]["preview"]
    script = """def collect():
    from pathlib import Path
    data = Path("fixture-value").read_text().strip()
    if not data:
        return []
    return [{"day": "2026-01-02", "value": 1.5}, {"day": "2026-01-05", "value": float(data)}]
"""
    pin = save_collector(root, fixture["spec"], script, run_id=run_id)
    source = root / "fixture-value"
    with client(app) as studio:
        detail = "/api/studio/collectors/" + pin
        source.write_text("2")
        older = collect_source(root, pin, run_id=run_id)["latest"]
        source.write_text("3")
        newer = collect_source(root, pin, run_id=run_id)["latest"]
        assert older["release_sha256"] != newer["release_sha256"]

        source.write_text("")
        with pytest.raises(CollectorError, match="INCOMPLETE_OUTPUT"):
            collect_source(root, pin, run_id=run_id)
        failed = studio.get(detail).json()
        assert failed["latest"] == newer and failed["status"] == "failed" and failed["collected"]
        assert studio.get(detail + "/rows").json()["release_sha256"] == newer["release_sha256"]
        print(json.dumps(dict(status="failed", detail=failed), ensure_ascii=False))

        (root / newer["files"][1]).write_text("{}")
        invalid = studio.get(detail).json()
        assert (invalid["status"], invalid["latest"], invalid["collected"]) == ("integrity_error", older, False)
        unavailable = {"code": "ARTIFACT_INTEGRITY", "message": "采集版本已损坏或不可读。"}
        _compare(studio.get(detail + "/rows"), unavailable, 422)
        _compare(studio.get(detail + "/rows", params={"release_sha256": newer["release_sha256"]}), unavailable, 422)
        expected = _wire()["readback"]["rows_latest"] | {"release_sha256": older["release_sha256"]}
        _compare(studio.get(detail + "/rows", params={"release_sha256": older["release_sha256"], "page_size": 5}), expected)
