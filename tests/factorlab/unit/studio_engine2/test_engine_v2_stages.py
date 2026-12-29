"""Engine tests for Studio v2 persistent multi-role handoff stages."""

from __future__ import annotations

import copy
import hashlib
import json
import threading
from pathlib import Path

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
SUCCESS_KEYS = {"ok", "run_id", "state", "revision"}


def roles(**overrides: str) -> dict[str, str]:
    value = {"lead": "", "researcher": "", "engineer": "", "reviewer": "", "analyst": ""}
    value.update(overrides)
    return value


TOP_LEVEL_KEYS = {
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


def v2_config(**overrides):
    design = {
        "version": 2,
        "mode": "explore",
        "hypothesis": "synthetic hypothesis",
        "formula": "",
        "roles": roles(),
        "max_calls": 5,
    }
    top = {}
    for key in list(overrides):
        if key in TOP_LEVEL_KEYS:
            top[key] = overrides.pop(key)
    design.update(overrides)
    config = {
        "name": "v2-job",
        "layer": "L2",
        "dataset": "demo",
        "generations": 1,
        "iterations": 1,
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


def v1_config(**overrides):
    config = {
        "name": "v1-job",
        "layer": "L2",
        "dataset": "demo",
        "generations": 1,
        "iterations": 1,
        "candidates": 1,
        "patience": 0,
        "min_delta": 0.0,
        "budget": 10,
        "seed": 7,
        "profile_id": "model-a",
        "params": {"alpha": 0.5},
    }
    config.update(overrides)
    return config


class Evaluator:
    def __init__(self):
        self.calls: list[tuple[dict, dict]] = []

    def __call__(self, config, context):
        self.calls.append((copy.deepcopy(config), copy.deepcopy(context)))
        idx = context["index"]
        score = float(idx + 1)
        return {
            "score": score,
            "metrics": {"sharpe": score, "params": {"stale": True}},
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


def test_multistage_handoff_order_context_and_proposal(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    config = v2_config(
        roles=roles(
            lead="manual",
            researcher="p-res",
            engineer="p-eng",
            reviewer="manual",
            analyst="p-ana",
        ),
        generations=1,
        iterations=2,
        candidates=1,
        budget=5,
    )
    started = jobs.command("start", config, "start")
    assert started["ok"] is True and started["state"] == "queued"
    run_id = started["run_id"]

    first = jobs.step()
    assert first["action"] == "handoff" and first["state"] == "waiting"
    detail = jobs.detail(run_id)
    pending = detail.get("handoff")
    assert pending is not None
    h0 = pending["handoff_id"]
    assert pending["context"] == {
        "run_id": run_id,
        "generation": 1,
        "iteration": 1,
        "candidate": 1,
        "index": 0,
        "proposal": {},
        "role": "lead",
        "profile_id": "manual",
        "stages": [],
    }
    assert ev.calls == []
    assert set(detail) == SUMMARY_KEYS | {"trials", "handoff", "stages"}
    assert detail["stages"] == []

    lead_reply = reply(jobs, run_id, h0, {"note": "goal"}, "rep-lead-0")
    assert set(lead_reply) == SUCCESS_KEYS and lead_reply["ok"] is True
    assert lead_reply["state"] == "queued"
    after_lead = jobs.detail(run_id)
    assert after_lead["handoff"] is None
    assert after_lead["stages"] == [
        {"index": 0, "role": "lead", "profile_id": "manual", "proposal": {"note": "goal"}}
    ]

    second = jobs.step()
    assert second["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "researcher" and ctx["profile_id"] == "p-res"
    assert ctx["proposal"] == {}
    assert ctx["index"] == 0 and ctx["candidate"] == 1
    assert ctx["stages"] == [
        {"index": 0, "role": "lead", "profile_id": "manual", "proposal": {"note": "goal"}}
    ]
    h1 = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert (
        reply(
            jobs,
            run_id,
            h1,
            {"factor": "MOM_20", "horizon": 2, "note": "raw note"},
            "rep-res-0",
        )["ok"]
        is True
    )

    third = jobs.step()
    assert third["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "engineer" and ctx["profile_id"] == "p-eng"
    assert ctx["proposal"] == {"factor": "MOM_20", "horizon": 2}
    assert len(ctx["stages"]) == 2
    assert ctx["stages"][1] == {
        "index": 0,
        "role": "researcher",
        "profile_id": "p-res",
        "proposal": {"factor": "MOM_20", "horizon": 2, "note": "raw note"},
    }
    h2 = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, h2, {"horizon": 3, "note": "e"}, "rep-eng-0")["ok"]

    fourth = jobs.step()
    assert fourth["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "reviewer" and ctx["profile_id"] == "manual"
    assert ctx["proposal"] == {"factor": "MOM_20", "horizon": 3}
    assert len(ctx["stages"]) == 3
    h3 = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, h3, {"approve": True, "note": "ok"}, "rep-rev-0")["ok"]
    assert ev.calls == []

    fifth = jobs.step()
    assert fifth["action"] == "candidate"
    assert len(ev.calls) == 1
    _, eval_context = ev.calls[0]
    assert eval_context["proposal"] == {"factor": "MOM_20", "horizon": 3}
    assert eval_context["index"] == 0
    assert len(eval_context["stages"]) == 4
    assert [entry["role"] for entry in eval_context["stages"]] == [
        "lead",
        "researcher",
        "engineer",
        "reviewer",
    ]
    detail = jobs.detail(run_id)
    assert detail["completed"] == 1 and len(detail["trials"]) == 1

    sixth = jobs.step()
    assert sixth["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["index"] == 1 and ctx["generation"] == 1 and ctx["iteration"] == 2
    assert ctx["role"] == "analyst" and ctx["profile_id"] == "p-ana"
    assert ctx["proposal"] == {}
    assert ctx["stages"] == []
    h4 = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, h4, {"note": "previous review"}, "rep-ana-1")["ok"]

    assert jobs.step()["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "lead"
    assert ctx["proposal"] == {}
    assert [entry["role"] for entry in ctx["stages"]] == ["analyst"]
    h5 = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, h5, {"note": "next goal"}, "rep-lead-1")["ok"]

    assert jobs.step()["action"] == "handoff"
    h6 = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert jobs.detail(run_id)["handoff"]["context"]["role"] == "researcher"
    assert (
        reply(
            jobs,
            run_id,
            h6,
            {"factor": "REPORT_NP_YOY", "horizon": 1},
            "rep-res-1",
        )["ok"]
        is True
    )
    assert jobs.step()["action"] == "handoff"
    assert jobs.detail(run_id)["handoff"]["context"]["role"] == "engineer"
    h7 = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, h7, {"note": "no change"}, "rep-eng-1")["ok"]
    assert jobs.step()["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "reviewer"
    assert ctx["proposal"] == {"factor": "REPORT_NP_YOY", "horizon": 1}
    h8 = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, h8, {"approve": True}, "rep-rev-1")["ok"]

    assert jobs.step()["action"] == "candidate"
    assert len(ev.calls) == 2
    assert ev.calls[1][1]["proposal"] == {"factor": "REPORT_NP_YOY", "horizon": 1}
    assert ev.calls[1][1]["index"] == 1
    final = jobs.detail(run_id)
    assert final["state"] == "completed"
    assert final["completed"] == 2
    assert [entry["role"] for entry in final["stages"]] == [
        "lead",
        "researcher",
        "engineer",
        "reviewer",
        "analyst",
        "lead",
        "researcher",
        "engineer",
        "reviewer",
    ]
    assert [entry["index"] for entry in final["stages"]] == [0, 0, 0, 0, 1, 1, 1, 1, 1]


def test_empty_roles_skipped_and_formula_param_switching(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    config = v2_config(
        roles=roles(researcher="manual", analyst="p-ana"),
        generations=1,
        iterations=2,
        candidates=1,
        budget=5,
    )
    run_id = jobs.command("start", config, "s")["run_id"]
    first = jobs.step()
    assert first["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "researcher" and ctx["index"] == 0
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(
        jobs, run_id, hid, {"formula": "rank(B07)-rank(B05)", "note": "f"}, "r0"
    )["ok"]
    assert jobs.step()["action"] == "candidate"
    assert ev.calls[0][1]["proposal"] == {"formula": "rank(B07)-rank(B05)"}

    assert jobs.step()["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "analyst" and ctx["index"] == 1
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"note": "analyst note"}, "a1")["ok"]
    assert jobs.step()["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "researcher" and ctx["proposal"] == {}
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"factor": "MOM_20", "horizon": 1}, "r1")["ok"]
    assert jobs.step()["action"] == "candidate"
    assert ev.calls[1][1]["proposal"] == {"factor": "MOM_20", "horizon": 1}
    detail = jobs.detail(run_id)
    assert [e["role"] for e in detail["stages"]] == [
        "researcher",
        "analyst",
        "researcher",
    ]


def test_formula_and_param_switch_clears_previous_shape(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    config = v2_config(
        roles=roles(researcher="r", engineer="e"),
        generations=1,
        iterations=3,
        candidates=1,
        budget=6,
    )
    run_id = jobs.command("start", config, "s")["run_id"]

    def run_candidate(researcher_reply: dict, engineer_reply: dict, n: int) -> dict:
        assert jobs.step()["action"] == "handoff"
        hid = jobs.detail(run_id)["handoff"]["handoff_id"]
        assert reply(jobs, run_id, hid, researcher_reply, f"r-{n}")["ok"]
        assert jobs.step()["action"] == "handoff"
        ctx = jobs.detail(run_id)["handoff"]["context"]
        assert ctx["role"] == "engineer"
        hid = jobs.detail(run_id)["handoff"]["handoff_id"]
        assert reply(jobs, run_id, hid, engineer_reply, f"e-{n}")["ok"]
        assert jobs.step()["action"] == "candidate"
        return ev.calls[-1][1]["proposal"]

    first = run_candidate(
        {"factor": "MOM_20", "horizon": 2},
        {"formula": "rank(B07)-rank(B05)", "note": "switch"},
        0,
    )
    assert first == {"formula": "rank(B07)-rank(B05)"}
    second = run_candidate(
        {"formula": "where_low(B05,0.3,B07)"},
        {"factor": "REPORT_NP_YOY", "horizon": 4},
        1,
    )
    assert second == {"factor": "REPORT_NP_YOY", "horizon": 4}
    third = run_candidate(
        {"formula": "rank(B07)-rank(B05)"},
        {"note": "keep formula"},
        2,
    )
    assert third == {"formula": "rank(B07)-rank(B05)"}


def test_all_roles_empty_runs_script_candidate(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    run_id = jobs.command("start", v2_config(roles=roles()), "s")["run_id"]
    result = jobs.step()
    assert result["action"] == "candidate"
    assert len(ev.calls) == 1
    ctx = ev.calls[0][1]
    assert ctx["proposal"] == {}
    assert ctx.get("stages") == []
    detail = jobs.detail(run_id)
    assert detail["stages"] == []
    assert detail["state"] == "completed"


def test_manual_and_auto_reply_same_command_and_idempotency(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    config = v2_config(roles=roles(lead="manual", researcher="p-res"))
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    pending = jobs.detail(run_id)["handoff"]
    assert pending["context"]["profile_id"] == "manual"
    hid = pending["handoff_id"]
    payload = {"run_id": run_id, "handoff_id": hid, "proposal": {"note": "goal"}}
    first = jobs.command("reply", payload, "same-reply")
    replay = jobs.command("reply", payload, "same-reply")
    assert first == replay
    assert set(first) == SUCCESS_KEYS and first["ok"] is True
    dup = jobs.command(
        "reply",
        {"run_id": run_id, "handoff_id": hid, "proposal": {"note": "other"}},
        "other-reply",
    )
    assert dup["ok"] is False and dup["error"] == "HANDOFF_ALREADY_REPLIED"
    bad = jobs.command(
        "reply",
        {"run_id": run_id, "handoff_id": hid, "proposal": {}},
        "same-reply",
    )
    assert bad["ok"] is False and bad["error"] == "COMMAND_ID_CONFLICT"
    assert jobs.step()["action"] == "handoff"
    pending = jobs.detail(run_id)["handoff"]
    assert pending["context"]["profile_id"] == "p-res"
    hid2 = pending["handoff_id"]
    assert reply(jobs, run_id, hid2, {"factor": "MOM_20", "horizon": 1}, "r2")["ok"]
    assert jobs.step()["action"] == "candidate"
    assert len(ev.calls) == 1
    assert jobs.detail(run_id)["handoff"] is None


def test_pause_resume_stop_multistage(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    config = v2_config(roles=roles(researcher="manual", reviewer="manual"))
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    pending = jobs.detail(run_id)["handoff"]
    hid = pending["handoff_id"]
    rev = jobs.detail(run_id)["revision"]
    paused = jobs.command("pause", {"run_id": run_id, "expected_revision": rev}, "p1")
    assert paused["ok"] is True and paused["state"] == "paused"
    assert jobs.detail(run_id)["handoff"]["handoff_id"] == hid
    replied = reply(jobs, run_id, hid, {"factor": "MOM_20", "horizon": 1}, "r1")
    assert replied["ok"] is True and replied["state"] == "paused"
    assert jobs.detail(run_id)["handoff"] is None
    assert jobs.step()["action"] == "idle"
    assert ev.calls == []
    rev = jobs.detail(run_id)["revision"]
    assert (
        jobs.command("resume", {"run_id": run_id, "expected_revision": rev}, "res")[
            "state"
        ]
        == "queued"
    )
    assert jobs.step()["action"] == "handoff"
    ctx = jobs.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "reviewer"
    assert ctx["proposal"] == {"factor": "MOM_20", "horizon": 1}
    hid2 = jobs.detail(run_id)["handoff"]["handoff_id"]
    rev = jobs.detail(run_id)["revision"]
    stopped = jobs.command("stop", {"run_id": run_id, "expected_revision": rev}, "st")
    assert stopped["ok"] is True and stopped["state"] == "stopped"
    assert jobs.detail(run_id)["handoff"] is None
    late = reply(jobs, run_id, hid2, {"approve": True}, "late")
    assert late["ok"] is False and late["error"] == "HANDOFF_CLOSED"
    assert jobs.step()["action"] == "idle"
    detail = jobs.detail(run_id)
    assert detail["state"] == "stopped" and detail["reason"] == "STOPPED"
    assert [e["role"] for e in detail["stages"]] == ["researcher"]
    assert ev.calls == []


def test_recovery_across_instances_and_stage_history(tmp_path) -> None:
    path = tmp_path / "shared.sqlite"
    jobs1 = Jobs(path, Evaluator())
    config = v2_config(roles=roles(lead="manual", researcher="p-res"))
    run_id = jobs1.command("start", config, "s")["run_id"]
    assert jobs1.step()["action"] == "handoff"
    hid = jobs1.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs1, run_id, hid, {"note": "lead goal"}, "r1")["ok"]

    seen = []

    def evaluator(config, context):
        seen.append(copy.deepcopy(context))
        return {"score": 0.5, "metrics": {}, "label": "ok", "artifact": ""}

    jobs2 = Jobs(path, evaluator)
    detail = jobs2.detail(run_id)
    assert detail["state"] == "queued"
    assert detail["handoff"] is None
    assert detail["stages"] == [
        {"index": 0, "role": "lead", "profile_id": "manual", "proposal": {"note": "lead goal"}}
    ]
    assert jobs2.step()["action"] == "handoff"
    ctx = jobs2.detail(run_id)["handoff"]["context"]
    assert ctx["role"] == "researcher"
    assert ctx["stages"] == detail["stages"]
    hid2 = jobs2.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs2, run_id, hid2, {"factor": "MOM_20", "horizon": 2}, "r2")["ok"]
    assert jobs2.step()["action"] == "candidate"
    assert seen[0]["proposal"] == {"factor": "MOM_20", "horizon": 2}
    final = jobs1.detail(run_id)
    assert final["state"] == "completed"
    assert len(final["stages"]) == 2
    assert final["completed"] == 1


def test_binding_callback_uses_role_profile_stages_and_revalidates(tmp_path) -> None:
    jobs = new_jobs(tmp_path)
    calls: list[tuple[dict, dict, str]] = []

    def binding(config, context, key):
        calls.append((copy.deepcopy(config), copy.deepcopy(context), key))
        return {
            "role": context.get("role"),
            "profile_id": context.get("profile_id"),
            "proposal": context.get("proposal"),
            "stages": copy.deepcopy(context.get("stages")),
            "handoff_id": key,
        }

    jobs.handoff_binding = binding
    config = v2_config(roles=roles(lead="manual", researcher="p-res"))
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    pending = jobs.detail(run_id)["handoff"]
    ctx = pending["context"]
    assert ctx["role"] == "lead" and ctx["profile_id"] == "manual"
    assert ctx["stages"] == []
    assert ctx["binding"] == {
        "role": "lead",
        "profile_id": "manual",
        "proposal": {},
        "stages": [],
        "handoff_id": pending["handoff_id"],
    }
    assert "binding" not in calls[0][1]
    hid = pending["handoff_id"]
    assert reply(jobs, run_id, hid, {"note": "goal"}, "r1")["ok"]

    assert jobs.step()["action"] == "handoff"
    pending2 = jobs.detail(run_id)["handoff"]
    ctx2 = pending2["context"]
    assert ctx2["role"] == "researcher"
    assert ctx2["stages"] == [
        {"index": 0, "role": "lead", "profile_id": "manual", "proposal": {"note": "goal"}}
    ]
    assert ctx2["binding"]["stages"] == ctx2["stages"]
    assert len(calls) == 3
    assert calls[1][1].get("binding") == ctx["binding"]
    assert calls[1][2] == hid
    assert "binding" not in calls[2][1]
    assert calls[2][1]["stages"] == ctx2["stages"]
    hid2 = pending2["handoff_id"]
    assert reply(jobs, run_id, hid2, {"factor": "MOM_20", "horizon": 1}, "r2")["ok"]

    assert jobs.step()["action"] == "candidate"
    verification_calls = calls[3:]
    assert len(verification_calls) == 2
    assert all("binding" in c[1] for c in verification_calls)
    assert verification_calls[0][2] == hid
    assert verification_calls[1][2] == hid2
    assert verification_calls[1][1]["stages"] == ctx2["stages"]


def test_binding_mismatch_and_unavailable_fail_without_evaluation(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path / "mismatch", ev)
    jobs.handoff_binding = lambda config, context, key: {"v": 1, "id": key}
    config = v2_config(roles=roles(researcher="p-res"))
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"factor": "MOM_20", "horizon": 1}, "r1")["ok"]
    jobs.handoff_binding = lambda config, context, key: {"v": 2, "id": key}
    result = jobs.step()
    assert result["action"] == "failed"
    detail = jobs.detail(run_id)
    assert detail["state"] == "failed" and detail["reason"] == "HANDOFF_MISMATCH"
    assert ev.calls == [] and detail["trials"] == []

    jobs2 = new_jobs(tmp_path / "unavailable", ev)
    def unavailable(config, context, key):
        raise ValueError("HANDOFF_UNAVAILABLE")

    jobs2.handoff_binding = unavailable
    run2 = jobs2.command("start", config, "s2")["run_id"]
    res2 = jobs2.step()
    assert res2["action"] == "failed"
    detail2 = jobs2.detail(run2)
    assert detail2["state"] == "failed"
    assert detail2["reason"] == "HANDOFF_UNAVAILABLE"
    assert detail2["handoff"] is None and ev.calls == []

    jobs3 = new_jobs(tmp_path / "reverify", ev)
    jobs3.handoff_binding = lambda config, context, key: {"v": 1, "id": key}
    run3 = jobs3.command("start", config, "s3")["run_id"]
    assert jobs3.step()["action"] == "handoff"
    hid3 = jobs3.detail(run3)["handoff"]["handoff_id"]
    assert reply(jobs3, run3, hid3, {"factor": "MOM_20", "horizon": 1}, "r3")["ok"]

    def broken(config, context, key):
        raise ValueError("gone")

    jobs3.handoff_binding = broken
    res3 = jobs3.step()
    assert res3["action"] == "failed"
    detail3 = jobs3.detail(run3)
    assert detail3["state"] == "failed"
    assert detail3["reason"] == "HANDOFF_UNAVAILABLE"
    assert ev.calls == []


def test_v1_detail_and_context_structure_unchanged(tmp_path) -> None:
    ev = Evaluator()
    jobs = new_jobs(tmp_path, ev)
    config = v1_config()
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    detail = jobs.detail(run_id)
    assert set(detail) == SUMMARY_KEYS | {"trials", "handoff"}
    assert "stages" not in detail
    pending = detail["handoff"]
    assert pending["context"] == {
        "run_id": run_id,
        "generation": 1,
        "iteration": 1,
        "candidate": 1,
        "index": 0,
        "proposal": {},
    }
    hid = pending["handoff_id"]
    assert reply(jobs, run_id, hid, {"alpha": 0.7}, "r1")["ok"]
    assert jobs.step()["action"] == "candidate"
    final = jobs.detail(run_id)
    assert set(final) == SUMMARY_KEYS | {"trials", "handoff"}
    trial = final["trials"][0]
    assert trial["metrics"] == {"sharpe": 1.0, "params": {"stale": True}}
    assert ev.calls[0][1] == {
        "run_id": run_id,
        "generation": 1,
        "iteration": 1,
        "candidate": 1,
        "index": 0,
        "proposal": {"alpha": 0.7},
    }


def test_concurrent_stage_replies_yield_single_winner(tmp_path) -> None:
    jobs = new_jobs(tmp_path)
    config = v2_config(roles=roles(lead="manual", researcher="p-res"))
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    results = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def send(n: int) -> None:
        barrier.wait(timeout=5)
        response = reply(
            jobs, run_id, hid, {"note": f"note-{n}"}, f"concurrent-{n}"
        )
        with lock:
            results.append(response)

    threads = [threading.Thread(target=send, args=(n,)) for n in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert len(results) == 2
    assert sum(1 for item in results if item["ok"]) == 1
    assert sum(
        1 for item in results if item.get("error") == "HANDOFF_ALREADY_REPLIED"
    ) == 1
    detail = jobs.detail(run_id)
    assert len(detail["stages"]) == 1
    assert detail["stages"][0]["proposal"] in ({"note": "note-0"}, {"note": "note-1"})


def test_waiting_multistage_run_does_not_block_other_run_and_busy_step(tmp_path) -> None:
    started = threading.Event()
    release = threading.Event()
    calls = []

    def evaluator(config, context):
        calls.append(context["index"])
        if config["name"] == "slow":
            started.set()
            assert release.wait(timeout=5)
        return {"score": 1.0, "metrics": {}, "label": "", "artifact": ""}

    path = tmp_path / "busy.sqlite"
    jobs = Jobs(path, evaluator)
    waiting = jobs.command(
        "start", v2_config(roles=roles(lead="manual")), "s-wait"
    )["run_id"]
    assert jobs.step()["action"] == "handoff"
    other = jobs.command(
        "start", v2_config(name="slow", roles=roles()), "s-other"
    )["run_id"]
    holder = {}
    thread = threading.Thread(target=lambda: holder.setdefault("r", jobs.step()))
    thread.start()
    assert started.wait(timeout=5)
    second_instance = Jobs(path, evaluator)
    busy = second_instance.step()
    assert busy["action"] == "busy" and busy["run_id"] == other
    release.set()
    thread.join(timeout=5)
    assert holder["r"]["action"] == "candidate"
    assert jobs.detail(other)["state"] == "completed"
    assert jobs.detail(waiting)["state"] == "waiting"
    waiting_step = jobs.step()
    assert waiting_step["action"] == "waiting"
    assert waiting_step["run_id"] == waiting
    assert calls == [0]


def test_evaluator_mutation_does_not_corrupt_planned_params(tmp_path) -> None:
    planned = {"factor": "MOM_20", "horizon": 1, "tags": ["a"]}

    def planner(config, context, prior_trials):
        return copy.deepcopy(planned)

    def evaluator(config, context):
        context["proposal"]["horizon"] = 99
        context["proposal"]["tags"].append("mutated")
        context["proposal"]["extra"] = True
        return {"score": 1.0, "metrics": {"sharpe": 1.0}, "label": "ok", "artifact": ""}

    jobs = Jobs(tmp_path / "mutation.sqlite", evaluator)
    jobs.plan_candidate = planner
    run_id = jobs.command("start", v2_config(roles=roles()), "s")["run_id"]
    assert jobs.step()["action"] == "candidate"
    trial = jobs.detail(run_id)["trials"][0]
    assert trial["metrics"]["params"] == planned
    raw = json.dumps(
        planned, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")
    assert trial["metrics"]["digest"] == hashlib.sha256(raw).hexdigest()


def test_planner_and_evaluator_context_mutation_is_isolated(tmp_path) -> None:
    captured = []

    def planner(config, context, prior_trials):
        context["proposal"]["injected"] = "planner"
        context["stages"].append({"role": "fake", "profile_id": "x", "proposal": {}})
        return {"factor_id": "B05"}

    def evaluator(config, context):
        captured.append(copy.deepcopy(context))
        return {"score": 1.0, "metrics": {}, "label": "", "artifact": ""}

    jobs = Jobs(tmp_path / "isolated.sqlite", evaluator)
    jobs.plan_candidate = planner
    config = v2_config(roles=roles(lead="manual"), candidates=1)
    run_id = jobs.command("start", config, "s")["run_id"]
    assert jobs.step()["action"] == "handoff"
    hid = jobs.detail(run_id)["handoff"]["handoff_id"]
    assert reply(jobs, run_id, hid, {"note": "goal"}, "r1")["ok"]
    assert jobs.step()["action"] == "candidate"
    assert captured[0]["proposal"] == {"factor_id": "B05"}
    assert len(captured[0]["stages"]) == 1
    detail = jobs.detail(run_id)
    assert trial_params(detail) == {"factor_id": "B05"}
    assert [entry["role"] for entry in detail["stages"]] == ["lead"]


def trial_params(detail: dict) -> dict:
    return detail["trials"][0]["metrics"]["params"]
