"""A local preflight failure keeps the prior saveable draft; new work or cancel invalidates it."""

from __future__ import annotations

import json

from test_l1_authoring import post, save
from test_l1_inference import channel as channel, original as original, workspace as workspace


def test_local_preflight_failure_keeps_prior_draft_saveable(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"recipe":{"days":64}}')
    draft = post(c, "generate", body, "draft-a")["preview"]
    assert draft["days"] == 64
    assert len(calls.read_text().splitlines()) == 1
    follow = body | dict(prior=draft["draft_id"], message="增加两天")
    post(c, "generate", follow | dict(confirm_calls=False), "preflight-1", code="MODEL_CONFIRMATION_REQUIRED")
    post(
        c,
        "generate",
        follow | dict(model=body["model"] | {"revision": "0" * 64}),
        "preflight-2",
        code="CHANNEL_REVISION_STALE",
    )
    post(
        c,
        "generate",
        follow | dict(model=body["model"] | {"mode": "bogus"}),
        "preflight-3",
        code="INVALID_PROFILE",
    )
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    post(c, "generate", follow, "preflight-4", code="MODEL_CALLS_DISABLED")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    assert len(calls.read_text().splitlines()) == 1
    res = c.post(
        "/api/studio/production",
        json={"command_id": "save-a", "action": "save", "payload": save(body, draft)},
    )
    assert res.status_code == 200 and res.json().get("ok") is True, res.text
    result = res.json()
    assert result["revision"] == 1
    assert result["release"]["release_sha256"] == draft["release_sha256"]


def test_successful_new_generation_invalidates_prior_draft(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"recipe":{"days":64}}')
    draft = post(c, "generate", body, "draft-a")["preview"]
    output.write_text('{"recipe":{"days":80}}')
    follow = body | dict(prior=draft["draft_id"], message="增加两天")
    second = post(c, "generate", follow, "draft-b")["preview"]
    assert second["days"] == 80
    assert len(calls.read_text().splitlines()) == 2
    post(c, "save", save(body, draft), "save-old", code="PRODUCTION_INVALID_DRAFT")
    result = post(c, "save", save(body, second), "save-new")
    assert result["revision"] == 1
    assert result["release"]["release_sha256"] == second["release_sha256"]


def test_failed_outbound_generation_invalidates_prior_draft(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"recipe":{"days":64}}')
    draft = post(c, "generate", body, "draft-a")["preview"]
    output.write_text("not json")
    follow = body | dict(prior=draft["draft_id"], message="增加两天")
    post(c, "generate", follow, "draft-b", code="CHANNEL_OUTPUT_INVALID")
    assert len(calls.read_text().splitlines()) == 2
    post(c, "save", save(body, draft), "save-old", code="PRODUCTION_INVALID_DRAFT")


def test_cancel_invalidates_draft_from_that_request(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"recipe":{"days":64}}')
    draft = post(c, "generate", body, "draft-a")["preview"]
    cancel = post(c, "cancel", dict(run_id=body["run_id"], target="draft-a"), "cancel-a")
    assert cancel["status"] == "cancelled"
    post(c, "save", save(body, draft), "save-a", code="PRODUCTION_INVALID_DRAFT")
    assert len(calls.read_text().splitlines()) == 1
