"""Bind the Studio 2.1 research roles to this project's registered plugin choices."""

from __future__ import annotations

import json

from factorlab.jobs.registry import check_parameters, digest
from factorlab.jobs.studio_rules import DuplicateCandidate

from . import trials


_DUTIES = {
    "lead": "Set a testable goal in note.",
    "researcher": "Propose a distinct candidate consistent with the hypothesis.",
    "engineer": "Refine the proposed parameters into one executable candidate.",
    "reviewer": "Check causal timing and feasibility. Return approve and optional note.",
    "analyst": "Use past trials to propose the next direction in note.",
}


def model_directions(config: dict, context: dict) -> dict:
    """Pick only earlier guidance from the verified, current candidate."""
    directions = {"hypothesis": config["design"]["hypothesis"]}
    for stage in context["stages"]:
        role = stage["role"]
        if role in ("analyst", "lead") and stage["index"] == context["index"]:
            directions[role] = stage["proposal"].get("note")
    return directions


def model_summary(context: dict) -> str:
    """Project only the current task and its typed proposal, never a project dump."""
    role = context["role"]
    if set(context["binding"]["allowed"]) == {"note"} and role in ("researcher", "engineer"):
        return "All parameters are fixed. Reply with a nonempty note."
    proposed = context["binding"].get("planned") or context["proposal"]
    hint = json.dumps(proposed, ensure_ascii=False, sort_keys=True)
    return (_DUTIES[role] + " Candidate: " + hint)[:500]


def stage_fields(role: str, allowed: dict, config: dict) -> dict:
    note = {"note": {"type": "str"}}
    if role in ("lead", "analyst"):
        return note
    if role == "reviewer":
        return {"approve": {"type": "bool"}, **note}
    fields = {}
    for key, spec in allowed.items():
        if key not in config["params"]:
            fields[key] = {"type": type(spec["enum"][0]).__name__, **spec}
    return {**fields, **note}


def stage_binding(config: dict, context: dict, binding: dict, options: dict) -> dict:
    role = context["role"]
    profile_id = config["design"]["roles"][role]
    if not profile_id or profile_id != context["profile_id"]:
        raise ValueError("HANDOFF_MISMATCH")
    if role == "reviewer":
        binding["planned"] = trials.candidate(options, config, context)[1]
    return {
        **binding,
        "version": 2,
        "role": role,
        "profile_id": profile_id,
        "proposal_sha": digest([context.get("proposal"), context.get("stages")]),
        "allowed": stage_fields(role, binding["allowed"], config),
    }


def check_reply(config: dict, context: dict, proposal: dict, options: dict) -> None:
    if not isinstance(proposal, dict):
        raise ValueError("INVALID_PARAMS")
    role = context["role"]
    allowed = context["binding"]["allowed"]
    if not set(proposal) <= set(allowed):
        raise ValueError("INVALID_PARAMS")
    note = proposal.get("note", "")
    keys = set(proposal) - {"note"}
    if not isinstance(note, str) or len(note) > 500:
        raise ValueError("INVALID_NOTE")
    if set(allowed) == {"note"}:
        if keys or not note.strip():
            raise ValueError("INVALID_NOTE")
    elif role == "reviewer":
        if keys != {"approve"} or type(proposal["approve"]) is not bool:
            raise ValueError("INVALID_REVIEW")
    elif keys:
        check_parameters(config, proposal, options, proposal=True)
    else:
        raise ValueError("INVALID_PARAMS")


def candidate(options: dict, config: dict, context: dict, prior_trials: list[dict]) -> dict:
    """Keep the normal seeded defaults and count a repeated proposal only once."""
    params = trials.candidate(options, config, context)[1]
    if any(t["metrics"].get("params") == params for t in prior_trials):
        raise DuplicateCandidate(params)
    return params
