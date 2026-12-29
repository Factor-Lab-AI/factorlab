"""Studio model authorization is unambiguous and bound to the active project run."""
import json
import pytest

from test_project_studio import client, job, open_app, original, send, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team


def test_reject_duplicate_authorization_before_any_action(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    cfg = job(design=team(lead=model.first), confirm_calls=True)
    body = json.dumps(dict(action="start", payload=cfg, command_id="run"))
    before = model.c.get("/api/studio/records").json()
    for ambiguous in (
        body.replace('"confirm_calls": true', '"confirm_calls":false,"confirm_calls":true'),
        body.replace('"action":', '"action":"stop","action":'),
        body.replace('"lead":', '"lead":"manual","lead":'),
    ):
        assert ambiguous != body
        response = model.c.post("/api/studio/jobs", content=ambiguous, headers={"content-type":"application/json"})
        assert response.status_code == 422
        assert response.json()["code"] == "INVALID_COMMAND"
    assert not model.rt.jobs.list() and not model.calls()
    assert model.c.get("/api/studio/records").json() == before


@pytest.mark.parametrize("changed", ["project", "stage", "extra"])
def test_old_handoff_must_be_verified_before_the_next_role(model, monkeypatch, changed):
    import sqlite3

    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rt, c = model.rt, model.c
    cfg = job(design=team(lead="manual", researcher=model.first), confirm_calls=True)
    rid = send(c, cfg)["run_id"]
    rt.advance()
    hand = rt.jobs.detail(rid)["handoff"]
    send(c, dict(run_id=rid, handoff_id=hand["handoff_id"], proposal={"note":"check"}), "reply", key="reply")
    ctx = hand["context"]
    if changed == "project":
        ctx["binding"]["project_id"] = "unrelated"
    elif changed == "stage":
        ctx["proposal"]["lookback"] = 8
    else:
        monkeypatch.setattr("factorlab.jobs.studio.stage_roles", lambda *_: [])
    with sqlite3.connect(rt.jobs._db_path) as db:
        db.execute("UPDATE handoffs SET context_json=? WHERE handoff_id=?",
                   (json.dumps(ctx), hand["handoff_id"]))
    rt.advance()
    rt.bridge()
    assert not model.calls()
    row = rt.jobs.detail(rid)
    assert row["state"] == "failed" and row["reason"] == "HANDOFF_MISMATCH"


def test_handoffs_include_project_run_and_frozen_choices(workspace):
    app = open_app(workspace)
    rt = app.state.studio
    with client(app) as c:
        rid = send(c, job(design=team(researcher="manual")))["run_id"]
        rt.advance()
        hand = rt.jobs.detail(rid)["handoff"]
        bind = hand["context"]["binding"]
        assert bind.get("project_run_id") == rt.options["run_id"]
        assert bind["run_id"] == rid and bind["plugin_version"] == rt.options["catalog"]["L2"][0]["version"]
        from copy import deepcopy
        for key, bad in {"project_run_id":"old", "inputs":{}, "role":"engineer", "allowed":{},
                         "profile_id":"", "proposal_sha":"stale", "layer":"L4", "plugin":"fake",
                         "config_sha256":"obsolete", "project_id":"wrong"}.items():
            row = deepcopy(rt.jobs.detail(rid))
            row["handoff"]["context"]["binding"][key] = bad
            with pytest.raises(ValueError, match="HANDOFF_MISMATCH"):
                rt.verify_handoff(row, hand["handoff_id"])
