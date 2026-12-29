"""Check actual transport and parsing boundaries without ever contacting a provider."""

from __future__ import annotations

import hashlib
import json
import sys
from types import ModuleType

import pytest

import factorlab
from factorlab.jobs import bridge, providers

PROFILE = dict(id="p1", provider="LOCAL", model="lab-v1", mode="compatible", name="private")
CALL = dict(
    handoff_id="example",
    context={"role": "researcher", "iteration": 1},
    allowed_params={"lookback": {"type": "int", "min": 1, "max": 30}},
)
CONFIG = dict(layer="L2", dataset="project", params={}, seed=1)


@pytest.fixture
def events(monkeypatch):
    rows = []
    # Capture the structured payload before serialization, including any accidental raw data.
    sink = ModuleType("factorlab.diagnostics")
    sink.emit = lambda event, **fields: rows.append(dict(event=event, **fields))
    monkeypatch.setattr(factorlab, "diagnostics", sink, raising=False)
    monkeypatch.setitem(sys.modules, "factorlab.diagnostics", sink)
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:1000/v1")
    monkeypatch.setenv("FACTORLAB_LOCAL_API_KEY", "PRIVATE_SENTINEL")
    return rows


def complete(content, usage=None):
    return json.dumps(
        dict(choices=[dict(message=dict(content=content))], usage=usage or {})
    ).encode()


def test_success_and_failed_proposals_include_safe_metering_and_no_private_content(
    events, monkeypatch
):
    msg = '{"lookback":7}'
    next_reply = [
        complete(msg, dict(prompt_tokens=27, completion_tokens=6, cost_usd=0.017)),
        complete("PRIVATE_SENTINEL", dict(input_tokens=12, output_tokens=4, cost_usd=0)),
        complete(msg, dict(input_tokens=True, output_tokens=-8, cost_usd="0.04")),
    ]
    monkeypatch.setattr(bridge, "_post_json", lambda *a: next_reply.pop(0))
    assert bridge.request_proposal(PROFILE, CALL, CONFIG) == {"lookback": 7}
    with pytest.raises(ValueError, match="model proposal rejected"):
        bridge.request_proposal(PROFILE, CALL, CONFIG)
    assert bridge.request_proposal(PROFILE, CALL, CONFIG) == {"lookback": 7}
    assert [e["event"] for e in events] == ["model.start", "model.result"] * 3
    ok, bad, missing = events[1::2]
    assert ok["status"] == "success" and ok["operation"] == "research"
    assert ok["model"] == "lab-v1" and ok["provider"] == "LOCAL" and ok["role"] == "researcher"
    assert ok["reply_sha256"] == hashlib.sha256(msg.encode()).hexdigest()
    assert ok["result_fields"] == ["lookback"] and ok["reply_format"] == "json"
    assert ok["duration_ms"] >= 0 and ok["input_tokens"] == 27 and ok["output_tokens"] == 6
    assert ok["cost_usd"] == 0.017 and bad["cost_usd"] == 0 and bad["input_tokens"] == 12
    assert bad["status"] == "failed" and bad["code"] == "CHANNEL_OUTPUT_PARSE_FAILED"
    assert bad["reply_format"] == "text" and bad["output_tokens"] == 4
    for key in ("cost_usd", "input_tokens", "output_tokens"):
        assert missing.get(key) is None
    assert all(s not in json.dumps(events) for s in ("PRIVATE_SENTINEL", "http://", msg, "private"))


def test_transport_error_and_refusal_are_distinguishable_with_no_body(events, monkeypatch):
    def fail(*args):
        raise TimeoutError("PRIVATE_SENTINEL /private")

    monkeypatch.setattr(bridge, "_post_json", fail)
    with pytest.raises(ValueError):
        bridge.request_proposal(PROFILE, CALL, CONFIG)
    monkeypatch.setattr(
        bridge,
        "_post_json",
        lambda *a: json.dumps(
            {"usage": {"cost_usd": 0.4}, "choices": [{"message": {"refusal": "PRIVATE_SENTINEL"}}]}
        ).encode(),
    )
    with pytest.raises(ValueError):
        bridge.request_proposal(PROFILE, CALL, CONFIG)
    assert [e.get("code") for e in events[1::2]] == ["CHANNEL_TIMEOUT", "MODEL_REFUSED"]
    assert events[-1]["cost_usd"] == 0.4 and bridge.last_cost.get() == 0.4
    assert "PRIVATE_SENTINEL" not in json.dumps(events)


def test_trial_false_is_not_a_success_and_does_not_count_twice(events, monkeypatch):
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS", raising=False)
    monkeypatch.setattr(providers, "require_ready", lambda profile: None)
    monkeypatch.setattr(bridge, "_post_json", lambda *a: complete('{"ok":false}'))
    assert providers.smoke(PROFILE)["reason"] == "TEST_FAILED"
    assert [r.get("operation") for r in events] == ["trial", "trial"]
    assert events[-1]["code"] == "TEST_FAILED" and events[-1]["status"] == "failed"
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    assert providers.smoke(PROFILE)["reason"] == "MODEL_CALLS_DISABLED" and len(events) == 2


@pytest.mark.parametrize(
    "raw,code",
    [
        ("not JSON", "HYPOTHESIS_REPLY_INVALID"),
        ('{"spec":{"operator":"shell"}}', "HYPOTHESIS_SPEC_INVALID"),
    ],
)
def test_plugin_validation_retains_specific_error_at_model_boundary(events, raw, code):
    from factorlab import model_events
    from factorlab.six.hypotheses.spec import parse_reply

    with pytest.raises(ValueError, match=code):
        model_events.exchange(
            PROFILE,
            layer="L2",
            operation="hypothesis",
            skill="factorlab-factors",
            invoke=lambda: raw,
            parse=lambda value: parse_reply(value, layer="L2"),
        )
    assert events[-1]["code"] == code
    assert events[-1]["result_type"] == "invalid"
    assert events[-1]["result_kind"] == "failure"
    assert raw not in json.dumps(events)
