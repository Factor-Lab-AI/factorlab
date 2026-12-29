"""Engine tests for reviewer rejection auditing binding.planned candidates."""

from __future__ import annotations

import copy
import hashlib
import json

import pytest

from factorlab.jobs.studio import Jobs


def roles(**overrides: str) -> dict[str, str]:
    value = {"lead": "", "researcher": "", "engineer": "", "reviewer": "", "analyst": ""}
    value.update(overrides)
    return value


def v2_config(**overrides):
    design = {
        "version": 2,
        "mode": "explore",
        "hypothesis": "审查员单角色去重",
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
        "name": "v2-review-planned",
        "layer": "L2",
        "dataset": "demo",
        "generations": 1,
        "iterations": 2,
        "candidates": 1,
        "patience": 0,
        "min_delta": 0.0,
        "budget": 5,
        "seed": 7,
        "profile_id": "",
        "params": {},
        "design": design,
    }
    config.update(top)
    return config


def digest_of(params: dict) -> str:
    raw = json.dumps(
        params, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def reply(jobs: Jobs, run_id: str, handoff_id: str, proposal: dict, command_id: str):
    return jobs.command(
        "reply",
        {"run_id": run_id, "handoff_id": handoff_id, "proposal": proposal},
        command_id,
    )


def test_reviewer_rejection_audits_binding_planned_candidate(tmp_path) -> None:
    planned = {"factor": "MOM_20", "horizon": 2}
    ev_calls = []
    plan_calls = []

    def evaluator(config, context):
        ev_calls.append(copy.deepcopy(context))
        return {"score": 1.5, "metrics": {"sharpe": 1.5}, "label": "ok", "artifact": ""}

    def planner(config, context, prior_trials):
        plan_calls.append(copy.deepcopy(prior_trials))
        return {"factor": "MOM_20", "horizon": 3}

    jobs = Jobs(tmp_path / "planned.sqlite", evaluator)
    jobs.plan_candidate = planner
    jobs.handoff_binding = lambda config, context, key: {
        "planned": copy.deepcopy(planned),
        "role": context.get("role"),
    }
    config = v2_config(roles=roles(reviewer="manual"), generations=1, iterations=2, candidates=1)
    run_id = jobs.command("start", config, "s")["run_id"]

    assert jobs.step()["action"] == "handoff"
    pending = jobs.detail(run_id)["handoff"]
    assert pending["context"]["role"] == "reviewer"
    assert pending["context"]["binding"]["planned"] == planned
    hid = pending["handoff_id"]
    assert reply(jobs, run_id, hid, {"approve": False, "note": "no"}, "v0")["ok"]

    result = jobs.step()
    assert result["action"] == "candidate"
    assert ev_calls == []
    assert plan_calls == []
    detail = jobs.detail(run_id)
    assert detail["completed"] == 1
    trial = detail["trials"][0]
    assert trial["error"] == "REVIEW_REJECTED"
    assert trial["score"] is None
    assert trial["metrics"]["params"] == planned
    assert trial["metrics"]["digest"] == digest_of(planned)
    assert trial["metrics"]["hypothesis"] == "审查员单角色去重"
    assert trial["metrics"]["parent"] is None

    assert jobs.step()["action"] == "handoff"
    assert jobs.detail(run_id)["handoff"]["context"]["role"] == "reviewer"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"approve": True, "note": "ok"}, "v1")["ok"]
    assert jobs.step()["action"] == "candidate"
    assert len(plan_calls) == 1
    assert plan_calls[0][0]["error"] == "REVIEW_REJECTED"
    assert plan_calls[0][0]["metrics"]["params"] == planned
    assert len(ev_calls) == 1
    final = jobs.detail(run_id)
    assert final["completed"] == 2
    assert final["state"] == "completed"
    assert final["trials"][1]["metrics"]["params"] == {
        "factor": "MOM_20",
        "horizon": 3,
    }


def test_reviewer_rejection_uses_planned_formula_binding(tmp_path) -> None:
    planned = {"formula": "rank(B07)-rank(B05)"}
    jobs = Jobs(
        tmp_path / "formula.sqlite",
        lambda config, context: {
            "score": 1.0,
            "metrics": {},
            "label": "",
            "artifact": "",
        },
    )
    jobs.handoff_binding = lambda config, context, key: {"planned": planned}
    config = v2_config(roles=roles(reviewer="manual"), candidates=1)
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"approve": False}, "v0")["ok"]
    assert jobs.step()["action"] == "candidate"
    trial = jobs.detail(run_id)["trials"][0]
    assert trial["error"] == "REVIEW_REJECTED"
    assert trial["metrics"]["params"] == planned
    assert trial["metrics"]["digest"] == digest_of(planned)


@pytest.mark.parametrize(
    "binding",
    [
        None,
        {"other": 1},
        {"planned": None},
        {"planned": []},
        {"planned": "text"},
        {"planned": {}},
        {"planned": True},
        ["not", "a", "dict"],
    ],
)
def test_reviewer_rejection_falls_back_without_actual_planned_dict(
    tmp_path, binding
) -> None:
    merged = {"factor": "MOM_20", "horizon": 1}
    jobs = Jobs(
        tmp_path / "fallback.sqlite",
        lambda config, context: {
            "score": 1.0,
            "metrics": {},
            "label": "",
            "artifact": "",
        },
    )
    if binding is not None:
        jobs.handoff_binding = lambda config, context, key: copy.deepcopy(binding)
    config = v2_config(
        roles=roles(researcher="manual", reviewer="manual"), candidates=1
    )
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, merged, "r0")["ok"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"approve": False}, "v0")["ok"]
    assert jobs.step()["action"] == "candidate"
    trial = jobs.detail(run_id)["trials"][0]
    assert trial["error"] == "REVIEW_REJECTED"
    assert trial["metrics"]["params"] == merged
    assert trial["metrics"]["digest"] == digest_of(merged)


def test_reviewer_rejection_planned_requires_binding_dict(tmp_path) -> None:
    merged = {"factor": "REPORT_NP_YOY", "horizon": 1}
    jobs = Jobs(
        tmp_path / "binding_list.sqlite",
        lambda config, context: {
            "score": 1.0,
            "metrics": {},
            "label": "",
            "artifact": "",
        },
    )
    jobs.handoff_binding = lambda config, context, key: ["planned-not-dict"]
    config = v2_config(
        roles=roles(researcher="manual", reviewer="manual"), candidates=1
    )
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, merged, "r0")["ok"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"approve": False}, "v0")["ok"]
    assert jobs.step()["action"] == "candidate"
    trial = jobs.detail(run_id)["trials"][0]
    assert trial["metrics"]["params"] == merged
    assert trial["metrics"]["digest"] == digest_of(merged)
