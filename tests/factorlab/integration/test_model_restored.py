"""A temporary pause in model calls must not block manual handoff."""

from test_project_studio import client, open_app, original, send, workspace
from test_studio_recovery21 import job


def test_retry_on_a_disabled_host_can_be_taken_over(job, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    app = open_app(job.base)
    rt = app.state.studio
    rid = job.payload["run_id"]
    with client(app) as c:
        rt.bridge()
        row = c.get("/api/studio/jobs/" + rid).json()
        assert row["bridge_status"] == "manual_required"
        assert row["bridge_reason"] == "MODEL_CALLS_DISABLED"
        assert len(row["model_calls"]) == 1
        rejected = send(c, job.payload, "retry", "models", "new-retry", 422)
        assert rejected["code"] == "MODEL_CALLS_DISABLED"
        handoff_id = row["handoff"]["handoff_id"]
        send(c, dict(run_id=rid, handoff_id=handoff_id, proposal={"approve": True}), "reply", key="manual")
        rt.advance()
        monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
        rt.bridge()
        row = c.get("/api/studio/jobs/" + rid).json()
        assert job.calls == ["a"] and row["state"] == "completed"
        assert len(row["model_calls"]) == 1 and "bridge_reason" not in row


def test_ungranted_jobs_remain_manual_even_on_an_enabled_host(job):
    with job.rt.registry._db() as db:
        db.execute("DELETE FROM model_grants")
    app = open_app(job.base)
    rt = app.state.studio
    rt.bridge()
    with client(app) as c:
        row = c.get("/api/studio/jobs/" + job.payload["run_id"]).json()
        assert row["bridge_status"] == "manual_required"
        assert row["bridge_reason"] == "MODEL_CONFIRMATION_REQUIRED"
        rejected = send(c, job.payload, "retry", "models", "no-grant", 422)
        assert rejected["code"] == "MODEL_CONFIRMATION_REQUIRED"
        assert job.calls == ["a"]
