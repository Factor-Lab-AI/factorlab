"""The same settings flow must survive lost replies, concurrent editors and restarts."""
from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from test_project_studio import client, open_app, original, send, workspace
from test_studio_model_calls import model

__all__ = ["original", "workspace", "model"]


def catalog(c):
    return {row["provider"]: row for row in c.get("/api/studio/channels").json()}


@pytest.fixture
def agents(model, tmp_path, monkeypatch):
    folder = tmp_path / "launch"
    folder.mkdir()
    for name in ("codex", "codebuddy", "copilot", "cursor-agent"):
        exe = folder / name
        exe.write_text(f"#!/bin/sh\ntouch {tmp_path}/ran\n")
        exe.chmod(0o700)
    monkeypatch.setenv("PATH",str(folder))
    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG",json.dumps({
        "CODEX":[{"id":"swift","efforts":["low","high"]},{"id":"mini","efforts":["low"]}],
    }))
    model.bin = folder
    yield model
    assert not (tmp_path / "ran").exists()


def payload(c, key="CODEX", **values):
    rows = catalog(c)
    return dict(provider=key, revision=rows[key]["revision"] if key else "",
                expected_revision=rows["CODEX"]["agent"]["config_revision"], **values)


def test_automatic_then_explicit_choice_is_persistent_and_atomic(agents, workspace):
    c = agents.c
    start = catalog(c)
    assert start["CODEX"]["agent"].get("is_default") is True
    assert all("agent" not in row for row in start.values() if row["mode"]!="cli")
    assert not start["CODEX"]["agent"]["preferred"]
    assert start["CODEX"]["agent"]["catalog"] == "host"
    assert start["CODEBUDDY"]["agent"]["catalog"] == "builtin"
    first = payload(c, "CODEBUDDY")
    stale = payload(c, model="swift", effort="high")
    before = c.get("/api/studio/team").json()
    saved = send(c, first, "default", "agents", "first")
    assert saved["id"] != first["expected_revision"]
    assert send(c, stale, "defaults", "agents", "stale", 409)["code"]=="AGENT_SETTINGS_STALE"
    latest = payload(c, model="swift", effort="high")
    assert latest["expected_revision"] == saved["id"]
    second = send(c, latest, "defaults", "agents", "second")
    assert send(c, first, "default", "agents", "first") == saved
    assert send(c, latest, "defaults", "agents", "first", 409)["code"] == "IDEMPOTENCY_CONFLICT"
    with client(open_app(workspace)) as reopened:
        current = catalog(reopened)
        codex, buddy = current["CODEX"]["agent"], current["CODEBUDDY"]["agent"]
        assert (codex["model"],codex["effort"])==("swift","high")
        assert not codex["is_default"] and buddy["preferred"] and buddy["is_default"]
        assert codex["config_revision"]==buddy["config_revision"]==second["id"]
        assert before == reopened.get("/api/studio/team").json()
        assert not agents.calls()
        events = [e for e in agents.rt.registry.changes(0) if e["resource"]=="agents"]
        assert len(events)==2


def test_replacement_does_not_change_a_pinned_default(agents):
    c=agents.c
    assert "config_revision" in catalog(c)["CODEX"]["agent"]
    send(c,payload(c),"default","agents","pick")
    send(c,payload(c,model="swift",effort="high"),"defaults","agents","edit")
    prior=payload(c)
    (agents.bin/"codex").unlink()
    rows=catalog(c)
    assert rows["CODEX"]["agent"]["preferred"] and rows["CODEX"]["agent"]["stale"]
    assert not any(x.get("agent",{}).get("is_default") for x in rows.values())
    assert send(c,prior,"default","agents","stale",422)["code"]=="CHANNEL_REVISION_STALE"
    assert send(c,payload(c),"default","agents","absent",422)["code"]=="CHANNEL_NOT_INSTALLED"
    send(c,payload(c,model="",effort=""),"defaults","agents","clear")
    send(c,payload(c,""),"default","agents","auto")
    assert catalog(c)["CODEBUDDY"]["agent"]["is_default"]
    send(c,payload(c,"CODEBUDDY",enabled=False),"enable","agents","disable")
    assert catalog(c)["COPILOT"]["agent"]["is_default"]
    send(c,payload(c,"COPILOT",enabled=False),"enable","agents","disable-copilot")
    assert catalog(c)["CURSOR"]["agent"]["is_default"]
    send(c,payload(c,"CURSOR",enabled=False),"enable","agents","disable-cursor")
    assert not any(r.get("agent",{}).get("is_default") for r in catalog(c).values())


