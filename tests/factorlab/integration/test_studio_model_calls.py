"""Authorization, profile pinning and recovery through the public Studio adapter."""
import json
import sys
from types import SimpleNamespace

import pytest

from factorlab.jobs import bridge
from test_project_studio import client, job, open_app, original, send, workspace
from test_studio_model_roles import team


@pytest.fixture
def model(workspace, monkeypatch, tmp_path):
    # Use an approved synthetic executable. Never inherit a real catalog, home or CLI.
    home = tmp_path / "empty"
    home.mkdir()
    for key in ("PATH", "HOME", "CODEX_HOME"):
        monkeypatch.setenv(key, str(home))
    for key in ("FACTORLAB_ENABLE_MODEL_CALLS", "FACTORLAB_HTTP_MODELS", "FACTORLAB_CHANNELS_CATALOG"):
        monkeypatch.delenv(key, raising=False)
    out = tmp_path / "requests"
    program = tmp_path / "fake"
    program.write_text(f"""#!{sys.executable}
import json, os, sys
data = json.load(sys.stdin)
with open({str(out)!r}, 'a') as stream:
    print(json.dumps([sys.argv[1:], data]), file=stream)
fields = data['allowed_params']
reply = {{'approve':True, 'ok':True, 'lookback':8, 'ridge':0.1, 'count':1}}
print(json.dumps(next(({{k:v}} for k,v in reply.items() if k in fields), {{'note':'Ready'}})))
""")
    program.chmod(0o700)
    cfg = tmp_path / "approved.json"
    cfg.write_text(json.dumps({"commands":[dict(
        provider="LAB", name="Stub", executable=str(program), args=["{model}", "{effort}"],
        models=[{"id":"unit", "efforts":["low","high"]}], timeout_s=5)]}))
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(cfg))
    app = open_app(workspace)
    with client(app) as c:
        channels = c.get("/api/studio/channels").json()
        channel = next(row for row in channels if row["provider"] == "LAB")
        prof = dict(name="local", provider="LAB", mode="command", model="unit",
                    effort="high", revision=channel["revision"])
        first = send(c, prof, "save", "profiles", "p")["id"]
        second = send(c, dict(prof, effort="low"), "save", "profiles", "q")["id"]
        yield SimpleNamespace(c=c, first=first, second=second, rt=app.state.studio, program=program,
            calls=lambda: [json.loads(line) for line in out.read_text().splitlines()] if out.exists() else [])


def test_automatic_research_has_a_host_and_a_per_job_gate(model, monkeypatch, workspace):
    c, rt = model.c, model.rt
    cfg = job(design=team(researcher=model.first), name="PRIVATE_SENTINEL")
    def start(payload):
        return c.post("/api/studio/jobs", json=dict(action="start", payload=payload, command_id="go"))
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    payload = dict(cfg, confirm_calls=True)
    assert start(payload).status_code == 422
    assert start(payload).json().get("code") == "MODEL_CALLS_DISABLED"
    send(c, job(profile_id=model.first), status=422)
    send(c, dict(name="not a grant", config=cfg), "save", "templates")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    for missing in [{}, {"confirm_calls":0}, {"confirm_calls":1}, {"confirm_calls":"true"},
                    {"confirm_calls":None}, {"confirm_calls":False}]:
        assert start(cfg | missing).status_code == 422
    assert not model.calls() and not rt.jobs.list()
    result = start(payload)
    assert result.status_code == 200
    rid = result.json()["run_id"]
    assert start(payload).json() == result.json()
    assert "confirm_calls" not in rt.jobs.detail(rid)["config"]
    rt.advance()
    assert not model.calls()
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    app = open_app(workspace)
    rt = app.state.studio
    rt.bridge()
    assert not model.calls()
    assert rt.model_detail(rt.jobs.detail(rid))["model_calls"] == []
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rt.bridge()
    rt.bridge()
    assert len(model.calls()) == 1
    args, prompt = model.calls()[0]
    assert args == ["unit", "high"] and "PRIVATE_SENTINEL" not in str(prompt)
    assert prompt["allowed_params"]["lookback"] == {"type":"int", "enum":[5,3,8]}
    rt.advance()
    with client(app) as restored:
        row = restored.get("/api/studio/jobs/"+rid).json()
        assert row["model_profiles"][0]["id"] == model.first
        assert row["model_calls"][0]["state"] == "success"
        assert row["model_calls"][0]["cost_usd"] is None
        assert row["trials"][0]["metrics"]["params"] == {"lookback":8}
    assert len(model.calls()) == 1


@pytest.mark.parametrize("value", ["0", "", "banana", "2"])
def test_explicit_disabled_values_reject_confirmed_start(model, monkeypatch, value):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", value)
    payload = dict(job(design=team(researcher=model.first)), confirm_calls=True)
    response = model.c.post("/api/studio/jobs",
                            json=dict(action="start", payload=payload, command_id="disabled"))
    assert response.status_code == 422
    assert response.json()["code"] == "MODEL_CALLS_DISABLED"
    model.rt.advance()
    model.rt.bridge()
    assert not model.calls() and not model.rt.jobs.list()


