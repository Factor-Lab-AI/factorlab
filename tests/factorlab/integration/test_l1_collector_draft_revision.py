"""Dialogue generation of a protocol v1 collector draft binds and echoes the originating revision."""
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


def _collector_subtree(root):
    folder = root / "production" / "collectors"
    if not folder.exists():
        return set()
    return {p.relative_to(root).as_posix() for p in folder.rglob("*") if p.is_file()}


def _generate(c, payload, key):
    res = c.post(
        "/api/studio/production",
        json={"command_id": key, "action": "generate", "payload": payload},
    )
    assert "PRIVATE_SENTINEL" not in res.text
    return res.json()


def test_collector_draft_preview_echoes_the_bound_revision_for_later_confirmation(channel, monkeypatch):
    app, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text(json.dumps({"kind": "collector", "spec": SPEC, "code": CODE}))
    root = app.state.studio.project.root
    before = _collector_subtree(root)
    payload = body | dict(source="auto", release="", message=MESSAGE)
    result = _generate(c, payload, "collector-rev-1")
    assert result.get("status") == "collector_ready"
    preview = result["preview"]
    assert preview["kind"] == "collector" and preview["pin"] == PIN
    assert preview["spec"] == SPEC and preview["script"] == PREVIEW["script"]
    assert preview["script_sha256"] == PREVIEW["script_sha256"]
    assert preview["script_path"] == f"production/collectors/{PIN}/collect.py"
    assert preview["command"] == f".venv/bin/python -I -m factorlab collect {PIN}"
    assert len(preview["draft_id"]) == 64 and "digest" not in preview
    assert calls.exists()
    assert _collector_subtree(root) == before
    assert preview.get("revision") == payload["revision"]