def test_preference_validation_closes_command_and_type_escape_hatches(agents):
    c=agents.c
    assert "config_revision" in catalog(c)["CODEX"]["agent"]
    entry=payload(c)
    for n, (action, data, reason) in enumerate([
        ("defaults", dict(model="unknown",effort=""), "CHANNEL_MODEL_UNAVAILABLE"),
        ("defaults", dict(model="mini",effort="high"), "CHANNEL_EFFORT_UNAVAILABLE"),
        ("defaults", dict(model="",effort="low"), "AGENT_INVALID"),
        ("defaults", dict(model=1,effort=""), "AGENT_INVALID"),
        ("default",dict(provider="LAB"),"AGENT_INVALID"),
        ("default",dict(provider="UNLISTED"),"AGENT_INVALID"),
        ("default",dict(provider="",revision="123"),"AGENT_INVALID"),
        ("enable",dict(enabled=0),"AGENT_INVALID"),
        ("enable",dict(enabled="true"),"AGENT_INVALID"),
        ("enable",dict(enabled=True,executable="/PRIVATE",env={},argv=[]),"AGENT_INVALID"),
        ("save",{},"AGENT_INVALID"),
    ]):
        assert send(c,dict(entry,**data),action,"agents",f"reject{n}",422)["code"]==reason
    assert send(c,payload(c,"CLAUDE"),"default","agents","absent",422)["code"]=="CHANNEL_NOT_INSTALLED"
    assert send(c,payload(c,"CURSOR",model="absent",effort=""),"defaults","agents",
                "invalid-cursor",422)["code"]=="CHANNEL_MODEL_UNAVAILABLE"
    assert payload(c)==entry
    assert send(c,dict(entry,enabled=True),"enable","agents","equal")["id"] == entry["expected_revision"]
    assert not any(e["mode"]=="cli" for e in c.get("/api/studio/profiles").json())


def test_concurrent_changes_have_one_winner(agents):
    assert "config_revision" in catalog(agents.c)["CODEX"]["agent"]
    inputs=[payload(agents.c,k,enabled=False) for k in ("CODEX","CODEBUDDY")]
    def update(data):
        try:
            return agents.rt.registry.dispatch(agents.rt, "agents","enable",data,"a"+data["provider"])["ok"]
        except ValueError as exc:
            return str(exc)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(update,inputs))
    assert results.count(True)==results.count("AGENT_SETTINGS_STALE")==1
    assert len([i for i in catalog(agents.c).values() if not i.get("agent",{}).get("enabled",True)])==1


def test_turning_off_the_default_restores_auto_and_keeps_preferences(agents):
    c = agents.c
    send(c, payload(c, "CODEBUDDY"), "default", "agents", "prefer")
    send(c, payload(c, "CODEBUDDY", model="gpt-6-luna", effort="high"), "defaults", "agents", "model")
    send(c, payload(c, "CODEBUDDY", enabled=False), "enable", "agents", "off")
    listed = catalog(c)
    assert listed["CODEX"]["agent"]["is_default"]
    assert not listed["CODEBUDDY"]["agent"]["enabled"]
    assert not listed["CODEBUDDY"]["agent"]["preferred"]
    assert listed["CODEBUDDY"]["agent"]["effort"] == "high"
    send(c, payload(c, "CODEBUDDY", enabled=True), "enable", "agents", "on")
    assert catalog(c)["CODEBUDDY"]["agent"]["model"] == "gpt-6-luna"
    assert not catalog(c)["CODEBUDDY"]["agent"]["is_default"]


def test_agent_preferences_are_project_scoped_not_cross_project(agents, tmp_path, monkeypatch):
    from test_model_projects import custom_workspace
    from factorlab.runs import execute
    from factorlab.project import load_project

    home = tmp_path / "new-project"
    home.mkdir()
    with monkeypatch.context() as toolchain:
        toolchain.setenv("PATH", "/usr/bin:/bin")
        other = custom_workspace(home)
    with client(open_app(other)) as c:
        start = catalog(c)["CODEX"]["agent"]
        assert start["is_default"] and start["enabled"]
        saved = send(c, payload(c, enabled=False), "enable", "agents", "switch")
        assert not catalog(c)["CODEX"]["agent"]["enabled"]
        assert catalog(agents.c)["CODEX"]["agent"] == start
        disabled = catalog(c)["CODEX"]["agent"]
        assert disabled["config_revision"] == saved["id"]
    root, _ = other
    config = root / "configs/research.toml"
    config.write_text(config.read_text().replace("seed = 7", "seed = 9"))
    execute(load_project(root))
    # Switching to a new run of the same project keeps saved preferences but not run data.
    with client(open_app(other)) as new:
        reopened = catalog(new)["CODEX"]["agent"]
        assert reopened["enabled"] is False
        assert reopened["config_revision"] == saved["id"]
        assert reopened["is_default"] is False
        assert new.get("/api/studio/records").json() == []
    # The other project never sees this project's saved agent preferences.
    assert catalog(agents.c)["CODEX"]["agent"] == start
