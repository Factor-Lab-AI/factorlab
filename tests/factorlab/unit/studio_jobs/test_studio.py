"""Unit tests for the persistent FL Studio job engine (synthetic data only)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from factorlab.jobs.studio import Jobs

SUMMARY_KEYS = {
    "run_id",
    "name",
    "layer",
    "state",
    "revision",
    "config",
    "completed",
    "best_score",
    "reason",
    "created_at",
}
TRIAL_KEYS = {
    "generation",
    "iteration",
    "candidate",
    "score",
    "label",
    "metrics",
    "artifact",
    "error",
}
SUCCESS_KEYS = {"ok", "run_id", "state", "revision"}
ERROR_KEYS = {"ok", "error"}
STATES = {"queued", "running", "waiting", "paused", "stopped", "completed", "failed"}


def make_config(**overrides):
    cfg = {
        "name": "baseline",
        "layer": "L2",
        "dataset": "demo",
        "generations": 2,
        "iterations": 2,
        "candidates": 2,
        "patience": 0,
        "min_delta": 0.0,
        "budget": 100,
        "seed": 7,
        "profile_id": "",
        "params": {"alpha": 0.5},
    }
    cfg.update(overrides)
    return cfg


class ScriptEvaluator:
    """Deterministic synthetic evaluator keyed by global candidate index."""

    def __init__(self, scores=None, fail_on=None, crash_on=None, results=None):
        self.scores = scores or {}
        self.fail_on = dict(fail_on or {})
        self.crash_on = set(crash_on or ())
        self.results = results or {}
        self.calls = []

    def __call__(self, config, context):
        self.calls.append((config, context))
        idx = context["index"]
        if idx in self.crash_on:
            raise KeyboardInterrupt("simulated crash")
        if idx in self.fail_on:
            raise ValueError(self.fail_on[idx])
        if idx in self.results:
            return self.results[idx]
        score = float(self.scores.get(idx, 0.1 * (idx + 1)))
        return {
            "score": score,
            "metrics": {"sharpe": score, "index": idx},
            "label": f"cand-{idx}",
            "artifact": f"trials/{idx}.json",
            "extra_field": ["ignored", 1],
        }


def step_until_idle(jobs, limit=200):
    actions = []
    for _ in range(limit):
        result = jobs.step()
        actions.append(result)
        if result.get("action") in ("idle", "waiting"):
            break
    return actions


def new_jobs(tmp_path, evaluator=None, name="jobs.sqlite"):
    return Jobs(tmp_path / name, evaluator or ScriptEvaluator())


# --- basic lifecycle and shapes ------------------------------------------------


def test_script_run_full_grid(tmp_path):
    ev = ScriptEvaluator()
    jobs = new_jobs(tmp_path, ev)
    started = jobs.command(
        "start", make_config(generations=2, iterations=2, candidates=2), "cmd-start"
    )
    assert set(started) == SUCCESS_KEYS
    assert started["ok"] is True
    assert started["state"] == "queued"
    assert started["revision"] == 1
    run_id = started["run_id"]
    assert isinstance(run_id, str) and run_id

    actions = step_until_idle(jobs)
    assert len(actions) == 9  # 8 candidates + one terminal idle/completed step
    assert all(a["ok"] is True for a in actions)
    assert actions[-1]["action"] == "idle"
    assert [c[1]["index"] for c in ev.calls] == list(range(8))
    expected_positions = [(g, i, c) for g in (1, 2) for i in (1, 2) for c in (1, 2)]
    assert [
        (c[1]["generation"], c[1]["iteration"], c[1]["candidate"]) for c in ev.calls
    ] == expected_positions
    assert all(c[1]["run_id"] == run_id for c in ev.calls)
    assert all(c[1]["proposal"] == {} for c in ev.calls)
    assert all(c[1]["index"] == n for n, c in enumerate(ev.calls))
    assert ev.calls[0][0] == make_config()

    listing = jobs.list()
    assert len(listing) == 1
    summary = listing[0]
    assert set(summary) == SUMMARY_KEYS
    assert summary["run_id"] == run_id
    assert summary["name"] == "baseline"
    assert summary["layer"] == "L2"
    assert summary["state"] == "completed"
    assert summary["revision"] > 1
    assert summary["config"] == make_config()
    assert summary["completed"] == 8
    assert summary["best_score"] == pytest.approx(0.8)
    assert summary["reason"] == "COMPLETED"
    assert summary["created_at"].endswith("+00:00")
    assert summary["state"] in STATES

    detail = jobs.detail(run_id)
    assert set(detail) == SUMMARY_KEYS | {"trials", "handoff"}
    assert detail["handoff"] is None
    assert len(detail["trials"]) == 8
    for n, trial in enumerate(detail["trials"]):
        assert set(trial) == TRIAL_KEYS
        g, i, c = expected_positions[n]
        assert (trial["generation"], trial["iteration"], trial["candidate"]) == (
            g,
            i,
            c,
        )
        assert trial["score"] == pytest.approx(0.1 * (n + 1))
        assert trial["label"] == f"cand-{n}"
        assert trial["metrics"] == {"sharpe": pytest.approx(0.1 * (n + 1)), "index": n}
        assert trial["artifact"] == f"trials/{n}.json"
        assert trial["error"] is None


def test_initial_summary_and_empty_step(tmp_path):
    jobs = new_jobs(tmp_path)
    idle = jobs.step()
    assert idle["ok"] is True
    assert idle["action"] == "idle"
    assert idle["run_id"] is None
    assert jobs.list() == []
    with pytest.raises(KeyError):
        jobs.detail("missing-run")


def test_negative_seed_and_zero_min_delta_and_empty_optional_defaults(tmp_path):
    ev = ScriptEvaluator()
    jobs = new_jobs(tmp_path, ev)
    cfg = make_config(generations=1, iterations=1, candidates=1, seed=-3, min_delta=0)
    del cfg["profile_id"]
    del cfg["params"]
    started = jobs.command("start", cfg, "c1")
    assert started["ok"] is True
    step_until_idle(jobs)
    saved = jobs.list()[0]["config"]
    assert saved["seed"] == -3
    assert saved["profile_id"] == ""
    assert saved["params"] == {}
    assert isinstance(saved["min_delta"], float)
    assert saved["min_delta"] == 0.0


# --- command validation and idempotency ---------------------------------------


def test_start_rejects_invalid_config_without_creating_run(tmp_path):
    jobs = new_jobs(tmp_path)
    bad_configs = [
        make_config(layer="L5"),
        make_config(dataset="nasdaq"),
        make_config(generations=0),
        make_config(iterations=0),
        make_config(candidates=0),
        make_config(patience=-1),
        make_config(budget=0),
        make_config(generations=True),
        make_config(min_delta=-0.1),
        make_config(name=""),
        make_config(profile_id=" padded "),
        make_config(params={"bad": float("nan")}),
        {k: v for k, v in make_config().items() if k != "seed"},
        {**make_config(), "unknown": 1},
        "not-a-dict",
    ]
    for n, cfg in enumerate(bad_configs):
        resp = jobs.command("start", cfg, f"bad-{n}")
        assert set(resp) == ERROR_KEYS
        assert resp["ok"] is False
        assert resp["error"]
    assert jobs.list() == []
    resp = jobs.command("start", make_config(), "")
    assert set(resp) == ERROR_KEYS and resp["ok"] is False
    resp = jobs.command("explode", {}, "unknown-action")
    assert set(resp) == ERROR_KEYS and resp["ok"] is False
    resp = jobs.command(
        "start",
        make_config(),
        "bad-json",
    )
    assert resp["ok"] is True  # control: a valid command with fresh id succeeds
    assert len(jobs.list()) == 1


def test_start_idempotency_and_conflict(tmp_path):
    jobs = new_jobs(tmp_path)
    cfg = make_config(generations=1, iterations=1, candidates=1, budget=10)
    first = jobs.command("start", cfg, "same-id")
    second = jobs.command("start", cfg, "same-id")
    assert first == second
    assert len(jobs.list()) == 1
    conflict = jobs.command("start", {**cfg, "name": "other"}, "same-id")
    assert set(conflict) == ERROR_KEYS
    assert conflict["ok"] is False
    other_action = jobs.command(
        "pause", {"run_id": first["run_id"], "expected_revision": 1}, "same-id"
    )
    assert set(other_action) == ERROR_KEYS and other_action["ok"] is False
    assert len(jobs.list()) == 1
    assert jobs.list()[0]["state"] == "queued"


def test_pause_resume_stop_lifecycle_and_stale_revision(tmp_path):
    ev = ScriptEvaluator()
    jobs = new_jobs(tmp_path, ev)
    run_id = jobs.command(
        "start", make_config(generations=1, iterations=1, candidates=3, budget=9), "s"
    )["run_id"]

    stale = jobs.command(
        "pause", {"run_id": run_id, "expected_revision": 99}, "p-stale"
    )
    assert stale == {"ok": False, "error": "STALE_REVISION"}
    missing = jobs.command(
        "pause", {"run_id": "nope", "expected_revision": 1}, "p-missing"
    )
    assert missing["ok"] is False
    extra = jobs.command(
        "pause", {"run_id": run_id, "expected_revision": 1, "x": 1}, "p-extra"
    )
    assert extra["ok"] is False
    bool_rev = jobs.command(
        "pause", {"run_id": run_id, "expected_revision": True}, "p-bool"
    )
    assert bool_rev["ok"] is False

    paused = jobs.command("pause", {"run_id": run_id, "expected_revision": 1}, "p1")
    assert set(paused) == SUCCESS_KEYS
    assert paused == {"ok": True, "run_id": run_id, "state": "paused", "revision": 2}
    # replaying the same command id returns the receipt without re-applying
    assert (
        jobs.command("pause", {"run_id": run_id, "expected_revision": 1}, "p1")
        == paused
    )
    again = jobs.command("pause", {"run_id": run_id, "expected_revision": 2}, "p2")
    assert again["ok"] is False
    # paused runs do no work
    assert jobs.step()["action"] == "idle"
    assert ev.calls == []
    # resume requires the current revision
    assert (
        jobs.command("resume", {"run_id": run_id, "expected_revision": 1}, "r-stale")[
            "error"
        ]
        == "STALE_REVISION"
    )
    resumed = jobs.command("resume", {"run_id": run_id, "expected_revision": 2}, "r1")
    assert (
        resumed["ok"] is True
        and resumed["state"] == "queued"
        and resumed["revision"] == 3
    )
    assert (
        jobs.command("resume", {"run_id": run_id, "expected_revision": 3}, "r2")["ok"]
        is False
    )

    first = jobs.step()
    assert first["action"] == "candidate"
    assert first["state"] == "running"
    assert len(ev.calls) == 1
    rev = first["revision"]
    stopped = jobs.command(
        "stop", {"run_id": run_id, "expected_revision": rev}, "stop1"
    )
    assert stopped == {
        "ok": True,
        "run_id": run_id,
        "state": "stopped",
        "revision": rev + 1,
    }
    assert jobs.step()["action"] == "idle"
    assert len(ev.calls) == 1
    summary = jobs.list()[0]
    assert summary["state"] == "stopped"
    assert summary["reason"] == "STOPPED"
    assert summary["completed"] == 1
    assert (
        jobs.command(
            "resume",
            {"run_id": run_id, "expected_revision": summary["revision"]},
            "r-after",
        )["ok"]
        is False
    )
    assert (
        jobs.command(
            "stop",
            {"run_id": run_id, "expected_revision": summary["revision"]},
            "stop2",
        )["ok"]
        is False
    )
    assert (
        jobs.command(
            "pause",
            {"run_id": run_id, "expected_revision": summary["revision"]},
            "p-after",
        )["ok"]
        is False
    )


# --- evaluator failures and result validation ---------------------------------


def test_value_error_recorded_and_run_continues(tmp_path):
    ev = ScriptEvaluator(fail_on={1: "BAD_CANDIDATE"}, scores={0: 0.4, 2: 0.9})
    jobs = new_jobs(tmp_path, ev)
    run_id = jobs.command(
        "start", make_config(generations=1, iterations=2, candidates=2, budget=10), "s"
    )["run_id"]
    step_until_idle(jobs)
    detail = jobs.detail(run_id)
    assert detail["state"] == "completed"
    assert detail["completed"] == 4
    assert detail["best_score"] == pytest.approx(0.9)
    trials = detail["trials"]
    assert trials[1]["score"] is None
    assert trials[1]["error"] == "BAD_CANDIDATE"
    assert trials[1]["metrics"] == {}
    assert trials[1]["label"] == ""
    assert trials[1]["artifact"] == ""
    assert trials[0]["error"] is None
    assert detail["reason"] == "COMPLETED"


def test_non_value_error_marks_run_failed(tmp_path):
    ev = ScriptEvaluator(crash_on={1})
    jobs = new_jobs(tmp_path, ev)
    run_id = jobs.command(
        "start", make_config(generations=1, iterations=1, candidates=3, budget=10), "s"
    )["run_id"]
    # Evaluator raising KeyboardInterrupt is a BaseException crash: step must propagate
    # and release its in-flight marker; the same candidate is retried after recovery.
    first = jobs.step()
    assert first["action"] == "candidate"
    with pytest.raises(KeyboardInterrupt):
        jobs.step()
    assert jobs.list()[0]["completed"] == 1
    assert jobs.list()[0]["state"] == "running"
    # recovery: clear the crash condition and continue from the same index
    ev.crash_on.clear()
    step_until_idle(jobs)
    detail = jobs.detail(run_id)
    assert detail["state"] == "completed"
    assert detail["completed"] == 3
    assert [c[1]["index"] for c in ev.calls] == [0, 1, 1, 2]

    # A non-ValueError exception (RuntimeError) fails the run with a stable reason.
    def boom(config, context):
        raise RuntimeError("secret internal detail")

    jobs2 = new_jobs(tmp_path / "sub", boom)
    started = jobs2.command(
        "start", make_config(generations=1, iterations=1, candidates=2), "s2"
    )
    result = jobs2.step()
    assert result["action"] == "candidate"
    failed = jobs2.detail(started["run_id"])
    assert failed["state"] == "failed"
    assert failed["reason"] == "EVALUATOR_ERROR"
    assert failed["trials"][0]["error"] == "EVALUATOR_ERROR"
    assert "secret internal detail" not in str(failed)
    assert jobs2.step()["action"] == "idle"


def test_invalid_evaluator_results_mark_run_failed(tmp_path):
    base = {"score": 1.0, "metrics": {}, "label": "ok", "artifact": ""}
    bad_results = [
        "not-a-dict",
        {k: v for k, v in base.items() if k != "score"},
        {**base, "score": True},
        {**base, "score": float("nan")},
        {**base, "score": float("inf")},
        {**base, "score": "1.0"},
        {**base, "score": 10**400},
        {**base, "metrics": []},
        {**base, "metrics": {"x": float("nan")}},
        {**base, "label": 3},
        {**base, "artifact": 3},
        {**base, "artifact": "/abs/path.json"},
        {**base, "artifact": "../escape.json"},
        {**base, "artifact": "a/../../escape.json"},
        {**base, "artifact": "C:\\tmp\\x.json"},
        {**base, "artifact": "C:relative.json"},
    ]
    for n, bad in enumerate(bad_results):
        jobs = new_jobs(tmp_path / f"bad{n}", ScriptEvaluator(results={0: bad}))
        started = jobs.command(
            "start", make_config(generations=1, iterations=1, candidates=2), "s"
        )
        jobs.step()
        detail = jobs.detail(started["run_id"])
        assert detail["state"] == "failed", n
        assert detail["reason"] == "INVALID_RESULT", n
        assert detail["trials"][0]["error"] == "INVALID_RESULT", n
        assert jobs.step()["action"] == "idle"

    ok_empty = {**base, "score": 2, "artifact": ""}
    jobs = new_jobs(tmp_path / "ok", ScriptEvaluator(results={0: ok_empty}))
    started = jobs.command(
        "start", make_config(generations=1, iterations=1, candidates=1), "s"
    )
    step_until_idle(jobs)
    detail = jobs.detail(started["run_id"])
    assert detail["state"] == "completed"
    assert detail["best_score"] == pytest.approx(2.0)
    assert detail["trials"][0]["artifact"] == ""


# --- budget and early stopping ------------------------------------------------


def test_budget_caps_total_attempts(tmp_path):
    ev = ScriptEvaluator()
    jobs = new_jobs(tmp_path, ev)
    run_id = jobs.command(
        "start",
        make_config(generations=5, iterations=1, candidates=2, budget=3, patience=0),
        "s",
    )["run_id"]
    step_until_idle(jobs)
    detail = jobs.detail(run_id)
    assert detail["state"] == "completed"
    assert detail["reason"] == "BUDGET_EXHAUSTED"
    assert detail["completed"] == 3
    assert len(detail["trials"]) == 3
    assert [c[1]["index"] for c in ev.calls] == [0, 1, 2]


def test_per_generation_early_stop_patience_one_and_disabled(tmp_path):
    # Every candidate in one iteration has the same score; no iteration improves on gen best.
    constant = {n: 1.0 for n in range(64)}
    ev = ScriptEvaluator(scores=constant)
    jobs = new_jobs(tmp_path / "p1", ev)
    run_id = jobs.command(
        "start",
        make_config(
            generations=2,
            iterations=4,
            candidates=2,
            patience=1,
            min_delta=0.5,
            budget=100,
        ),
        "s",
    )["run_id"]
    step_until_idle(jobs)
    detail = jobs.detail(run_id)
    assert detail["state"] == "completed"
    assert detail["reason"] == "EARLY_STOP"
    # Generation 1: iteration 1 improves; iteration 2 stalls -> stop (4 attempts).
    # Generation 2 repeats (4 attempts). Total 8 instead of 16.
    assert detail["completed"] == 8
    positions = [
        (t["generation"], t["iteration"], t["candidate"]) for t in detail["trials"]
    ]
    assert positions == [
        (1, 1, 1),
        (1, 1, 2),
        (1, 2, 1),
        (1, 2, 2),
        (2, 1, 1),
        (2, 1, 2),
        (2, 2, 1),
        (2, 2, 2),
    ]
    assert detail["best_score"] == pytest.approx(1.0)

    ev_disabled = ScriptEvaluator(scores=constant)
    jobs_disabled = new_jobs(tmp_path / "p0", ev_disabled)
    run_disabled = jobs_disabled.command(
        "start",
        make_config(
            generations=2,
            iterations=4,
            candidates=2,
            patience=0,
            min_delta=0.5,
            budget=100,
        ),
        "s",
    )["run_id"]
    step_until_idle(jobs_disabled)
    detail_disabled = jobs_disabled.detail(run_disabled)
    assert detail_disabled["completed"] == 16
    assert detail_disabled["reason"] == "COMPLETED"


def test_early_stop_min_delta_and_patience(tmp_path) -> None:
    # Scores per iteration: iter1 best 1.0; iter2 best 1.5 (improvement 0.5, not > 0.5);
    # iter3 best 2.0 (improvement 1.0 > 0.5 -> reset); iter4 best 2.0 (stall 1); ...
    per_index = {}
    iter_scores = [1.0, 1.5, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0]
    for it, score in enumerate(iter_scores):
        per_index[it * 2] = score
        per_index[it * 2 + 1] = score - 0.1
    ev = ScriptEvaluator(scores=per_index)
    jobs = new_jobs(tmp_path, ev)
    run_id = jobs.command(
        "start",
        make_config(
            generations=1,
            iterations=8,
            candidates=2,
            patience=1,
            min_delta=0.5,
            budget=100,
        ),
        "s",
    )["run_id"]
    step_until_idle(jobs)
    detail = jobs.detail(run_id)
    # iter1 improves (stall 0); iter2 difference 0.5 not > 0.5 (stall 1 -> stop)
    assert detail["completed"] == 4
    assert detail["reason"] == "EARLY_STOP"
    assert detail["best_score"] == pytest.approx(1.5)

    # patience=2 allows one stalled iteration, stops after the second consecutive stall.
    ev2 = ScriptEvaluator(scores=per_index)
    jobs2 = new_jobs(tmp_path / "p2", ev2)
    run2 = jobs2.command(
        "start",
        make_config(
            generations=1,
            iterations=8,
            candidates=2,
            patience=2,
            min_delta=0.5,
            budget=100,
        ),
        "s",
    )["run_id"]
    step_until_idle(jobs2)
    detail2 = jobs2.detail(run2)
    # iter1 improve; iter2 stall 1; iter3 improve 0.5? iter_best 2.0 - gen_best 1.0? No:
    # gen_best stays 1.0 after iter2; iter3 best 2.0 improves by 1.0 > 0.5 -> stall reset.
    # iter4 stalls (1), iter5 stalls (2) -> stop after 5 iterations = 10 attempts.
    assert detail2["completed"] == 10
    assert detail2["reason"] == "EARLY_STOP"
    assert detail2["best_score"] == pytest.approx(2.0)


# --- handoff (external model profile) flow -----------------------------------


def test_handoff_wait_reply_and_evaluator_context(tmp_path):
    ev = ScriptEvaluator()
    jobs = new_jobs(tmp_path, ev)
    cfg = make_config(
        profile_id="model-a", generations=1, iterations=1, candidates=2, budget=10
    )
    run_id = jobs.command("start", cfg, "s")["run_id"]

    first = jobs.step()
    assert first["action"] == "handoff"
    assert first["state"] == "waiting"
    detail = jobs.detail(run_id)
    pending = detail["handoff"]
    assert pending is not None
    assert set(pending) == {"handoff_id", "context"}
    handoff_id = pending["handoff_id"]
    assert pending["context"] == {
        "run_id": run_id,
        "generation": 1,
        "iteration": 1,
        "candidate": 1,
        "index": 0,
        "proposal": {},
    }
    # calling step again while pending does not create another handoff or trial
    again = jobs.step()
    assert again["action"] == "waiting"
    assert again["state"] == "waiting"
    assert len(jobs.detail(run_id)["trials"]) == 0
    rev = detail["revision"]

    bad_reply = jobs.command(
        "reply",
        {"run_id": run_id, "handoff_id": "wrong", "proposal": {"w": 1}},
        "rep-bad",
    )
    assert bad_reply == {"ok": False, "error": "HANDOFF_NOT_FOUND"}
    for bad_payload in [
        {"run_id": run_id, "handoff_id": handoff_id},
        {"run_id": run_id, "handoff_id": handoff_id, "proposal": []},
        {"run_id": run_id, "handoff_id": handoff_id, "proposal": {"x": float("nan")}},
        {"run_id": run_id, "handoff_id": handoff_id, "proposal": {}, "extra": 1},
    ]:
        assert (
            jobs.command("reply", bad_payload, f"bad-{len(bad_payload)}")["ok"] is False
        )

    replied = jobs.command(
        "reply",
        {
            "run_id": run_id,
            "handoff_id": handoff_id,
            "proposal": {"weights": {"a": 0.2}},
        },
        "rep-1",
    )
    assert set(replied) == SUCCESS_KEYS
    assert replied["ok"] is True
    assert replied["state"] == "queued"
    assert replied["revision"] == rev + 1
    assert jobs.detail(run_id)["handoff"] is None
    # same command id replays the receipt; a new command id cannot reply twice
    assert (
        jobs.command(
            "reply",
            {
                "run_id": run_id,
                "handoff_id": handoff_id,
                "proposal": {"weights": {"a": 0.2}},
            },
            "rep-1",
        )
        == replied
    )
    dup = jobs.command(
        "reply",
        {
            "run_id": run_id,
            "handoff_id": handoff_id,
            "proposal": {"weights": {"a": 0.3}},
        },
        "rep-2",
    )
    assert dup["ok"] is False

    executed = jobs.step()
    assert executed["action"] == "candidate"
    assert executed["state"] == "running"
    assert len(ev.calls) == 1
    ctx = ev.calls[0][1]
    assert ctx == {
        "run_id": run_id,
        "generation": 1,
        "iteration": 1,
        "candidate": 1,
        "index": 0,
        "proposal": {"weights": {"a": 0.2}},
    }
    # next candidate needs a fresh handoff for index 1
    second = jobs.step()
    assert second["action"] == "handoff" and second["state"] == "waiting"
    pending2 = jobs.detail(run_id)["handoff"]
    assert pending2["handoff_id"] != handoff_id
    assert pending2["context"]["index"] == 1
    assert pending2["context"]["candidate"] == 2
    assert pending2["context"]["proposal"] == {}
    jobs.command(
        "reply",
        {"run_id": run_id, "handoff_id": pending2["handoff_id"], "proposal": {}},
        "rep-3",
    )
    step_until_idle(jobs)
    detail2 = jobs.detail(run_id)
    assert detail2["state"] == "completed"
    assert detail2["completed"] == 2
    assert detail2["handoff"] is None
    assert [c[1]["proposal"] for c in ev.calls] == [{"weights": {"a": 0.2}}, {}]


def test_handoff_pause_reply_while_paused_and_stop_cancels(tmp_path):
    ev = ScriptEvaluator()
    jobs = new_jobs(tmp_path, ev)
    run_id = jobs.command(
        "start",
        make_config(profile_id="model-a", generations=1, iterations=1, candidates=2),
        "s",
    )["run_id"]
    jobs.step()
    pending = jobs.detail(run_id)["handoff"]
    rev = jobs.detail(run_id)["revision"]
    paused = jobs.command("pause", {"run_id": run_id, "expected_revision": rev}, "p")
    assert paused["state"] == "paused"
    # pending handoff remains visible while paused
    assert jobs.detail(run_id)["handoff"]["handoff_id"] == pending["handoff_id"]
    replied = jobs.command(
        "reply",
        {"run_id": run_id, "handoff_id": pending["handoff_id"], "proposal": {"k": 1}},
        "r",
    )
    assert replied["ok"] is True
    assert replied["state"] == "paused"
    assert (
        jobs.command(
            "resume",
            {"run_id": run_id, "expected_revision": replied["revision"]},
            "res",
        )["state"]
        == "queued"
    )
    executed = jobs.step()
    assert executed["action"] == "candidate"
    assert ev.calls[0][1]["proposal"] == {"k": 1}

    # stop while a handoff is pending cancels it and rejects later replies
    jobs2 = new_jobs(tmp_path / "stop", ScriptEvaluator())
    run2 = jobs2.command(
        "start",
        make_config(profile_id="model-a", generations=1, iterations=1, candidates=1),
        "s",
    )["run_id"]
    jobs2.step()
    pending2 = jobs2.detail(run2)["handoff"]
    rev2 = jobs2.detail(run2)["revision"]
    stopped = jobs2.command("stop", {"run_id": run2, "expected_revision": rev2}, "stop")
    assert stopped["state"] == "stopped"
    assert jobs2.detail(run2)["handoff"] is None
    late = jobs2.command(
        "reply",
        {"run_id": run2, "handoff_id": pending2["handoff_id"], "proposal": {}},
        "late",
    )
    assert late["ok"] is False


def test_recovery_across_jobs_instances(tmp_path):
    path = tmp_path / "shared.sqlite"
    jobs1 = Jobs(path, ScriptEvaluator())
    run_id = jobs1.command(
        "start",
        make_config(profile_id="model-a", generations=1, iterations=1, candidates=2),
        "s",
    )["run_id"]
    jobs1.step()
    pending = jobs1.detail(run_id)["handoff"]
    jobs1.command(
        "reply",
        {"run_id": run_id, "handoff_id": pending["handoff_id"], "proposal": {"p": 2}},
        "r1",
    )

    # A fresh instance on the same state file sees the persisted progress and continues.
    seen = []

    def evaluator(config, context):
        seen.append(context)
        return {"score": 0.5, "metrics": {}, "label": "", "artifact": "a/b.json"}

    jobs2 = Jobs(path, evaluator)
    detail = jobs2.detail(run_id)
    assert detail["state"] == "queued"
    assert detail["handoff"] is None
    actions = []
    for _ in range(20):
        res = jobs2.step()
        actions.append(res)
        if res["action"] == "handoff":
            break
    assert actions[0]["action"] == "candidate"
    assert seen[0]["index"] == 0 and seen[0]["proposal"] == {"p": 2}
    assert jobs2.list()[0]["completed"] == 1
    assert jobs2.detail(run_id)["state"] == "waiting"
    pending2 = jobs2.detail(run_id)["handoff"]
    assert pending2["context"]["index"] == 1
    # the original instance can also observe state written by the second
    assert jobs1.detail(run_id)["completed"] == 1


# --- concurrency: no long DB lock during evaluation --------------------------


def test_command_works_while_evaluator_runs(tmp_path):
    started = threading.Event()
    release = threading.Event()

    def slow_evaluator(config, context):
        if context["index"] == 0:
            started.set()
            assert release.wait(timeout=5)
        return {
            "score": float(context["index"] + 1),
            "metrics": {},
            "label": "",
            "artifact": "",
        }

    jobs = Jobs(tmp_path / "conc.sqlite", slow_evaluator)
    run_id = jobs.command(
        "start", make_config(generations=1, iterations=1, candidates=3), "s"
    )["run_id"]
    result = {}

    def worker():
        result["step"] = jobs.step()

    thread = threading.Thread(target=worker)
    thread.start()
    assert started.wait(timeout=5)
    # While the evaluator is blocked, the command path must remain responsive.
    rev = jobs.list()[0]["revision"]
    paused = jobs.command("pause", {"run_id": run_id, "expected_revision": rev}, "p")
    assert paused["ok"] is True and paused["state"] == "paused"
    assert thread.is_alive()
    release.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    finished = result["step"]
    assert finished["ok"] is True
    assert finished["action"] == "candidate"
    detail = jobs.detail(run_id)
    assert detail["state"] == "paused"
    assert detail["completed"] == 1
    assert len(detail["trials"]) == 1
    assert detail["revision"] > paused["revision"]
    # paused after the in-flight candidate: next step does nothing until resume
    assert jobs.step()["action"] == "idle"
    resume = jobs.command(
        "resume", {"run_id": run_id, "expected_revision": detail["revision"]}, "r"
    )
    assert resume["ok"] is True
    step_until_idle(jobs)
    final = jobs.detail(run_id)
    assert final["state"] == "completed"
    assert final["completed"] == 3


def test_step_busy_when_another_step_is_running(tmp_path):
    started = threading.Event()
    release = threading.Event()

    def slow_evaluator(config, context):
        started.set()
        assert release.wait(timeout=5)
        return {"score": 1.0, "metrics": {}, "label": "", "artifact": ""}

    path = tmp_path / "busy.sqlite"
    jobs = Jobs(path, slow_evaluator)
    jobs.command("start", make_config(generations=1, iterations=1, candidates=1), "s")
    holder = {}
    thread = threading.Thread(target=lambda: holder.setdefault("first", jobs.step()))
    thread.start()
    assert started.wait(timeout=5)
    # A second Jobs instance on the same state file also sees the in-flight claim.
    other = Jobs(path, ScriptEvaluator())
    second = other.step()
    assert second["ok"] is True
    assert second["action"] == "busy"
    release.set()
    thread.join(timeout=5)
    assert holder["first"]["action"] == "candidate"
    assert other.list()[0]["completed"] == 1


def test_subprocess_crash_mid_evaluation_replays_candidate(tmp_path):
    db = tmp_path / "crash.sqlite"
    marker = tmp_path / "started.txt"
    root = Path(__file__).resolve().parents[4]
    script = f"""
