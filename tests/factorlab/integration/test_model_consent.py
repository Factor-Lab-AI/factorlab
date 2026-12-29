"""Consent must survive either database boundary without granting legacy jobs."""

import pytest

from factorlab.jobs.registry import digest
from test_project_studio import job, open_app, original, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team


def _interrupt(model, monkeypatch, *, committed=True):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rt = model.rt
    cfg = job(design=team(researcher=model.first), confirm_calls=True)
    execute = rt.jobs.command

    def interrupt(*args):
        if committed:
            execute(*args)
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(rt.jobs, "command", interrupt)
        with pytest.raises(SystemExit):
            rt.registry.dispatch(rt, "jobs", "start", cfg, "crash")
    return cfg


def test_confirmed_start_survives_a_lost_journal_commit(model, workspace, monkeypatch):
    cfg = _interrupt(model, monkeypatch)
    receipt = model.rt.jobs.receipt("crash")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    rt = open_app(workspace).state.studio
    replay = rt.registry.dispatch(rt, "jobs", "start", cfg, "crash")
    assert replay == receipt
    rid = replay["run_id"]
    assert rt.registry.granted(rt.jobs.detail(rid))
    rt.advance()
    rt.bridge()
    assert not model.calls()
    with pytest.raises(ValueError, match="IDEMPOTENCY_CONFLICT"):
        rt.registry.dispatch(rt, "jobs", "start", dict(cfg, confirm_calls=False), "crash")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rt = open_app(workspace).state.studio
    rt.bridge()
    rt.bridge()
    rt.advance()
    assert rt.registry.dispatch(rt, "jobs", "start", cfg, "crash") == receipt
    assert len(rt.jobs.list()) == len(model.calls()) == 1
    assert rt.jobs.detail(rid)["state"] == "completed"


def test_interrupted_before_start_needs_a_new_confirmed_request(model, workspace, monkeypatch):
    cfg = _interrupt(model, monkeypatch, committed=False)
    rt = open_app(workspace).state.studio
    assert not rt.jobs.list() and not rt.jobs.receipt("crash")
    for consent in (False, "true", 1):
        with pytest.raises(ValueError, match="CONFIRMATION"):
            rt.registry.dispatch(rt, "jobs", "start", dict(cfg, confirm_calls=consent), "crash")
    assert not model.calls() and not rt.jobs.list()
    replay = rt.registry.dispatch(rt, "jobs", "start", cfg, "crash")
    assert rt.registry.granted(rt.jobs.detail(replay["run_id"]))
    rt.advance()
    rt.bridge()
    assert len(model.calls()) == 1


@pytest.mark.parametrize("invalid", ["missing", "request", "config", "action"])
def test_no_grant_from_a_receipt_alone_or_mismatched_proof(model, workspace, monkeypatch, invalid):
    cfg = _interrupt(model, monkeypatch)
    with model.rt.registry._db() as db:
        if invalid == "missing":
            db.execute("DELETE FROM pending_model_grants")
        elif invalid == "request":
            db.execute("UPDATE intents SET request_sha=?", (digest(["start", {}]),))
        elif invalid == "config":
            db.execute("UPDATE pending_model_grants SET config_sha=?", (digest(cfg),))
        else:
            db.execute("UPDATE intents SET action='resume'")
    rt = open_app(workspace).state.studio
    rid = rt.jobs.receipt("crash")["run_id"]
    assert not rt.registry.granted(rt.jobs.detail(rid))
    rt.advance()
    rt.bridge()
    assert not model.calls()
    assert rt.model_detail(rt.jobs.detail(rid))["bridge_reason"] == "MODEL_CONFIRMATION_REQUIRED"
    with rt.registry._db() as db:
        assert not db.execute("SELECT * FROM pending_model_grants").fetchall()


def test_an_existing_private_job_cannot_inherit_a_new_confirmation(model, workspace, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rt = model.rt
    cfg = job(design=team(researcher=model.first))
    existing = rt.jobs.command("start", cfg, "legacy")
    try:
        rt.registry.dispatch(rt, "jobs", "start", dict(cfg, confirm_calls=True), "legacy")
        rejected = False
    except ValueError as exc:
        rejected = str(exc) == "IDEMPOTENCY_CONFLICT"
    assert rejected
    rt = open_app(workspace).state.studio
    assert not rt.registry.granted(rt.jobs.detail(existing["run_id"]))
    rt.advance()
    rt.bridge()
    assert not model.calls()


def test_same_process_replay_does_not_duplicate_a_durable_grant(model, monkeypatch):
    cfg = _interrupt(model, monkeypatch)
    rt = model.rt
    replay = rt.registry.dispatch(rt, "jobs", "start", cfg, "crash")
    assert rt.registry.granted(rt.jobs.detail(replay["run_id"]))
    assert len(rt.jobs.list()) == 1
    with rt.registry._db() as db:
        assert not db.execute("SELECT * FROM pending_model_grants").fetchall()


def test_replaying_with_missing_or_wrong_durable_proof_never_grants(model, monkeypatch, workspace):
    cfg = _interrupt(model, monkeypatch)
    rt = model.rt
    with rt.registry._db() as db:
        db.execute("UPDATE pending_model_grants SET config_sha=?", (digest({}),))
    with pytest.raises(ValueError, match="IDEMPOTENCY_CONFLICT"):
        rt.registry.dispatch(rt, "jobs", "start", cfg, "crash")
    rt = open_app(workspace).state.studio
    rt.advance()
    rt.bridge()
    assert not model.calls()


def test_duplicate_reservation_cannot_trigger_another_request(model, monkeypatch):
    from factorlab.six.model_runs import _reserve

    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rt = model.rt
    cfg = job(design=team(researcher=model.first), confirm_calls=True)
    rid = rt.registry.dispatch(rt, "jobs", "start", cfg, "once")["run_id"]
    rt.advance()
    run = rt.jobs.detail(rid)
    assert rt.registry.claim(run["handoff"]["handoff_id"])
    assert _reserve(rt, run, model.first) is None
    assert not model.calls()
