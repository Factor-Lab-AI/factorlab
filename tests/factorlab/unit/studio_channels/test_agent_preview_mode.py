"""Preview mode never implies the operator can turn on a real model."""
import json
from factorlab.jobs import channels, providers
from test_agent_discovery import host


def test_server_distinguishes_an_isolated_preview_from_a_closed_operator_switch(host, monkeypatch):
    binary = host("path/codex")
    normal = channels.catalog()[0]
    assert not normal["agent"].get("preview")
    assert normal["agent"]["calls_enabled"] is True
    assert providers.calls_enabled() is True
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS",json.dumps([str(binary.parent)]))
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    preview = channels.catalog()
    assert all(c["agent"].get("preview") is True for c in preview if c["mode"]=="cli")
    assert not providers.calls_enabled()
    assert all(not row["agent"]["calls_enabled"] for row in preview)
    assert preview[0]["revision"] != normal["revision"]
    assert not any(str(binary.parent) in json.dumps(row) for row in preview)