def test_default_host_allows_confirmed_research_job(model, monkeypatch):
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS", raising=False)
    payload = dict(job(design=team(researcher=model.first)), confirm_calls=True)
    response = model.c.post("/api/studio/jobs",
                            json=dict(action="start", payload=payload, command_id="default-on"))
    assert response.status_code == 200, response.text
    rid = response.json()["run_id"]
    model.rt.advance()
    model.rt.bridge()
    assert len(model.calls()) == 1
    row = model.rt.model_detail(model.rt.jobs.detail(rid))
    assert row["model_calls"][0]["state"] == "success"


@pytest.mark.parametrize(("layer", "plugin", "expected"), [
    ("L2", "drift", {"lookback":8}),
    ("L3", "trend_score", {"ridge":0.1}),
    ("L4", "leaders", {"count":1}),
])
def test_registered_parameters_drive_all_roles(model, monkeypatch, layer, plugin, expected):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    c, rt = model.c, model.rt
    design = team(lead=model.first, researcher=model.second, engineer=model.second, reviewer=model.first, limit=4)
    rid = send(c, job(layer, plugin, design=design, confirm_calls=True))["run_id"]
    for _ in range(5):
        rt.advance()
        rt.bridge()
    row = c.get("/api/studio/jobs/"+rid).json()
    assert row["state"] == "completed"
    assert row["trials"][0]["metrics"]["params"] == expected
    assert [r["role"] for r in row["model_calls"]] == ["lead", "researcher", "engineer", "reviewer"]
    assert [args[1] for args, text in model.calls()] == ["high","low","low","high"]


@pytest.mark.parametrize("shared,caps", [(0,{}), (1,{"reviewer":0})])
def test_limit_requires_manual_takeover(model, monkeypatch, shared, caps):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    c, rt = model.c, model.rt
    rid = send(c, job(design=team(reviewer=model.first, limit=shared, caps=caps), confirm_calls=True))["run_id"]
    rt.advance()
    rt.bridge()
    row = c.get("/api/studio/jobs/"+rid).json()
    assert row["bridge_status"] == "manual_required"
    assert not model.calls() and not row["model_calls"]
    send(c, dict(run_id=rid, handoff_id=row["handoff"]["handoff_id"], proposal={"approve":True}), "reply", key="ok")
    rt.advance()
    assert rt.jobs.detail(rid)["state"] == "completed"


def test_explicit_trial_is_once_and_has_no_research_data(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    payload = dict(profile_id=model.first)
    for _ in range(2):
        assert send(model.c, payload, "test", "team", "once")["reason"] == "TEST_PASSED"
    assert len(model.calls()) == 1
    assert model.calls()[0][1]["allowed_params"] == {"ok":{"type":"bool"}}
    send(model.c, dict(profile_id=model.second), "test", "team", "once", 409)


def test_failed_retry_must_match_and_remain_authorized(model, monkeypatch, workspace):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    c, rt = model.c, model.rt
    http = dict(mode="compatible", provider="LOCAL", name="gateway", model="test")
    pid = send(c, http, "save", "profiles", "http")["id"]
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL","http://localhost:1234/v1")
    refused = {"choices":[{"message":{"refusal":"private", "content":None}}],"usage":{"cost_usd":0.25}}
    def refuse(*args):
        return json.dumps(refused).encode()
    monkeypatch.setattr(bridge, "_post_json", refuse)
    rid = send(c, job(design=team(reviewer=pid), confirm_calls=True))["run_id"]
    rt.advance()
    rt.bridge()
    row = c.get("/api/studio/jobs/"+rid).json()
    call = row["model_calls"][0]
    assert call["state"] == "failed" and call["cost_usd"] == 0.25
    payload = dict(run_id=rid, profile_id=model.second, handoff_id=row["handoff"]["handoff_id"],
                   expected_revision=row["revision"], previous_id=call["id"])
    for bad in [{"expected_revision":-1}, {"previous_id":"bad"}, {"handoff_id":"wrong"}]:
        send(c, payload | bad, "retry", "models", status=409 if "handoff_id" not in bad else 422)
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    send(c, payload, "retry", "models", status=422)
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    ack = send(c, payload, "retry", "models")
    assert send(c, payload, "retry", "models") == ack
    assert not model.calls()
    rt = open_app(workspace).state.studio
    rt.bridge()
    rt.advance()
    row = rt.model_detail(rt.jobs.detail(rid))
    assert row["state"] == "completed"
    assert row["config"]["design"]["roles"]["reviewer"] == pid
    assert [r["profile_id"] for r in row["model_calls"]] == [pid, model.second]
    assert len(model.calls()) == 1
