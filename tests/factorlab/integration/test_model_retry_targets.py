"""Changing the model for one handoff must not let a later retry retarget it silently."""

import pytest

from factorlab.jobs import bridge
from test_model_cli_pin import launcher
from test_project_studio import job, open_app, original, send, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team


def _fail_once(rt, monkeypatch):
    request = bridge.request_proposal

    def refuse(*args):
        request(*args)
        raise ValueError("MODEL_FAILED")

    with monkeypatch.context() as patch:
        patch.setattr(bridge, "request_proposal", refuse)
        rt.bridge()


def _first_failure(m, monkeypatch, *, design=None, count=1):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    if design is None:
        design = team(researcher=m.first, limit=5)
    cfg = job(design=design, confirm_calls=True, candidates=count, budget=count)
    rid = send(m.c, cfg, key="start")["run_id"]
    m.rt.advance()
    _fail_once(m.rt, monkeypatch)
    row = m.rt.model_detail(m.rt.jobs.detail(rid))
    assert row["model_calls"][0]["state"] == "failed" and len(m.calls()) == 1
    return dict(run_id=rid, profile_id=m.cli, handoff_id=row["handoff"]["handoff_id"],
                expected_revision=row["revision"], previous_id=row["model_calls"][0]["id"])


def _retry(rt, payload, key):
    try:
        return rt.registry.dispatch(rt, "models", "retry", payload, key)
    except ValueError as exc:
        return str(exc)


def test_changed_cli_on_second_retry_is_rejected_after_restart(launcher, monkeypatch, workspace):
    m = launcher
    first = _first_failure(m, monkeypatch)
    rid = first["run_id"]
    queued = _retry(m.rt, first, "switch")
    assert queued["state"] == "queued"
    _fail_once(m.rt, monkeypatch)
    row = m.rt.model_detail(m.rt.jobs.detail(rid))
    last = row["model_calls"][-1]
    assert last["profile_id"] == m.cli and last["state"] == "failed"
    assert "pin" not in str(last) and "1.0.0" not in str(last)
    assert m.log() == ["1.0.0 --version", "1.0.0 --version", "1.0.0 exec"]
    retry = dict(first, previous_id=last["id"])
    m.switch("2.0.0")
    rt = open_app(workspace).state.studio
    assert _retry(rt, first, "switch") == queued
    assert _retry(rt, retry, "same") == "CHANNEL_REVISION_STALE"
    rt.bridge()
    assert m.log()[-1] == "2.0.0 --version" and len(m.log()) == 4
    assert len(rt.model_detail(rt.jobs.detail(rid))["model_calls"]) == 2
    m.switch("1.0.0")
    assert _retry(rt, retry, "restore")["state"] == "queued"
    rt.bridge()
    rt.bridge()
    rt.advance()
    row = rt.model_detail(rt.jobs.detail(rid))
    assert row["state"] == "completed"
    assert [c["profile_id"] for c in row["model_calls"]] == [m.first, m.cli, m.cli]
    assert row["config"]["design"]["roles"]["researcher"] == m.first
    assert [a for a in m.log() if "exec" in a] == ["1.0.0 exec"] * 2


def test_explicit_switch_can_use_a_profile_assigned_to_another_zero_limit_role(
    launcher, monkeypatch, workspace
):
    m = launcher
    caps = {"researcher": 2, "analyst": 0}
    design = team(researcher=m.first, analyst=m.cli, limit=5, caps=caps)
    payload = _first_failure(m, monkeypatch, design=design, count=2)
    rid = payload["run_id"]
    assert m.log() == []
    assert _retry(m.rt, payload, "switch") == {"ok": True, "run_id": rid, "state": "queued"}
    assert _retry(m.rt, payload, "switch")["state"] == "queued"
    assert m.log() == ["1.0.0 --version"]
    rt = open_app(workspace).state.studio
    rt.bridge()
    rt.advance()  # Evaluate the first candidate.
    rt.advance()  # Create the second candidate's analyst handoff.
    rt.bridge()
    row = rt.model_detail(rt.jobs.detail(rid))
    assert row["handoff"]["context"]["role"] == "analyst"
    assert row["bridge_reason"] == "CALL_LIMIT"
    assert row["config"]["design"]["role_limits"] == caps
    assert not row["config"]["design"].get("service_pins")
    assert [(c["role"], c["state"]) for c in row["model_calls"]] == [
        ("researcher", "failed"), ("researcher", "success")
    ]
    assert m.log() == ["1.0.0 --version", "1.0.0 --version", "1.0.0 exec"]


