"""Adversarial schedules at the boundary between plugin registration and the job queue."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event, current_thread

import pytest
from test_hypotheses_flow import (
    L2_SPEC_1,
    channel_runtime,
    count_calls,
    job_config,
    payload,
    reply,
    run_job,
    start_payload,
)
from test_project_studio import client, open_app, original, workspace

__all__ = ["channel_runtime", "original", "workspace"]


def propose(fixture):
    rt = fixture["runtime"]
    reply(fixture, {"spec": L2_SPEC_1})
    body = payload(rt, "L2", "比较收盘收益，窗口为三日或五日", fixture["model"])
    result = rt.hypotheses.dispatch("generate", body, "design-1", "visitor")
    assert result.get("status") == "ready"
    draft = result["preview"]
    assert draft["plugin"]["id"] != "drift"
    return rt, draft, start_payload(rt, draft, job_config(draft))


class GateProbe:
    """Wake a paused publisher as soon as the first consumer has actually hit its queue lock."""

    def __init__(self, lock, boundary):
        self.inner = lock
        self.boundary = boundary

    def __enter__(self):
        if not self.inner.acquire(blocking=False):
            if current_thread().name.startswith("consumer"):
                self.boundary.set()
            self.inner.acquire()
        return self

    def __exit__(self, *_):
        self.inner.release()


def test_first_consumer_cannot_outrun_the_verified_catalog(channel_runtime, monkeypatch):
    rt, draft, body = propose(channel_runtime)
    name = draft["plugin"]["id"]
    initial = {x["id"] for x in rt.options["catalog"]["L2"]}
    assert name not in initial
    admitted, boundary = Event(), Event()
    snapshot = {}
    real = rt.registry.dispatch
    monkeypatch.setattr(rt.jobs, "_mutex", GateProbe(rt.jobs._mutex, boundary))

    def pause(*a, **kw):
        booked = real(*a, **kw)
        snapshot["id"] = booked["run_id"]
        admitted.set()
        assert boundary.wait(8), "first step failed to reach the controlled scheduling point"
        snapshot["before_publish"] = rt.jobs.detail(booked["run_id"])
        return booked

    def consume():
        assert admitted.wait(8)
        try:
            # A second page must not see a preview as an already published plugin.
            with client(channel_runtime["app"]) as tab:
                snapshot["visible"] = {
                    x["id"] for x in tab.get("/api/studio/options").json()["catalog"]["L2"]
                }
            rt.advance()
        finally:
            boundary.set()

    monkeypatch.setattr(rt.registry, "dispatch", pause)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="consumer") as pool:
        first = pool.submit(consume)
        result = rt.hypotheses.dispatch("start", body, "start", "visitor")
        first.result(timeout=10)
    assert snapshot["visible"] == initial
    assert snapshot["before_publish"]["trials"] == [], "worker evaluated an unpublished plugin"
    assert result["run_id"] == snapshot["id"]
    assert rt.hypotheses.dispatch("start", body, "start", "visitor") == result
    assert count_calls(channel_runtime) == 1
    finished = run_job(rt, result["run_id"])
    assert finished["state"] == "completed" and finished["completed"] == 2
    assert {r["metrics"]["plugin"] for r in finished["trials"]} == {name}
    assert len(rt.jobs.list()) == 1


def test_simultaneous_identical_start_is_one_registration_and_one_search(channel_runtime):
    rt, draft, body = propose(channel_runtime)

    def start(_):
        return rt.hypotheses.dispatch("start", body, "same", "visitor")

    with ThreadPoolExecutor(max_workers=3) as callers:
        receipts = list(callers.map(start, range(3)))
    assert receipts[0] == receipts[1] == receipts[2]
    assert len(rt.jobs.list()) == len(rt.hypotheses.listing("L2")["plugins"]) == 1
    assert run_job(rt, receipts[0]["run_id"])["completed"] == 2
    assert count_calls(channel_runtime) == 1


class Interrupted(BaseException):
    """Simulate a hard exit. Error handlers must not turn this into a fresh attempt."""


@pytest.mark.parametrize("queued", (False, True))
def test_interrupted_publication_reconciles_from_the_exact_job_receipt(
    channel_runtime, monkeypatch, queued
):
    rt, draft, body = propose(channel_runtime)
    actual = rt.registry.dispatch

    def interrupt(*args, **kwargs):
        if queued:
            actual(*args, **kwargs)
        raise Interrupted

    with monkeypatch.context() as patch:
        patch.setattr(rt.registry, "dispatch", interrupt)
        with pytest.raises(Interrupted):
            rt.hypotheses.dispatch("start", body, "before-crash", "visitor")
    restarted = open_app(channel_runtime["workspace"]).state.studio
    assert len(restarted.jobs.list()) == int(queued)
    restored = restarted.hypotheses.listing("L2")["plugins"]
    assert len(restored) == int(queued)
    if queued:
        assert restored[0]["plugin"] == draft["plugin"]
        replay = restarted.hypotheses.dispatch("start", body, "before-crash", "visitor")
        finished = run_job(restarted, replay["run_id"])
        assert finished["state"] == "completed" and finished["completed"] == 2
    else:
        with pytest.raises(ValueError, match="HYPOTHESIS_UNKNOWN"):
            restarted.hypotheses.dispatch("start", body, "before-crash", "visitor")
    assert count_calls(channel_runtime) == 1


def test_failed_first_trial_does_not_repeat_or_replace_the_plugin(channel_runtime, monkeypatch):
    rt, draft, body = propose(channel_runtime)
    job = rt.hypotheses.dispatch("start", body, "start", "visitor")

    def fail(*_):
        raise ValueError("EVALUATION_FAILED")

    monkeypatch.setattr(rt.jobs, "_evaluator", fail)
    finished = run_job(rt, job["run_id"])
    assert finished["state"] == "failed" or any(x.get("error") for x in finished["trials"])
    assert rt.hypotheses.dispatch("start", body, "start", "visitor") == job
    assert len(rt.jobs.list()) == 1 and count_calls(channel_runtime) == 1
    assert rt.hypotheses.listing("L2")["plugins"][0]["plugin"] == draft["plugin"]


def test_changed_direction_cannot_use_old_approval(channel_runtime):
    rt, draft, body = propose(channel_runtime)
    body["config"]["design"] = dict(
        version=2,
        mode="explore",
        formula="",
        hypothesis="改用不同假设",
        roles=dict(lead="", researcher="", engineer="", reviewer="", analyst=""),
        max_calls=0,
        role_limits={},
    )
    with pytest.raises(ValueError, match="HYPOTHESIS_INVALID_DRAFT"):
        rt.hypotheses.dispatch("start", body, "other-goal", "visitor")
    assert not rt.jobs.list() and not rt.hypotheses.listing("L2")["plugins"]
    assert count_calls(channel_runtime) == 1


@pytest.mark.parametrize("layer", ["L2", "L3", "L4"])
def test_new_explore_mode_needs_no_previous_plugin_and_pins_actual_trials(channel_runtime, layer):
    from test_hypotheses_flow import CASES

    data = channel_runtime
    rt = data["runtime"]
    rt.options["catalog"][layer] = []
    first, _, hypothesis, _, keys, _ = CASES[layer]
    reply(data, {"spec": first})
    design = payload(rt, layer, hypothesis, data["model"])
    preview = rt.hypotheses.dispatch("generate", design, "create", "owner")["preview"]
    cfg = job_config(
        preview,
        iterations=2,
        candidates=1,
        design=dict(
            mode="explore",
            version=2,
            hypothesis=hypothesis,
            formula="",
            roles=dict(lead="", researcher="", engineer="", reviewer="", analyst=""),
            role_limits={},
            max_calls=12,
        ),
    )
    result = rt.hypotheses.dispatch("start", start_payload(rt, preview, cfg), "confirm", "owner")
    completed = run_job(rt, result["run_id"])
    assert completed["state"] == "completed"
    assert [r["iteration"] for r in completed["trials"]] == [1, 2]
    assert all(
        r["score"] is not None and r["metrics"]["plugin_version"] == preview["plugin"]["version"]
        for r in completed["trials"]
    )
    assert (
        len({tuple(t["metrics"]["params"][k] for k in sorted(keys)) for t in completed["trials"]})
        == 2
    )
    assert count_calls(data) == 1
