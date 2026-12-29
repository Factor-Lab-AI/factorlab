"""Fail closed when the host's HTTP allowlist is ambiguous."""
import json

import pytest

from factorlab.jobs import bridge, channels, providers


def test_broken_allowlist_does_not_enable_arbitrary_models(monkeypatch):
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.delenv("FACTORLAB_CHANNELS_FILE", raising=False)
    profile = dict(name="test", id="h", mode="compatible", provider="LOCAL", model="unlisted")
    for raw in ('{"LOCAL":[]}', "[]", "{", '{"LOCAL":[],"LOCAL":[]}',
                '{"LOCAL":[{"id":"a","efforts":[]},{"id":"a","efforts":[]}]}',
                '{"LOCAL":[{"id":"a","efforts":["A","A"]}]}'):
        monkeypatch.setenv("FACTORLAB_HTTP_MODELS", raw)
        assert providers.check(profile)["ready"] is False
        with pytest.raises(ValueError, match="CHANNEL_UNKNOWN"):
            providers.validate(profile)
    monkeypatch.delenv("FACTORLAB_HTTP_MODELS")
    assert providers.check(profile) == {"ready": True, "reason": "CONFIGURED"}


def test_guarded_entry_points_do_not_probe_or_invoke_while_off(monkeypatch):
    called = []
    def trace(*args, **kw):
        called.append(True)
        return dict(ready=True, ok=True)

    monkeypatch.setattr(channels, "check", trace)
    monkeypatch.setattr(channels, "validate", trace)
    monkeypatch.setattr(bridge, "request_proposal", trace)
    profile = dict(mode="command", provider="TEST", model="unit", effort="", revision="a"*64)
    for value in ("0", "", "true", " 1", "banana", "2"):
        monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", value)
        assert providers.calls_enabled() is False
        assert providers.check(profile, probe=True).get("reason") == "MODEL_CALLS_DISABLED"
        assert providers.smoke(profile) == providers.disabled_result()
        assert not called


def test_default_entry_points_allow_probe_and_demo_stays_off(monkeypatch):
    called = []
    def trace(*args, **kw):
        called.append(True)
        return dict(ready=True, ok=True)

    monkeypatch.setattr(channels, "check", trace)
    monkeypatch.setattr(bridge, "request_proposal", trace)
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS", raising=False)
    profile = dict(mode="command", provider="TEST", model="unit", effort="", revision="a"*64)
    assert providers.calls_enabled() is True
    assert providers.check(profile, probe=True) == {"ready": True, "ok": True}
    assert len(called) == 1
    called.clear()
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    assert providers.check(profile, probe=True)["ready"] is True
    assert len(called) == 1
    called.clear()
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", "[]")
    assert providers.calls_enabled() is False
    assert providers.check(profile, probe=True).get("reason") == "MODEL_CALLS_DISABLED"
    assert providers.smoke(profile) == providers.disabled_result()
    assert not called


def test_stale_profile_is_not_a_successful_static_check(monkeypatch):
    profile = dict(mode="cli", provider="CODEX", model="unit", effort="", revision="a"*64)
    entry = dict(mode="cli", provider="CODEX", installed=True, usable=True, revision="b"*64)
    monkeypatch.setattr(channels, "_snapshot", lambda: ([], {"CODEX": entry}))
    try:
        result = providers.check(profile)
    except ValueError as exc:
        result = exc
    assert result == {"ready":False, "reason":"CHANNEL_REVISION_STALE"}


def test_one_shot_test_sends_only_the_project_protocol(monkeypatch):
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS", raising=False)
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.delenv("FACTORLAB_HTTP_MODELS", raising=False)
    monkeypatch.delenv("FACTORLAB_CHANNELS_FILE", raising=False)
    prompts = []
    def send(*args):
        prompts.append(json.loads(json.loads(args[-2])["messages"][1]["content"]))
        return json.dumps({"choices":[{"message":{"content":'{"ok":true}'}}]}).encode()

    monkeypatch.setattr(bridge, "_post_json", send)
    profile = dict(name="test", id="h", mode="compatible", provider="LOCAL", model="unit")
    assert providers.smoke(profile)["ready"]
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    assert providers.smoke(profile)["ready"]
    assert len(prompts) == 2 and prompts[0] == prompts[1]
    assert prompts[0]["dataset"] == "project" and prompts[0]["allowed_params"] == {"ok":{"type":"bool"}}
