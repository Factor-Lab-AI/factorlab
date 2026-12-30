"""Even a changed server-side preview cannot publish under its original identity."""
from test_l1_collector_intent import COLLECTOR, _post
from test_l1_inference import channel as channel
from test_l1_inference import original as original
from test_l1_inference import workspace as workspace


def test_save_rejects_changed_server_draft_bytes(channel, monkeypatch):
    app, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text(COLLECTOR)
    payload = body | dict(source="auto", release="", message="新建来源并采集 Fixture 提供的行情数据")
    response = _post(client, "generate", payload, "draft-original")
    draft = response.json()["preview"]
    stored = app.state.studio.production.collector_drafts[draft["draft_id"]]
    stored.preview["script"] = draft["script"].replace("1.5", "3.5")
    confirmation = {
        "run_id": body["run_id"],
        "revision": draft["revision"],
        "draft_id": draft["draft_id"],
        "pin": draft["pin"],
    }
    done = _post(client, "save_collector", confirmation, "draft-changed")

    assert done.json().get("code") == "PRODUCTION_INVALID_DRAFT", done.text
    assert client.get("/api/studio/collectors").json() == {"collectors": []}
