"""Live private command, job and model ledgers against a fake remote service."""

import json

import pytest

from factorlab.jobs import bridge
from test_project_studio import open_app, original, workspace


def test_two_calls_one_job_revision(workspace, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    runtime = open_app(workspace).state.studio

    def send(resource, action, data, cid):
        return runtime.registry.dispatch(runtime, resource, action, data, cid)

    def status():
        return runtime.model_detail(runtime.jobs.detail(rid))

    history = []

    def reply(*args):
        history.append(json.loads(args[-2])["model"])
        if len(history) == 1:
            raise ValueError("do not disclose")
        return b'{"usage":{"cost_usd":0.03},"choices":[{"message":{"content":"{\\"approve\\":true}"}}]}'

    monkeypatch.setattr(bridge, "_post_json", reply)
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:53000/v1")
    prof = dict(mode="compatible", provider="LOCAL", name="helper", model="one")
    first = send("profiles", "save", prof, "f")["id"]
    second = send("profiles", "save", dict(prof, model="two"), "s")["id"]
    roles = dict(lead="", analyst="", engineer="", reviewer=first, researcher="")
    design = dict(
        version=2,
        mode="explore",
        hypothesis="流动性",
        formula="",
        roles=roles,
        role_limits={"reviewer": 2},
        max_calls=2,
    )
    cfg = dict(
        name="ledger",
        layer="L2",
        dataset="project", confirm_calls=True,
        params={"plugin":"drift"},
        profile_id="",
        generations=1,
        iterations=1,
        candidates=1,
        budget=1,
        min_delta=0,
        patience=0,
        seed=7,
        design=design,
    )
    rid = send("jobs", "start", cfg, "launch")["run_id"]
    runtime.advance()
    runtime.bridge()
    row = status()
    retry = dict(
        run_id=rid,
        handoff_id=row["handoff"]["handoff_id"],
        profile_id=second,
        previous_id=row["model_calls"][0]["id"],
        expected_revision=row["revision"],
    )
    for payload in (
        dict(retry, extra=1),
        dict(retry, expected_revision=False),
        dict(retry, previous_id=""),
    ):
        with pytest.raises(ValueError):
            send("models", "retry", payload, "bad")
    receipt = send("models", "retry", retry, "new")
    runtime = open_app(workspace).state.studio
    runtime.bridge()
    runtime.bridge()
    assert history == ["one", "two"]
    assert send("models", "retry", retry, "new") == receipt
    runtime.advance()
    runtime = open_app(workspace).state.studio
    runtime.bridge()
    row = status()
    assert [(r["state"], r["cost_usd"]) for r in row["model_calls"]] == [
        ("failed", None),
        ("success", 0.03),
    ]
    assert row["state"] == "completed" and row["config"]["design"]["roles"] == roles
    assert "do not disclose" not in str(row)
