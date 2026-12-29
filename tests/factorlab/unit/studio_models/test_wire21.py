"""Real bridge with synthetic transports. No network or model process."""

import json
import sys
from types import SimpleNamespace

import pytest

from factorlab.jobs import bridge, providers
from factorlab.jobs.registry import Registry
from factorlab.six.studio import Runtime

CLI = dict(
    name="Model",
    provider="X",
    model="small",
    mode="command",
    effort="",
    revision="a" * 64,
)
API = dict(name="HTTP", provider="LOCAL", model="abc", mode="compatible")
HAND = dict(
    handoff_id="abc",
    context={"history": ["not sent"], "summary": "secret text", "iteration": 1},
    allowed_params={"horizon": {"type": "int", "min": 1, "max": 4}},
)
CONFIG = dict(layer="L2", dataset="sp500", params={}, seed=8)


@pytest.fixture
def wire(tmp_path, monkeypatch):
    import factorlab.jobs as jobs

    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    calls = []
    adapter = SimpleNamespace(
        _load_commands=lambda: [],
        validate=lambda profile: None,
        check=lambda p, probe=False: dict(ready=True, reason="CONFIGURED"),
        invoke=lambda p, s: calls.append((p, json.loads(s))) or '{"horizon":2}',
    )
    monkeypatch.setitem(sys.modules, "factorlab.jobs.channels", adapter)
    monkeypatch.setattr(jobs, "channels", adapter, raising=False)
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://localhost:65530/v1")
    rt = Runtime.__new__(Runtime)
    rt.state = tmp_path
    rt.registry = Registry(tmp_path)
    return rt, adapter, calls


def test_command_wire(wire):
    rt, adapter, calls = wire
    inp = dict(
        HAND,
        context=dict(
            HAND["context"], history=[], summary="Pick horizon", other="private"
        ),
    )
    profile = CLI | dict(id="a")
    try:
        reply = bridge.request_proposal(profile, inp, CONFIG)
    except ValueError:
        reply = None
    assert reply == {"horizon": 2}
    p, prompt = calls[0]
    assert p == profile and "private" not in str(prompt)
    assert prompt["allowed_params"] == HAND["allowed_params"] and prompt["instruction"]
    for bad in ['{"horizon":5}', '{"bad":true}', "not-json"]:
        adapter.invoke = lambda *args: bad
        with pytest.raises(ValueError, match="rejected"):
            bridge.request_proposal(profile, inp, CONFIG)


def test_synthetic_trial(wire):
    rt, adapter, calls = wire
    dispatch = lambda *args: rt.registry.dispatch(rt, *args)
    pid = dispatch("profiles", "save", CLI, "create")["id"]

    def respond(profile, raw):
        calls.append(json.loads(raw))
        return '{"ok":true}'

    adapter.invoke = respond
    payload = dict(profile_id=pid)
    assert dispatch("team", "check", payload, "s")["ready"]
    assert not calls
    try:
        result = dispatch("team", "test", payload, "t")
    except ValueError:
        result = {"ready": False}
    assert result["ready"] and result["reason"] == "TEST_PASSED"
    assert dispatch("team", "test", payload, "t") == result
    assert len(calls) == 1 and calls[0]["allowed_params"] == {"ok": {"type": "bool"}}
    with pytest.raises(ValueError, match="CONFLICT"):
        dispatch("team", "test", dict(profile_id="bad"), "t")
    adapter.invoke = lambda *a: "not-json"
    assert not dispatch("team", "test", payload, "bad")["ready"]

    def interrupted(*a):
        raise SystemExit()

    adapter.invoke = interrupted
    with pytest.raises(SystemExit):
        dispatch("team", "test", payload, "crash")
    rt.registry = Registry(rt.state)
    rt.registry.recover(rt)
    assert dispatch("team", "test", payload, "crash")["reason"] == "TEST_INTERRUPTED"
    manual = dispatch("profiles", "save", dict(API, mode="manual"), "create2")["id"]
    with pytest.raises(ValueError):
        dispatch("team", "test", dict(profile_id=manual), "m")


def test_effort_and_cost(wire, monkeypatch):
    _, _, sent = wire
    monkeypatch.setenv(
        "FACTORLAB_HTTP_MODELS", '{"LOCAL":[{"id":"abc","efforts":["high"]}]}'
    )
    rev = next(providers._http())["revision"]

    def respond(*args):
        sent.append(json.loads(args[-2]))
        return json.dumps(
            {
                "choices": [{"message": {"content": '{"horizon":2}'}}],
                "usage": {"cost_usd": 0.025},
            }
        ).encode()

    monkeypatch.setattr(bridge, "_post_json", respond)
    p = dict(API, id="v", revision=rev, effort="high")
    assert bridge.request_proposal(p, HAND, CONFIG) == {"horizon": 2}
    assert sent[0].get("reasoning_effort") == "high" and bridge.last_cost.get() == 0.025
    with pytest.raises(ValueError):
        bridge.request_proposal(dict(p, effort="max"), HAND, CONFIG)
    assert len(sent) == 1


def test_claim_conflict(wire):
    rt, adapter, calls = wire
    p = rt.registry.dispatch(rt, "profiles", "save", CLI, "p")["id"]
    with rt.registry._db() as db:
        db.execute(
            "INSERT INTO intents VALUES('team','dup','now','save','original','local')"
        )
    error = ""
    try:
        rt.registry.dispatch(rt, "team", "test", dict(profile_id=p), "dup")
    except ValueError as exc:
        error = str(exc)
    assert "CONFLICT" in error and not calls


def test_legacy_local(wire, monkeypatch):
    rt, adapter, calls = wire
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "https://remote.invalid/v1")
    monkeypatch.setattr(bridge, "_post_json", lambda *a: calls.append(1) or b"{}")
    with pytest.raises(ValueError):
        bridge.request_proposal(dict(API, id="test"), HAND, CONFIG)
    assert not calls
