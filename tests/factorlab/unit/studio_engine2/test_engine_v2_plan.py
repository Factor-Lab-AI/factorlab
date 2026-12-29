"""Engine tests for v2 candidate planning, metrics and failure accounting."""

from __future__ import annotations

import copy
import hashlib
import json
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


def roles(**overrides: str) -> dict[str, str]:
    value = {"lead": "", "researcher": "", "engineer": "", "reviewer": "", "analyst": ""}
    value.update(overrides)
    return value


def v2_config(**overrides):
    design = {
        "version": 2,
        "mode": "explore",
        "hypothesis": "动量延续",
        "formula": "",
        "roles": roles(),
        "max_calls": 5,
    }
    top_keys = {
        "name",
        "layer",
        "dataset",
        "generations",
        "iterations",
        "candidates",
        "patience",
        "min_delta",
        "budget",
        "seed",
        "profile_id",
        "params",
    }
    top = {key: overrides.pop(key) for key in list(overrides) if key in top_keys}
    design.update(overrides)
    config = {
        "name": "v2-plan",
        "layer": "L2",
        "dataset": "demo",
        "generations": 1,
        "iterations": 2,
        "candidates": 1,
        "patience": 0,
        "min_delta": 0.0,
        "budget": 10,
        "seed": 7,
        "profile_id": "",
        "params": {},
        "design": design,
    }
    config.update(top)
    return config


def v1_config():
    return {
        "name": "v1",
        "layer": "L2",
        "dataset": "demo",
        "generations": 1,
        "iterations": 2,
        "candidates": 1,
        "patience": 0,
        "min_delta": 0.0,
        "budget": 10,
        "seed": 7,
        "profile_id": "",
        "params": {},
    }