import os
from pathlib import Path
from factorlab.jobs.studio import Jobs

def evaluator(config, context):
    Path({str(marker)!r}).write_text(str(context["index"]), encoding="utf-8")
    os._exit(9)

config = {{
    "name": "crash", "layer": "L2", "dataset": "demo",
    "generations": 1, "iterations": 1, "candidates": 2,
    "patience": 0, "min_delta": 0.0, "budget": 10, "seed": 1,
}}
jobs = Jobs(Path({str(db)!r}), evaluator)
started = jobs.command("start", config, "sub-start")
Path({str(marker)!r}).with_suffix(".run").write_text(started["run_id"], encoding="utf-8")
jobs.step()
"""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 9, proc.stderr
    assert marker.read_text(encoding="utf-8") == "0"
    run_id = marker.with_suffix(".run").read_text(encoding="utf-8")

    seen = []

    def evaluator(config, context):
        seen.append(context["index"])
        return {"score": 0.5, "metrics": {}, "label": "", "artifact": ""}

    jobs = Jobs(db, evaluator)
    before = jobs.detail(run_id)
    assert before["state"] == "running"
    assert before["completed"] == 0
    assert before["trials"] == []
    actions = step_until_idle(jobs)
    assert [a["action"] for a in actions[:2]] == ["candidate", "candidate"]
    assert seen == [0, 1]
    after = jobs.detail(run_id)
    assert after["state"] == "completed"
    assert after["completed"] == 2
    assert [t["score"] for t in after["trials"]] == [
        pytest.approx(0.5),
        pytest.approx(0.5),
    ]


def test_failed_candidates_count_against_budget(tmp_path):
    ev = ScriptEvaluator(fail_on={0: "E0", 1: "E1", 2: "E2"})
    jobs = new_jobs(tmp_path, ev)
    run_id = jobs.command(
        "start",
        make_config(generations=1, iterations=1, candidates=3, budget=2),
        "s",
    )["run_id"]
    step_until_idle(jobs)
    detail = jobs.detail(run_id)
    assert detail["state"] == "completed"
    assert detail["reason"] == "BUDGET_EXHAUSTED"
    assert detail["completed"] == 2
    assert detail["best_score"] is None
    assert [t["error"] for t in detail["trials"]] == ["E0", "E1"]
    assert all(t["score"] is None for t in detail["trials"])


def test_reply_stale_and_run_mismatch_and_multi_run_progress(tmp_path):
    jobs = new_jobs(tmp_path)
    run1 = jobs.command(
        "start",
        make_config(
            name="model-run",
            profile_id="model-a",
            generations=1,
            iterations=1,
            candidates=1,
        ),
        "s1",
    )["run_id"]
    assert jobs.step()["action"] == "handoff"
    pending = jobs.detail(run1)["handoff"]
    # wrong run_id with a real handoff id is rejected
    wrong_run = jobs.command(
        "reply",
        {"run_id": "other", "handoff_id": pending["handoff_id"], "proposal": {}},
        "wrong-run",
    )
    assert wrong_run["error"] == "NOT_FOUND"
    # reply with another real run id but mismatched handoff id
    run2 = jobs.command(
        "start",
        make_config(name="script-run", generations=1, iterations=1, candidates=1),
        "s2",
    )["run_id"]
    mismatch = jobs.command(
        "reply",
        {"run_id": run2, "handoff_id": pending["handoff_id"], "proposal": {}},
        "mismatch",
    )
    assert mismatch["error"] == "HANDOFF_NOT_FOUND"
    # The script run still makes progress while the model run waits for its handoff.
    progressed = jobs.step()
    assert progressed["action"] == "candidate"
    assert progressed["run_id"] == run2
    assert jobs.detail(run2)["state"] == "completed"
    waiting = jobs.step()
    assert waiting["action"] == "waiting"
    assert waiting["run_id"] == run1
    assert waiting["handoff"]["handoff_id"] == pending["handoff_id"]

    replied = jobs.command(
        "reply",
        {"run_id": run1, "handoff_id": pending["handoff_id"], "proposal": {"n": 1}},
        "good-reply",
    )
    assert replied["ok"] is True
    stale = jobs.command(
        "reply",
        {"run_id": run1, "handoff_id": pending["handoff_id"], "proposal": {"n": 2}},
        "late-reply",
    )
    assert stale["error"] == "HANDOFF_ALREADY_REPLIED"
    assert jobs.step()["action"] == "candidate"
    assert jobs.detail(run1)["state"] == "completed"
    # Both runs are visible newest first.
    names = [item["name"] for item in jobs.list()]
    assert names == ["script-run", "model-run"]


def test_finalize_after_resume_at_boundary(tmp_path):
    started = threading.Event()
    release = threading.Event()

    def evaluator(config, context):
        started.set()
        assert release.wait(timeout=5)
        return {"score": 1.0, "metrics": {}, "label": "", "artifact": ""}

    jobs = Jobs(tmp_path / "boundary.sqlite", evaluator)
    run_id = jobs.command(
        "start", make_config(generations=1, iterations=1, candidates=1), "s"
    )["run_id"]
    holder = {}
    thread = threading.Thread(target=lambda: holder.setdefault("step", jobs.step()))
    thread.start()
    assert started.wait(timeout=5)
    rev = jobs.list()[0]["revision"]
    paused = jobs.command("pause", {"run_id": run_id, "expected_revision": rev}, "p")
    assert paused["ok"] is True
    release.set()
    thread.join(timeout=5)
    assert holder["step"]["action"] == "candidate"
    mid = jobs.detail(run_id)
    assert mid["state"] == "paused"
    assert mid["completed"] == 1
    resumed = jobs.command(
        "resume", {"run_id": run_id, "expected_revision": mid["revision"]}, "r"
    )
    assert resumed["state"] == "queued"
    finalized = jobs.step()
    assert finalized["action"] == "completed"
    assert finalized["state"] == "completed"
    final = jobs.detail(run_id)
    assert final["state"] == "completed"
    assert final["reason"] == "COMPLETED"
    assert final["completed"] == 1
    assert jobs.step()["action"] == "idle"


def test_failed_iterations_trigger_early_stop(tmp_path):
    ev = ScriptEvaluator(fail_on={n: f"FAIL_{n}" for n in range(10)})
    jobs = new_jobs(tmp_path, ev)
    run_id = jobs.command(
        "start",
        make_config(
            generations=2,
            iterations=3,
            candidates=1,
            patience=1,
            min_delta=0.0,
            budget=10,
        ),
        "s",
    )["run_id"]
    step_until_idle(jobs)
    detail = jobs.detail(run_id)
    # Each generation stops after its first all-failed iteration (1 attempt per generation).
    assert detail["state"] == "completed"
    assert detail["reason"] == "EARLY_STOP"
    assert detail["completed"] == 2
    assert detail["best_score"] is None
    assert [t["error"] for t in detail["trials"]] == ["FAIL_0", "FAIL_1"]


def test_stop_during_evaluation_keeps_late_trial(tmp_path):
    started = threading.Event()
    release = threading.Event()

    def evaluator(config, context):
        started.set()
        assert release.wait(timeout=5)
        return {"score": 2.0, "metrics": {}, "label": "late", "artifact": ""}

    jobs = Jobs(tmp_path / "stoplate.sqlite", evaluator)
    run_id = jobs.command(
        "start", make_config(generations=1, iterations=1, candidates=2), "s"
    )["run_id"]
    holder = {}
    thread = threading.Thread(target=lambda: holder.setdefault("step", jobs.step()))
    thread.start()
    assert started.wait(timeout=5)
    rev = jobs.list()[0]["revision"]
    stopped = jobs.command("stop", {"run_id": run_id, "expected_revision": rev}, "stop")
    assert stopped["ok"] is True and stopped["state"] == "stopped"
    release.set()
    thread.join(timeout=5)
    assert holder["step"]["action"] == "candidate"
    detail = jobs.detail(run_id)
    assert detail["state"] == "stopped"
    assert detail["completed"] == 1
    assert detail["best_score"] == pytest.approx(2.0)
    assert detail["reason"] == "STOPPED"
    assert jobs.step()["action"] == "idle"


def test_state_dir_path_supported(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    jobs = Jobs(state_dir, ScriptEvaluator())
    run_id = jobs.command(
        "start", make_config(generations=1, iterations=1, candidates=1), "s"
    )["run_id"]
    step_until_idle(jobs)
    assert jobs.detail(run_id)["state"] == "completed"
    assert state_dir.is_dir()
