"""A rejected registration must identify the problem at every Studio entry point."""

import pytest

from factorlab.jobs import bridge, providers
from test_project_studio import job, original, send, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team


def test_stale_target_returns_the_same_code_before_any_inference(model, monkeypatch):
    m = model
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    m.program.write_text(m.program.read_text() + "\n# new version\n")
    payload = {"profile_id": m.first}
    for action in ("check", "probe", "test"):
        result = send(m.c, payload, action, "team", "stale-" + action)
        assert result == {"ok": True, "ready": False, "reason": "CHANNEL_REVISION_STALE"}
    request = job(design=team(researcher=m.first), confirm_calls=True)
    denied = send(m.c, request, key="begin", status=422)
    assert denied["code"] == "CHANNEL_REVISION_STALE"
    assert not m.calls() and not m.rt.jobs.list()


def test_removed_target_explains_automatic_failure_and_denies_retry(model, monkeypatch):
    m = model
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rid = send(m.c, job(design=team(researcher=m.first), confirm_calls=True))["run_id"]
    m.rt.advance()
    monkeypatch.delenv("FACTORLAB_CHANNELS_FILE")
    m.rt.bridge()
    path = "/api/studio/jobs/" + rid
    row = m.c.get(path).json()
    call, = row["model_calls"]
    assert call["error"] == "CHANNEL_UNKNOWN"
    retry = dict(run_id=rid, profile_id=m.first, expected_revision=row["revision"],
                 handoff_id=call["handoff_id"], previous_id=call["id"])
    denied = send(m.c, retry, "retry", "models", "retry-removed", 422)
    assert denied["code"] == "CHANNEL_UNKNOWN"
    assert len(m.c.get(path).json()["model_calls"]) == 1
    assert row["bridge_status"] == "manual_required" and not m.calls()


@pytest.mark.parametrize("reason,expected", [
    ("CHANNEL_EMPTY_RESPONSE", "CHANNEL_EMPTY_RESPONSE"),
    ("CHANNEL_RUN_FAILED", "CHANNEL_RUN_FAILED"),
    ("CHANNEL_UNSAFE", "CHANNEL_UNSAFE"),
    ("CHANNEL_PRIVATE_DIAGNOSTIC", "TEST_FAILED"),
    ("CHANNEL_RUN_FAILED: /private/info", "TEST_FAILED"),
])
def test_synthetic_trial_only_reports_known_codes(model, monkeypatch, reason, expected):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    def failure(*args):
        raise ValueError(reason)
    monkeypatch.setattr(bridge, "request_proposal", failure)
    result = send(model.c, {"profile_id": model.first}, "test", "team", "failing")
    assert result == {"ok": True, "ready": False, "reason": expected}


def test_unknown_check_diagnostic_is_not_an_api_error_code(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setattr(providers, "check", lambda _: dict(ready=False, reason="CHANNEL_SECRET_VALUE"))
    payload = job(design=team(lead=model.first), confirm_calls=True)
    assert send(model.c, payload, key="unknown", status=422)["code"] == "MODEL_UNAVAILABLE"
    assert not model.calls()