def test_retry_target_survives_interruption_between_reservation_and_send(
    launcher, monkeypatch, workspace
):
    from factorlab.jobs import call_log

    m = launcher
    first = _first_failure(m, monkeypatch)
    rid = first["run_id"]
    assert _retry(m.rt, first, "switch")["state"] == "queued"
    begin = call_log.begin

    def interrupt(*args, **kwargs):
        begin(*args, **kwargs)
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(call_log, "begin", interrupt)
        with pytest.raises(SystemExit):
            m.rt.bridge()
    m.switch("2.0.0")
    rt = open_app(workspace).state.studio
    rt.bridge()
    rt.bridge()
    row = rt.model_detail(rt.jobs.detail(rid))
    last = row["model_calls"][-1]
    assert last["state"] == "interrupted"
    assert last["profile_id"] == m.cli
    assert m.log() == ["1.0.0 --version"]
    retry = dict(first, previous_id=last["id"])
    assert _retry(rt, retry, "original") == "CHANNEL_REVISION_STALE"
    assert _retry(rt, dict(retry, profile_id=m.second), "other")["state"] == "queued"
    rt.bridge()
    rt.advance()
    assert rt.jobs.detail(rid)["state"] == "completed"
    assert len(m.calls()) == 2
    assert m.log() == ["1.0.0 --version", "2.0.0 --version"]


def test_replacement_http_retry_requires_the_same_endpoint(launcher, monkeypatch, workspace):
    m = launcher
    first = _first_failure(m, monkeypatch)
    rid = first["run_id"]
    hosts = []

    def reject(scheme, host, port, *args):
        hosts.append((scheme, host, port))
        raise ValueError("refused")

    monkeypatch.setattr(bridge, "_post_json", reject)
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:56121/v1")
    profile = dict(name="alternate", mode="compatible", provider="LOCAL", model="fixture")
    pid = send(m.c, profile, "save", "profiles", "http")["id"]
    first["profile_id"] = pid
    assert _retry(m.rt, first, "switch")["state"] == "queued"
    m.rt.bridge()
    rt = open_app(workspace).state.studio
    last = rt.model_detail(rt.jobs.detail(rid))["model_calls"][-1]
    assert last["profile_id"] == pid and last["state"] == "failed"
    retry = dict(first, previous_id=last["id"])
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:56122/v1")
    assert _retry(rt, retry, "same") == "ENDPOINT_CHANGED"
    rt.bridge()
    assert hosts == [("http", "127.0.0.1", 56121)]


def test_missing_replacement_pin_never_falls_back_to_the_current_cli(launcher, monkeypatch):
    from factorlab.jobs import call_log

    m = launcher
    first = _first_failure(m, monkeypatch)
    assert _retry(m.rt, first, "switch")["state"] == "queued"
    _fail_once(m.rt, monkeypatch)
    row = m.rt.model_detail(m.rt.jobs.detail(first["run_id"]))
    monkeypatch.setattr(call_log, "service_pin", lambda *args: "")
    payload = dict(first, previous_id=row["model_calls"][-1]["id"])
    assert _retry(m.rt, payload, "legacy") == "CHANNEL_REVISION_STALE"
    assert m.log() == ["1.0.0 --version", "1.0.0 --version", "1.0.0 exec"]
