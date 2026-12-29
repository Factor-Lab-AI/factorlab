"""Crash points around the private retry queue and charging for rejected HTTP replies."""

import json
from types import SimpleNamespace

import pytest

from factorlab.jobs import bridge, call_log
from test_project_studio import open_app, original, workspace


@pytest.fixture
def job(workspace, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    base = workspace
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:53001/v1")
    data = SimpleNamespace(calls=[], rt=open_app(base).state.studio, base=base)

    def send(resource, action, payload, key):
        return data.rt.registry.dispatch(data.rt, resource, action, payload, key)

    def reply(*args):
        data.calls.append(json.loads(args[-2])["model"])
        if len(data.calls) == 1:
            raise ValueError("offline")
        return b'{"choices":[{"message":{"content":"{\\"approve\\":true}"}}]}'

    monkeypatch.setattr(bridge, "_post_json", reply)

    def save(model):
        profile = dict(mode="compatible", provider="LOCAL", name="model", model=model)
        return send("profiles", "save", profile, model)["id"]

    first, other = save("a"), save("b")
    roles = dict(lead="", analyst="", reviewer=first, engineer="", researcher="")
    design = dict(
        version=2,
        mode="explore",
        hypothesis="x",
        formula="",
        roles=roles,
        max_calls=2,
        role_limits={"reviewer": 2},
    )
    config = dict(
        design=design,
        layer="L2",
        dataset="project", confirm_calls=True,
        params={"plugin":"drift"},
        name="test",
        profile_id="",
        generations=1,
        iterations=1,
        candidates=1,
        budget=1,
        min_delta=0,
        patience=0,
        seed=7,
    )
    rid = send("jobs", "start", config, "go")["run_id"]

    def detail():
        return data.rt.model_detail(data.rt.jobs.detail(rid))

    data.rt.advance()
    data.rt.bridge()
    row = detail()
    data.payload = dict(
        run_id=rid,
        handoff_id=row["handoff"]["handoff_id"],
        profile_id=other,
        previous_id=row["model_calls"][0]["id"],
        expected_revision=row["revision"],
    )
    data.send = send
    data.detail = detail
    data.retry = lambda: send("models", "retry", data.payload, "try")
    data.receipt = data.retry()
    return data


def restart(job):
    job.rt = open_app(job.base).state.studio
    assert job.retry() == job.receipt
    job.rt.bridge()
    job.rt.bridge()


def test_crash_before_ledger(job, monkeypatch):
    def crash(*args, **kwargs):
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(call_log, "begin", crash)
        with pytest.raises(SystemExit):
            job.rt.bridge()
    assert job.calls == ["a"]
    restart(job)
    assert job.calls == ["a", "b"]
    job.rt.advance()
    restart(job)
    assert job.detail()["state"] == "completed"
    assert [r["state"] for r in job.detail()["model_calls"]] == ["failed", "success"]
    assert job.calls == ["a", "b"]


def test_crash_after_ledger(job, monkeypatch):
    begin = call_log.begin

    def crash(*args, **kwargs):
        begin(*args, **kwargs)
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(call_log, "begin", crash)
        with pytest.raises(SystemExit):
            job.rt.bridge()
    restart(job)
    row = job.detail()
    assert [r["state"] for r in row["model_calls"]] == ["failed", "interrupted"]
    assert (
        job.rt.registry.handoff_status(job.payload["handoff_id"]) == "manual_required"
    )
    assert job.calls == ["a"]
    previous = row["model_calls"][-1]["id"]
    with pytest.raises(ValueError, match="CALL_LIMIT"):
        job.send("models", "retry", dict(job.payload, previous_id=previous), "next")
    job.send(
        "jobs",
        "reply",
        dict(
            run_id=row["run_id"],
            handoff_id=job.payload["handoff_id"],
            proposal={"approve": True},
        ),
        "manual",
    )
    job.rt.advance()
    restart(job)
    assert job.calls == ["a"]
    assert (
        len(job.detail()["model_calls"]) == 2 and job.detail()["state"] == "completed"
    )


@pytest.mark.parametrize(
    "message",
    [
        dict(refusal="cannot answer", content=None),
        dict(refusal="cannot answer", content='{"approve":true}'),
        dict(tool_calls=[{"private": "ignored"}], content='{"approve":true}'),
    ],
)
def test_rejected_response_cost(job, monkeypatch, message):
    result = {"choices": [{"message": message}], "usage": {"cost_usd": 0.125}}
    monkeypatch.setattr(bridge, "_post_json", lambda *args: json.dumps(result).encode())
    job.rt.bridge()
    restart(job)
    row = job.detail()
    assert [r["cost_usd"] for r in row["model_calls"]] == [None, 0.125]
    assert row["state"] == "waiting" and row["model_calls"][-1]["state"] == "failed"
    assert not row["trials"] and not row["stages"]
    assert "cannot answer" not in str(row) and "ignored" not in str(row)
