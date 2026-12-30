"""Confirming a collector draft materializes the reviewed script and registers the source."""
from __future__ import annotations

import json

from test_l1_inference import channel as channel, original as original, workspace as workspace
from factorlab.production.collectors import preview_collector

SPEC = dict(
    version=1,
    title="样本",
    provider="Fixture",
    description="两条离线记录",
    dependencies=[],
    table="quotes",
    keys=["day"],
    time_column="day",
    expected_rows=2,
    columns=[dict(name="day", type="TEXT"), dict(name="value", type="REAL")],
)
CODE = 'def collect():\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\n'
PREVIEW = preview_collector(SPEC, CODE)
PIN = PREVIEW["pin"]
MESSAGE = "新建来源并采集 Fixture 提供的行情数据"
COLLECTOR = {
    "pin": PIN,
    "spec": SPEC,
    "script_sha256": PREVIEW["script_sha256"],
    "script_path": f"production/collectors/{PIN}/collect.py",
    "collected": False,
    "status": "saved",
    "last_attempt": None,
    "latest": None,
    "command": f".venv/bin/python -I -m factorlab collect {PIN}",
}


def _command(c, action, payload, key):
    res = c.post(
        "/api/studio/production",
        json={"command_id": key, "action": action, "payload": payload},
    )
    assert "PRIVATE_SENTINEL" not in res.text
    return res


def test_confirming_a_collector_draft_materializes_the_reviewed_script_and_registers_the_source(
    channel, monkeypatch
):
    app, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text(json.dumps({"kind": "collector", "spec": SPEC, "code": CODE}))
    root = app.state.studio.project.root
    payload = body | dict(source="auto", release="", message=MESSAGE)
    draft = _command(c, "generate", payload, "collector-save-1").json()["preview"]
    confirm = dict(
        run_id=payload["run_id"], revision=draft["revision"], draft_id=draft["draft_id"], pin=draft["pin"]
    )
    res = _command(c, "save_collector", confirm, "collector-save-confirm-1")
    doc = res.json()
    assert res.status_code == 200, res.text
    assert doc == {
        "ok": True,
        "status": "collector_saved",
        "answer": "COLLECTOR_SAVED",
        "collector": COLLECTOR,
    }
    assert "script" not in doc["collector"]
    script_path = root / "production" / "collectors" / PIN / "collect.py"
    assert script_path.read_text() == PREVIEW["script"]
    repeat = _command(c, "save_collector", confirm, "collector-save-confirm-1").json()
    assert repeat == doc
    detail = c.get(f"/api/studio/collectors/{PIN}").json()
    assert detail["pin"] == PIN and detail["script"] == PREVIEW["script"]
    assert detail["command"] == COLLECTOR["command"]
