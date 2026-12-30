"""Dialogue generation records an audit receipt without materializing a collector."""
from __future__ import annotations

import hashlib
import json

from test_l1_inference import channel as channel, original as original, workspace as workspace

from factorlab.production.collectors import preview_collector
from factorlab.six.authoring.inputs import skill

SPEC = dict(version=1, title="样本", provider="Fixture", description="两条离线记录",
            dependencies=[], table="quotes", keys=["day"], time_column="day", expected_rows=2,
            columns=[dict(name="day", type="TEXT"), dict(name="value", type="REAL")])
CODE = 'def collect():\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\n'
PREVIEW = preview_collector(SPEC, CODE)
PIN = PREVIEW["pin"]
MESSAGE = "新建来源并采集 Fixture 提供的行情数据"


def _fingerprint(root):
    return sorted(
        (p.relative_to(root).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest())
        for p in root.rglob("*")
        if p.is_file()
        and p.relative_to(root).parts[:2] != ("artifacts", "logs")
        and p.name not in {"studio.sqlite", "studio.sqlite-wal", "studio.sqlite-shm"}
    )


def _generate(c, payload, key):
    res = c.post(
        "/api/studio/production",
        json={"command_id": key, "action": "generate", "payload": payload},
    )
    assert "PRIVATE_SENTINEL" not in res.text
    return res.json()


def test_explicit_collection_request_previews_a_collector_draft_without_writing_or_executing(
    channel, monkeypatch
):
    app, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text(json.dumps({"kind": "collector", "spec": SPEC, "code": CODE}))
    root = app.state.studio.project.root
    before = _fingerprint(root)
    payload = body | dict(source="auto", release="", message=MESSAGE)
    result = _generate(c, payload, "collector-1")
    assert _generate(c, payload, "collector-1") == result
    assert result.get("status") == "collector_ready"
    preview = result["preview"]
    assert preview["kind"] == "collector" and preview["pin"] == PIN
    assert preview["spec"] == SPEC and preview["script"] == PREVIEW["script"]
    assert preview["script_sha256"] == PREVIEW["script_sha256"]
    assert preview["script_path"] == f"production/collectors/{PIN}/collect.py"
    assert preview["command"] == f".venv/bin/python -I -m factorlab collect {PIN}"
    assert len(preview["draft_id"]) == 64 and "digest" not in preview
    assert calls.exists()
    assert not (root / "production" / "collectors").exists()
    assert _fingerprint(root) == before
    with app.state.studio.production.db() as db:
        audit = db.execute(
            "SELECT state, skill, prompt_sha FROM production_calls WHERE command_id=?",
            ("collector-1",),
        ).fetchone()
        assert (audit["state"], audit["skill"]) == ("collector_ready", skill()["sha256"])
        assert len(audit["prompt_sha"]) == 64
        receipt = db.execute("SELECT response FROM journal WHERE command_id=?", ("collector-1",)).fetchone()
        assert json.loads(receipt["response"]) == {
            "ok": True, "status": "collector_ready", "draft_id": preview["draft_id"],
        }
