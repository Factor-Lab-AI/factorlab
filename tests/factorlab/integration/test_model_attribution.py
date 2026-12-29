"""The installed Studio must distinguish the assignee from the actual respondent."""

import pytest

from factorlab.jobs import bridge, call_log
from test_project_studio import client, job, open_app, original, send, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team


def _failure(m, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rid = send(m.c, job(design=team(researcher=m.first, reviewer="manual"), confirm_calls=True))["run_id"]
    m.rt.advance()
    with monkeypatch.context() as patch:
        patch.setattr(bridge, "request_proposal", lambda *_: {"lookback": -1})
        m.rt.bridge()
    row = m.c.get("/api/studio/jobs/" + rid).json()
    assert row["bridge_status"] == "manual_required"
    return dict(run_id=rid, handoff_id=row["handoff"]["handoff_id"], profile_id=m.second,
                previous_id=row["model_calls"][0]["id"], expected_revision=row["revision"])


def test_stage_identifies_the_replacement_that_replied(model, monkeypatch, workspace):
    m = model
    retry = _failure(m, monkeypatch)
    path = "/api/studio/jobs/" + retry["run_id"]
    send(m.c, retry, "retry", "models", "replace")
    m.rt.bridge()
    m.rt.advance()
    row = m.c.get(path).json()
    assert row["stages"][0].get("reply_profile_id") == m.second
    assert row["stages"][0]["profile_id"] == m.first
    assert row["stages"][0]["handoff_id"] == retry["handoff_id"]
    assert row["config"]["design"]["roles"]["researcher"] == m.first
    assert [call["profile_id"] for call in row["model_calls"]] == [m.first, m.second]
    # Audit annotations must not leak into the immutable binding of the next stage.
    assert row["handoff"]["context"]["stages"] == [
        dict(index=0, role="researcher", profile_id=m.first, proposal={"lookback": 8})
    ]
    send(m.c, dict(run_id=retry["run_id"], handoff_id=row["handoff"]["handoff_id"],
                   proposal={"approve": True}), "reply", key="review")
    m.rt.advance()
    with client(open_app(workspace)) as restored:
        complete = restored.get(path).json()
    assert complete["state"] == "completed"
    assert [s["reply_profile_id"] for s in complete["stages"]] == [m.second, "manual"]
    assert len(m.calls()) == 1


def test_takeover_and_saved_manual_profiles_are_identified_as_manual(model, monkeypatch):
    m = model
    retry = _failure(m, monkeypatch)
    path = "/api/studio/jobs/" + retry["run_id"]
    send(m.c, dict(run_id=retry["run_id"], handoff_id=retry["handoff_id"],
                   proposal={"lookback": 3}), "reply", key="human")
    row = m.c.get(path).json()
    assert row["stages"][0].get("reply_profile_id") == "manual"
    assert row["stages"][0]["profile_id"] == m.first
    assert row["model_calls"][0]["state"] == "failed"
    m.rt.advance()  # The first task must reach its reviewer before scheduling a new task.
    pid = send(m.c, dict(mode="manual", name="person", provider="USER", model="human"),
               "save", "profiles", "manual-profile")["id"]
    run = send(m.c, job(design=team(lead=pid)), key="manual-job")["run_id"]
    m.rt.advance()
    hid = m.rt.jobs.detail(run)["handoff"]["handoff_id"]
    send(m.c, dict(run_id=run, handoff_id=hid, proposal={"note": "🦉" * 500}), "reply", key="person")
    row = m.c.get("/api/studio/jobs/" + run).json()
    assert row["stages"][0]["reply_profile_id"] == "manual"
    assert row["stages"][0]["profile_id"] == pid
    assert not row["model_calls"] and not m.calls()


def test_stage_uses_committed_response_even_before_terminal_ledger_entry(model, monkeypatch, workspace):
    m = model
    retry = _failure(m, monkeypatch)
    path = "/api/studio/jobs/" + retry["run_id"]
    send(m.c, retry, "retry", "models", "change")

    def exit_after_reply(*args, **kwargs):
        raise SystemExit()

    with monkeypatch.context() as patch:
        patch.setattr(call_log, "finish", exit_after_reply)
        with pytest.raises(SystemExit):
            m.rt.bridge()
    before = m.c.get(path).json()
    assert before["model_calls"][-1]["state"] == "running"
    assert before["stages"][0].get("reply_profile_id") == m.second
    with client(open_app(workspace)) as restored:
        after = restored.get(path).json()
    assert after["model_calls"][-1]["state"] == "success"
    assert after["stages"] == before["stages"]
    assert len(m.calls()) == 1