def digest_of(params: dict) -> str:
    raw = json.dumps(
        params, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class Evaluator:
    def __init__(self, fail_on=None, crash_on=None, results=None):
        self.calls: list[tuple[dict, dict]] = []
        self.fail_on = dict(fail_on or {})
        self.crash_on = set(crash_on or ())
        self.results = dict(results or {})

    def __call__(self, config, context):
        self.calls.append((copy.deepcopy(config), copy.deepcopy(context)))
        idx = context["index"]
        if idx in self.crash_on:
            raise KeyboardInterrupt("synthetic crash")
        if idx in self.fail_on:
            raise ValueError(self.fail_on[idx])
        if idx in self.results:
            return copy.deepcopy(self.results[idx])
        score = float(idx + 1)
        return {
            "score": score,
            "metrics": {
                "sharpe": score,
                "params": {"stale": True},
                "hypothesis": "wrong",
                "parent": "wrong",
                "digest": "wrong",
                "extra": "kept",
            },
            "label": f"cand-{idx}",
            "artifact": f"trials/{idx}.json",
        }


def new_jobs(tmp_path: Path, evaluator=None, name="jobs.sqlite") -> Jobs:
    return Jobs(tmp_path / name, evaluator or Evaluator())


def reply(jobs: Jobs, run_id: str, handoff_id: str, proposal: dict, command_id: str):
    return jobs.command(
        "reply",
        {"run_id": run_id, "handoff_id": handoff_id, "proposal": proposal},
        command_id,
    )


def test_plan_candidate_context_prior_trials_and_v2_metrics(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    plans = []

    def planner(config, context, prior_trials):
        plans.append(
            (copy.deepcopy(config), copy.deepcopy(context), copy.deepcopy(prior_trials))
        )
        return {"factor": "MOM_20", "horizon": len(prior_trials) + 1}

    jobs.plan_candidate = planner
    config = v2_config(
        hypothesis="动量延续",
        parent={"run_id": "parent-run", "index": 0},
        generations=1,
        iterations=2,
        candidates=1,
        budget=10,
    )
    started = jobs.command("start", config, "s")
    assert started["ok"] is True
    run_id = started["run_id"]

    first = jobs.step()
    assert first["action"] == "candidate"
    assert len(plans) == 1
    plan_config, plan_context, plan_prior = plans[0]
    assert plan_config["design"] == config["design"]
    assert plan_context["proposal"] == {}
    assert plan_context["index"] == 0
    assert plan_context["stages"] == []
    assert plan_prior == []
    assert len(ev.calls) == 1
    assert ev.calls[0][1]["proposal"] == {"factor": "MOM_20", "horizon": 1}
    assert ev.calls[0][1]["stages"] == []
    detail = jobs.detail(run_id)
    trial = detail["trials"][0]
    planned = {"factor": "MOM_20", "horizon": 1}
    assert trial["metrics"]["params"] == planned
    assert trial["metrics"]["hypothesis"] == "动量延续"
    assert trial["metrics"]["parent"] == {"run_id": "parent-run", "index": 0}
    assert trial["metrics"]["digest"] == digest_of(planned)
    assert trial["metrics"]["sharpe"] == 1.0
    assert trial["metrics"]["extra"] == "kept"

    second = jobs.step()
    assert second["action"] == "candidate"
    assert len(plans) == 2
    _, plan_context2, plan_prior2 = plans[1]
    assert plan_prior2 == detail["trials"]
    assert plan_context2["proposal"] == {}
    assert len(ev.calls) == 2
    assert ev.calls[1][1]["proposal"] == {"factor": "MOM_20", "horizon": 2}
    final = jobs.detail(run_id)
    trial2 = final["trials"][1]
    assert trial2["metrics"]["params"] == {"factor": "MOM_20", "horizon": 2}
    assert trial2["metrics"]["digest"] == digest_of({"factor": "MOM_20", "horizon": 2})
    assert trial2["metrics"]["parent"] == {"run_id": "parent-run", "index": 0}
    assert final["state"] == "completed" and final["completed"] == 2


def test_plan_candidate_receives_merged_proposal_and_overrides(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    seen = []

    def planner(config, context, prior_trials):
        seen.append((copy.deepcopy(context), copy.deepcopy(prior_trials)))
        merged = context["proposal"]
        return {"factor": merged["factor"], "horizon": merged["horizon"] + 1}

    jobs.plan_candidate = planner
    config = v2_config(roles=roles(researcher="manual"), candidates=1)
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(
        jobs,
        run_id,
        hid,
        {"factor": "MOM_20", "horizon": 2, "note": "note excluded"},
        "r1",
    )["ok"]
    result = jobs.step()
    assert result["action"] == "candidate"
    assert len(seen) == 1
    ctx, prior = seen[0]
    assert ctx["proposal"] == {"factor": "MOM_20", "horizon": 2}
    assert len(ctx["stages"]) == 1
    assert ctx["stages"][0]["proposal"]["note"] == "note excluded"
    assert prior == []
    assert ev.calls[0][1]["proposal"] == {"factor": "MOM_20", "horizon": 3}
    trial = jobs.detail(run_id)["trials"][0]
    assert trial["metrics"]["params"] == {"factor": "MOM_20", "horizon": 3}
    assert trial["metrics"]["parent"] is None


def test_plan_without_parent_sets_null_parent_and_default_digest(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    jobs.plan_candidate = lambda config, context, prior: {"factor_id": "B05"}
    config = v2_config(roles=roles(), candidates=1)
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "candidate"
    trial = jobs.detail(run_id)["trials"][0]
    assert trial["metrics"]["params"] == {"factor_id": "B05"}
    assert trial["metrics"]["parent"] is None
    assert trial["metrics"]["hypothesis"] == "动量延续"
    assert trial["metrics"]["digest"] == digest_of({"factor_id": "B05"})


def test_plan_space_exhausted_completes_without_budget_or_trial(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    calls = []

    def planner(config, context, prior_trials):
        calls.append(copy.deepcopy(prior_trials))
        raise ValueError("SPACE_EXHAUSTED")

    jobs.plan_candidate = planner
    config = v2_config(generations=2, iterations=2, candidates=2, budget=10)
    started = jobs.command("start", config, "s")
    run_id = started["run_id"]
    result = jobs.step()
    assert result["ok"] is True and result["action"] == "completed"
    assert result["state"] == "completed"
    detail = jobs.detail(run_id)
    assert detail["state"] == "completed"
    assert detail["reason"] == "SPACE_EXHAUSTED"
    assert detail["completed"] == 0
    assert detail["trials"] == []
    assert detail["best_score"] is None
    assert len(calls) == 1
    assert ev.calls == []
    assert jobs.step()["action"] == "idle"

    ev2 = Evaluator()
    jobs2 = new_jobs(tmp_path / "after-one", ev2)
    plan_calls = []

    def planner2(config, context, prior_trials):
        plan_calls.append(len(prior_trials))
        if prior_trials:
            raise ValueError("SPACE_EXHAUSTED")
        return {"factor": "MOM_20", "horizon": 1}

    jobs2.plan_candidate = planner2
    run2 = jobs2.command(
        "start",
        v2_config(generations=1, iterations=2, candidates=1, budget=10),
        "s2",
    )["run_id"]
    assert jobs2.step()["action"] == "candidate"
    result2 = jobs2.step()
    assert result2["action"] == "completed"
    detail2 = jobs2.detail(run2)
    assert detail2["state"] == "completed"
    assert detail2["reason"] == "SPACE_EXHAUSTED"
    assert detail2["completed"] == 1
    assert len(detail2["trials"]) == 1
    assert detail2["best_score"] == pytest.approx(1.0)
    assert plan_calls == [0, 1]
    assert len(ev2.calls) == 1


def test_plan_space_exhausted_after_handoff_stages(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    jobs.plan_candidate = lambda config, context, prior: (_ for _ in ()).throw(
        ValueError("SPACE_EXHAUSTED")
    )
    config = v2_config(roles=roles(researcher="manual"), candidates=1)
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(
        jobs, run_id, hid, {"factor": "MOM_20", "horizon": 1}, "r1"
    )["ok"]
    result = jobs.step()
    assert result["action"] == "completed"
    detail = jobs.detail(run_id)
    assert detail["reason"] == "SPACE_EXHAUSTED"
    assert detail["completed"] == 0 and detail["trials"] == []
    assert len(detail["stages"]) == 1
    assert ev.calls == []


def test_plan_value_error_counts_failure_and_keeps_merged_params(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    jobs.plan_candidate = lambda config, context, prior: (_ for _ in ()).throw(
        ValueError("DUPLICATE_CANDIDATE")
    )
    config = v2_config(
        roles=roles(researcher="manual"),
        generations=1,
        iterations=2,
        candidates=1,
        budget=1,
    )
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(
        jobs, run_id, hid, {"factor": "MOM_20", "horizon": 2}, "r1"
    )["ok"]
    result = jobs.step()
    assert result["action"] == "candidate"
    detail = jobs.detail(run_id)
    assert detail["state"] == "completed"
    assert detail["reason"] == "BUDGET_EXHAUSTED"
    assert detail["completed"] == 1
    assert len(detail["trials"]) == 1
    trial = detail["trials"][0]
    assert trial["score"] is None
    assert trial["error"] == "DUPLICATE_CANDIDATE"
    assert trial["metrics"]["params"] == {"factor": "MOM_20", "horizon": 2}
    assert trial["metrics"]["hypothesis"] == "动量延续"
    assert trial["metrics"]["parent"] is None
    assert trial["metrics"]["digest"] == digest_of({"factor": "MOM_20", "horizon": 2})
    assert ev.calls == []


def test_plan_empty_value_error_counts_as_plan_failed(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    jobs.plan_candidate = lambda config, context, prior: (_ for _ in ()).throw(
        ValueError("")
    )
    run_id = jobs.command(
        "start",
        v2_config(generations=1, iterations=1, candidates=1, budget=5),
        "s",
    )["run_id"]
    result = jobs.step()
    assert result["action"] == "candidate"
    detail = jobs.detail(run_id)
    assert detail["completed"] == 1
    assert detail["state"] == "completed"
    assert detail["reason"] == "COMPLETED"
    trial = detail["trials"][0]
    assert trial["score"] is None
    assert trial["error"] == "PLAN_FAILED"
    metrics = trial["metrics"]
    assert metrics["params"] == {}
    assert metrics["hypothesis"] == "动量延续"
    assert metrics["parent"] is None
    assert metrics["digest"] == digest_of({})
    assert ev.calls == []


def test_plan_unexpected_error_fails_run(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    jobs.plan_candidate = lambda config, context, prior: (_ for _ in ()).throw(
        RuntimeError("secret")
    )
    run_id = jobs.command("start", v2_config(candidates=1), "s")["run_id"]
    result = jobs.step()
    assert result["action"] == "candidate"
    assert "secret" not in str(result)
    detail = jobs.detail(run_id)
    assert detail["state"] == "failed"
    assert detail["reason"] == "PLANNER_ERROR"
    assert detail["completed"] == 1
    trial = detail["trials"][0]
    assert trial["error"] == "PLANNER_ERROR"
    metrics = trial["metrics"]
    assert metrics["params"] == {}
    assert metrics["hypothesis"] == "动量延续"
    assert metrics["parent"] is None
    assert metrics["digest"] == digest_of({})
    assert ev.calls == []


@pytest.mark.parametrize(
    "raw",
    [["not", "dict"], "text", 3, None, {"x": float("nan")}, {"x": object()}],
)
def test_plan_invalid_result_fails_run(tmp_path, raw) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    jobs.plan_candidate = lambda config, context, prior: raw
    run_id = jobs.command("start", v2_config(candidates=1), "s")["run_id"]
    result = jobs.step()
    assert result["action"] == "candidate"
    detail = jobs.detail(run_id)
    assert detail["state"] == "failed"
    assert detail["reason"] == "INVALID_PLAN"
    assert detail["completed"] == 1
    trial = detail["trials"][0]
    assert trial["error"] == "INVALID_PLAN"
    metrics = trial["metrics"]
    assert metrics["params"] == {}
    assert metrics["hypothesis"] == "动量延续"
    assert metrics["parent"] is None
    assert metrics["digest"] == digest_of({})
    assert ev.calls == []


def test_plan_error_code_truncated_to_200_chars(tmp_path) -> None:
    jobs = new_jobs(tmp_path)
    jobs.plan_candidate = lambda config, context, prior: (_ for _ in ()).throw(
        ValueError("E" * 400)
    )
    run_id = jobs.command("start", v2_config(), "s")["run_id"]
    jobs.step()
    trial = jobs.detail(run_id)["trials"][0]
    assert trial["error"] == "E" * 200


def test_reviewer_reject_records_failure_without_eval_or_plan(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    plan_calls = []

    def planner(config, context, prior_trials):
        plan_calls.append(copy.deepcopy(context))
        merged = context["proposal"]
        return {
            "factor": merged.get("factor", "MOM_20"),
            "horizon": merged.get("horizon", 1),
        }

    jobs.plan_candidate = planner
    config = v2_config(
        roles=roles(researcher="manual", reviewer="manual"),
        generations=1,
        iterations=2,
        candidates=1,
        budget=5,
    )
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(
        jobs, run_id, hid, {"factor": "MOM_20", "horizon": 2, "note": "r"}, "r0"
    )["ok"]
    assert jobs.step()["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "reviewer"
    assert ctx["proposal"] == {"factor": "MOM_20", "horizon": 2}
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(
        jobs, run_id, hid, {"approve": False, "note": "reject"}, "v0"
    )["ok"]
    result = jobs.step()
    assert result["action"] == "candidate"
    assert ev.calls == []
    assert plan_calls == []
    detail = jobs.detail(run_id)
    assert detail["completed"] == 1
    assert detail["state"] == "running"
    assert len(detail["trials"]) == 1
    trial = detail["trials"][0]
    assert trial["score"] is None
    assert trial["error"] == "REVIEW_REJECTED"
    assert trial["label"] == ""
    assert trial["artifact"] == ""
    assert trial["metrics"]["params"] == {"factor": "MOM_20", "horizon": 2}
    assert trial["metrics"]["hypothesis"] == "动量延续"
    assert trial["metrics"]["parent"] is None
    assert trial["metrics"]["digest"] == digest_of({"factor": "MOM_20", "horizon": 2})
    assert [entry["role"] for entry in detail["stages"]] == ["researcher", "reviewer"]
    assert detail["stages"][1]["proposal"] == {"approve": False, "note": "reject"}

    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(
        jobs, run_id, hid, {"factor": "REPORT_NP_YOY", "horizon": 1}, "r1"
    )["ok"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"approve": True, "note": "ok"}, "v1")["ok"]
    assert jobs.step()["action"] == "candidate"
    assert len(plan_calls) == 1
    assert plan_calls[0]["proposal"] == {"factor": "REPORT_NP_YOY", "horizon": 1}
    assert len(ev.calls) == 1
    final = jobs.detail(run_id)
    assert final["completed"] == 2
    assert final["trials"][1]["error"] is None
    assert final["trials"][1]["metrics"]["params"] == {
        "factor": "REPORT_NP_YOY",
        "horizon": 1,
    }
    assert final["state"] == "completed"


def test_reviewer_reject_without_proposal_uses_empty_params(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    config = v2_config(roles=roles(reviewer="manual"), candidates=1)
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"approve": False}, "v0")["ok"]
    assert jobs.step()["action"] == "candidate"
    assert ev.calls == []
    trial = jobs.detail(run_id)["trials"][0]
    assert trial["error"] == "REVIEW_REJECTED"
    assert trial["metrics"]["params"] == {}
    assert trial["metrics"]["digest"] == digest_of({})


def test_evaluator_failures_keep_planned_params_for_v2_only(tmp_path) -> None:
    ev = Evaluator(fail_on={0: "BAD_EVAL"})
    jobs = new_jobs(tmp_path, ev)
    jobs.plan_candidate = lambda config, context, prior: {
        "factor": "MOM_20",
        "horizon": len(prior) + 1,
    }
    config = v2_config(generations=1, iterations=2, candidates=1, budget=5)
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "candidate"
    assert jobs.step()["action"] == "candidate"
    detail = jobs.detail(run_id)
    failed = detail["trials"][0]
    assert failed["error"] == "BAD_EVAL"
    assert failed["score"] is None
    assert failed["metrics"].get("params") == {"factor": "MOM_20", "horizon": 1}
    assert failed["metrics"].get("hypothesis") == "动量延续"
    assert failed["metrics"].get("parent") is None
    assert failed["metrics"].get("digest") == digest_of(
        {"factor": "MOM_20", "horizon": 1}
    )
    succeeded = detail["trials"][1]
    assert succeeded["error"] is None
    assert succeeded["metrics"]["params"] == {"factor": "MOM_20", "horizon": 2}
    assert detail["state"] == "completed"

    ev_fatal = Evaluator(crash_on=set())
    ev_fatal.fail_on.clear()

    def raising(config, context):
        raise RuntimeError("fatal detail")

    jobs_fatal = Jobs(tmp_path / "fatal.sqlite", raising)
    jobs_fatal.plan_candidate = lambda config, context, prior: {"factor_id": "B05"}
    run_fatal = jobs_fatal.command("start", v2_config(candidates=1), "sf")["run_id"]
    result_fatal = jobs_fatal.step()
    assert result_fatal["action"] == "candidate"
    detail_fatal = jobs_fatal.detail(run_fatal)
    assert detail_fatal["state"] == "failed"
    assert detail_fatal["reason"] == "EVALUATOR_ERROR"
    trial_fatal = detail_fatal["trials"][0]
    assert trial_fatal["error"] == "EVALUATOR_ERROR"
    assert trial_fatal["metrics"]["params"] == {"factor_id": "B05"}
    assert trial_fatal["metrics"]["digest"] == digest_of({"factor_id": "B05"})

    ev_v1 = Evaluator(fail_on={0: "V1_BAD"})
    jobs_v1 = new_jobs(tmp_path / "v1", ev_v1)
    v1_plan_calls = []
    jobs_v1.plan_candidate = lambda config, context, prior: v1_plan_calls.append(1) or {}
    run_v1 = jobs_v1.command("start", v1_config(), "sv1")["run_id"]
    assert jobs_v1.step()["action"] == "candidate"
    assert jobs_v1.step()["action"] == "candidate"
    assert v1_plan_calls == []
    detail_v1 = jobs_v1.detail(run_v1)
    assert detail_v1["trials"][0]["error"] == "V1_BAD"
    assert detail_v1["trials"][0]["metrics"] == {}
    assert detail_v1["trials"][1]["metrics"]["params"] == {"stale": True}
    assert "stages" not in detail_v1


def test_plan_called_once_per_candidate_and_replays_after_crash(tmp_path) -> None:
    ev = Evaluator(crash_on={0})
    jobs = new_jobs(tmp_path, ev)
    calls = []

    def planner(config, context, prior_trials):
        calls.append((copy.deepcopy(context), copy.deepcopy(prior_trials)))
        return {"factor": "MOM_20", "horizon": len(prior_trials) + 1}

    jobs.plan_candidate = planner
    config = v2_config(generations=1, iterations=1, candidates=1, budget=5)
    run_id = jobs.command("start", config, "s")["run_id"]
    with pytest.raises(KeyboardInterrupt):
        jobs.step()
    assert len(calls) == 1
    assert calls[0][1] == []
    detail = jobs.detail(run_id)
    assert detail["completed"] == 0 and detail["trials"] == []
    ev.crash_on.clear()
    result = jobs.step()
    assert result["action"] == "candidate"
    assert len(calls) == 2
    assert calls[1] == calls[0]
    assert len(ev.calls) == 2
    assert ev.calls[1][1]["proposal"] == {"factor": "MOM_20", "horizon": 1}
    final = jobs.detail(run_id)
    assert final["state"] == "completed"
    assert final["trials"][0]["metrics"]["params"] == {
        "factor": "MOM_20",
        "horizon": 1,
    }
    assert jobs.step()["action"] == "idle"
    assert len(calls) == 2

    ev2 = Evaluator()
    jobs2 = new_jobs(tmp_path / "stages", ev2)
    stage_plan_calls = []
    jobs2.plan_candidate = lambda config, context, prior: (
        stage_plan_calls.append(copy.deepcopy(context))
        or {"factor": "MOM_20", "horizon": 1}
    )
    run2 = jobs2.command(
        "start", v2_config(roles=roles(lead="manual"), candidates=1), "s2"
    )["run_id"]
    assert jobs2.step()["action"] == "handoff"
    assert stage_plan_calls == []
    hid = jobs2.detail(run2)["handoff"]["handoff_id"]
    assert reply(jobs2, run2, hid, {"note": "goal"}, "r1")["ok"]
    assert jobs2.step()["action"] == "candidate"
    assert len(stage_plan_calls) == 1
    assert stage_plan_calls[0]["proposal"] == {}


def test_metrics_only_has_v2_fields_for_v2_trials(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    jobs.plan_candidate = lambda config, context, prior: {"formula": "rank(B07)-rank(B05)"}
    config = v2_config(candidates=1)
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "candidate"
    metrics = jobs.detail(run_id)["trials"][0]["metrics"]
    assert metrics["params"] == {"formula": "rank(B07)-rank(B05)"}
    assert metrics["digest"] == digest_of({"formula": "rank(B07)-rank(B05)"})
    assert set(metrics) >= {"sharpe", "params", "hypothesis", "parent", "digest", "extra"}
    assert set(jobs.detail(run_id)) == SUMMARY_KEYS | {"trials", "handoff", "stages"}


@pytest.mark.parametrize("action", ["pause", "stop"])
def test_exhaustion_never_overrides_a_control_during_planning(tmp_path, action):
    evaluator = Evaluator()
    jobs = Jobs(tmp_path, evaluator)
    rid = jobs.command("start", v2_config(), "start")["run_id"]

    def exhausted(*_):
        row = jobs.detail(rid)
        control = {"run_id": rid, "expected_revision": row["revision"]}
        assert jobs.command(action, control, "control")["ok"]
        raise ValueError("SPACE_EXHAUSTED")

    jobs.plan_candidate = exhausted
    jobs.step()
    assert jobs.detail(rid)["state"] == ("paused" if action == "pause" else "stopped")
    assert not evaluator.calls
    missing = jobs._write(lambda db: jobs._finish_space(db, {"run_id": "absent"}))
    assert missing == {"ok": False, "error": "NOT_FOUND"}


def test_legacy_metrics_and_invalid_serialization_are_safe():
    from factorlab.jobs.studio import _v2_metrics, _with_v2_metrics

    assert _v2_metrics(v1_config(), {"value": 1})["hypothesis"] == ""
    outcome = {"kind": "success", "metrics_json": '{"score":1e999}'}
    assert _with_v2_metrics(outcome, v2_config(), {}) == {"kind": "fatal", "error": "INVALID_RESULT"}
