"""Expose a spent budget to the operator and keep manual work idle."""

from factorlab.jobs import call_log, channels
from factorlab.six import model_runs
from test_project_studio import job, original, send, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team

__all__ = ["original", "workspace", "model"]


def test_last_budget_unit_is_not_available_for_retry(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    def timeout(*args):
        raise ValueError("CHANNEL_TIMEOUT")
    monkeypatch.setattr(channels, "invoke", timeout)
    rt, c = model.rt, model.c
    design = team(reviewer=model.first, limit=2, caps={"reviewer":1})
    rid = send(c, job(design=design, confirm_calls=True))["run_id"]
    rt.advance()
    rt.bridge()
    row = c.get("/api/studio/jobs/" + rid).json()
    assert row.get("bridge_reason") == "CALL_LIMIT"
    assert row["bridge_status"] == "manual_required"
    assert row["model_calls"][0]["error"] == "CHANNEL_TIMEOUT"
    retry = dict(run_id=rid, expected_revision=row["revision"], previous_id=row["model_calls"][0]["id"],
                 profile_id=model.second, handoff_id=row["handoff"]["handoff_id"])
    assert send(c, retry, "retry", "models", "blocked", 422)["code"] == "CALL_LIMIT"


def test_waiting_for_manual_does_not_repeat_full_verification(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rt = model.rt
    design = team(researcher=model.first, limit=0)
    rid = send(model.c, job(design=design, confirm_calls=True))["run_id"]
    assert model_runs._claim(rt, rid) is None
    rt.advance()
    rt.bridge()
    verified = []
    monkeypatch.setattr(rt, "check_binding", lambda: verified.append(1))
    rt.bridge()
    rt.bridge()
    assert not verified
    assert not model.calls()
    assert rt.model_detail(rt.jobs.detail(rid))["bridge_reason"] == "CALL_LIMIT"


def test_invalid_ledger_never_sends_a_request(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    design = team(researcher=model.first)
    rid = send(model.c, job(design=design, confirm_calls=True))["run_id"]
    rt = model.rt
    rt.advance()
    def broken(*args, **kw):
        raise ValueError("CALL_LOG_INVALID")
    with monkeypatch.context() as patch:
        patch.setattr(call_log, "begin", broken)
        rt.bridge()
        assert not model.calls()
    rt.bridge()
    assert len(model.calls()) == 1
    assert rt.model_detail(rt.jobs.detail(rid))["model_calls"][0]["state"] == "success"


def test_mixed_manual_and_automatic_team_never_claims_the_manual_role(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rt = model.rt
    design = team(lead="manual", reviewer=model.first)
    rid = send(model.c, job(design=design, confirm_calls=True))["run_id"]
    rt.advance()
    rt.bridge()
    assert model_runs._claim(rt, rid) is None
    assert not model.calls()


def test_invalid_team_commands_are_rejected_before_adapters(model, monkeypatch):
    c = model.c
    for action in ("check", "probe", "test", "save"):
        fake = {"profile_id":model.first, "executable":"forbidden"}
        res = send(c, fake, action, "team", action, 422)
        assert res["code"] in ("INVALID_COMMAND", "INVALID_PROFILE")
    for caps in ({"reviewer":10001}, {"lead":True}, {"reviewer":1.5}):
        send(c, dict(name="test", roles=team()["roles"], role_limits=caps), "save", "teams", status=422)
    unknown = dict(profile_id="missing")
    assert send(c, unknown, "test", "team", "unknown", 422)["code"] == "PROFILE_NOT_FOUND"
    from factorlab.jobs import preferences

    def rejected(*args):
        return "team", {"ok": False, "error": "INVALID_TEAM"}

    monkeypatch.setattr(model.rt, "extra", rejected)
    assert send(c, {"profile_id":model.first}, "check", "team", "bad-probe", 422)["code"] == "INVALID_TEAM"
    monkeypatch.setattr(preferences, "project_team_save", rejected)
    assert send(c, {"roles":team()["roles"]}, "save", "team", "bad", 422)["code"] == "INVALID_TEAM"
    assert not model.calls()


def test_retry_cannot_use_manual_profile_or_a_legacy_grant(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    def timeout(*args):
        raise ValueError("CHANNEL_TIMEOUT")
    monkeypatch.setattr(channels, "invoke", timeout)
    rt, c = model.rt, model.c
    manual = send(c, dict(mode="manual", name="person", provider="USER", model="human"),
                  "save", "profiles", "manual")["id"]
    rid = send(c, job(design=team(reviewer=model.first), confirm_calls=True), key="auto")["run_id"]
    rt.advance()
    rt.bridge()
    row = c.get("/api/studio/jobs/" + rid).json()
    retry = dict(run_id=rid, expected_revision=row["revision"], previous_id=row["model_calls"][0]["id"],
                 profile_id=manual, handoff_id=row["handoff"]["handoff_id"])
    assert send(c, retry, "retry", "models", "no-manual", 422)["code"] == "MODEL_UNAVAILABLE"
    legacy = send(c, job(profile_id=manual), key="legacy")["run_id"]
    rt.advance()
    row = c.get("/api/studio/jobs/" + legacy).json()
    retry.update(run_id=legacy, expected_revision=row["revision"], profile_id=model.first,
                 handoff_id=row["handoff"]["handoff_id"])
    monkeypatch.setattr(rt.registry, "granted", lambda _: True)
    assert send(c, retry, "retry", "models", "no-legacy", 422)["code"] == "INVALID_HANDOFF"
    assert not model.calls()
