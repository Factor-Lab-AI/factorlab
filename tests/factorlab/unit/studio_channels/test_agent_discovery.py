"""Studio must discover installed agents in a stripped-down launcher without executing them."""
import json

import pytest

from factorlab.jobs import channels, channels_cli


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "synthetic-codex"))
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    monkeypatch.delenv("FACTORLAB_CHANNELS_CATALOG", raising=False)
    monkeypatch.delenv("FACTORLAB_AGENT_EXECUTABLES", raising=False)
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS", raising=False)
    monkeypatch.delenv("FACTORLAB_AGENT_PATH", raising=False)
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)
    def add(relative):
        binary = tmp_path / relative
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text(f'#!/bin/sh\ntouch "{tmp_path}/called"\nexit 3\n')
        binary.chmod(0o700)
        return binary
    yield add
    assert not (tmp_path / "called").exists()


def rows():
    return {i["provider"]: i for i in channels.catalog()}


def test_standard_location_is_detected_and_rechecked(host, tmp_path, monkeypatch):
    alias = host(".local/bin/codex")
    buddy = host(".local/bin/cbc")
    host(".local/bin/cursor-agent")
    host(".local/bin/copilot")
    listed = rows()
    assert listed["CODEX"]["installed"]
    assert {k for k,v in listed.items() if v["installed"]} == {"CODEX","CODEBUDDY","CURSOR","COPILOT"}
    assert listed["CODEX"]["agent"]["source"] == "standard"
    assert listed["CODEX"]["agent"]["command"] == "codex"
    assert listed["CODEBUDDY"]["agent"]["command"] == "cbc"
    assert listed["CURSOR"]["agent"]["supported"] and listed["CURSOR"]["agent"]["adapter"] == "native"
    assert listed["COPILOT"]["agent"]["supported"] and listed["COPILOT"]["agent"]["adapter"] == "unbound"
    assert all(i["auth"] == "unknown" for i in listed.values())
    assert str(tmp_path) not in json.dumps(listed)
    first = listed["CODEX"]["revision"]
    binary = host("path/codex")
    assert rows()["CODEX"]["agent"]["source"] == "path"
    assert rows()["CODEX"]["revision"] != first
    binary.unlink()
    assert rows()["CODEX"]["revision"] == first
    alias.chmod(0o600)
    buddy.unlink()
    assert not rows()["CODEX"]["installed"]
    assert rows()["CODEBUDDY"]["agent"]["source"] == "missing"


def test_calls_enabled_metadata_defaults_on_and_explicit_off(host, monkeypatch):
    host("path/codex")
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)
    assert rows()["CODEX"]["agent"]["calls_enabled"] is True
    for value in ("0", "", "banana", "2", "true"):
        monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", value)
        assert rows()["CODEX"]["agent"]["calls_enabled"] is False
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    assert rows()["CODEX"]["agent"]["calls_enabled"] is True
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", "[]")
    assert rows()["CODEX"]["agent"]["calls_enabled"] is False


def test_explicit_command_is_authoritative_even_when_broken(host, tmp_path, monkeypatch):
    host("path/codex")
    entry = host("tools/pinned")
    monkeypatch.setenv("FACTORLAB_AGENT_EXECUTABLES", json.dumps({"CODEX":str(entry)}))
    found = rows()["CODEX"]
    assert found.get("agent",{}).get("source") == "host"
    assert found["agent"]["command"] == "codex"
    assert "pinned" not in json.dumps(found)
    entry.unlink()
    assert not rows()["CODEX"]["installed"]
    entry.mkdir()
    assert not rows()["CODEX"]["installed"]
    for raw in ('{"CODEX":"relative"}', 'not-json', '[]', '{"CODEX":17}', '{"CODEX":""}'):
        monkeypatch.setenv("FACTORLAB_AGENT_EXECUTABLES", raw)
        assert not rows()["CODEX"]["installed"]


def test_demo_reads_only_executable_metadata(host, tmp_path, monkeypatch):
    folder = tmp_path / "non-public"
    entry = host("non-public/codex")
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", json.dumps([str(folder)]))
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    monkeypatch.setattr(channels_cli,"_codex_models",lambda: (_ for _ in ()).throw(AssertionError("personal cache accessed")))
    monkeypatch.setattr(channels_cli,"_identity",lambda *_: (_ for _ in ()).throw(AssertionError("launcher contents read")))
    # The demo bypasses code and model cache reads, and the host call flag cannot enable it.
    assert any(i["installed"] for i in rows().values())
    old = rows()["CODEX"]
    assert old["agent"]["source"] == "path"
    assert old["agent"]["catalog"] == "builtin" and old["models"]
    assert not old["agent"]["calls_enabled"]
    assert old["auth"] == "unknown"
    entry.write_text("replaced command, new size")
    assert rows()["CODEX"]["revision"] != old["revision"]
    entry.unlink()
    entry.symlink_to("does-not-exist")
    assert not rows()["CODEX"]["installed"]
    entry.unlink()
    entry.symlink_to(host("tools/real"))
    assert rows()["CODEX"]["installed"]
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", "invalid")
    assert not rows()["CODEX"]["installed"]


def test_metadata_only_handles_invalid_lists_and_a_disappearing_file(host, monkeypatch, tmp_path):
    from factorlab.jobs import agent_discovery
    command = host("path/codex")
    monkeypatch.delenv("HOME")
    assert rows()["CODEX"]["installed"]
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", '{"path": "."}')
    assert not rows()["CODEX"]["installed"]
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", json.dumps([None, "path", str(command.parent)]))
    def disappear(item):
        if item == str(command):
            command.unlink()
        return original(item)
    original = agent_discovery.file_stamp
    monkeypatch.setattr(agent_discovery, "file_stamp", disappear)
    assert not rows()["CODEX"]["installed"]
    assert not command.exists()
