"""Ordered role handoffs for a Studio engine candidate."""

from __future__ import annotations

import copy
from typing import Any

_META_KEYS = frozenset({"note", "approve"})


def stage_roles(config: dict, index: int) -> list[dict[str, str]]:
    """Return the ordered role handoffs for candidate ``index``."""
    settings = config.get("design")
    if not isinstance(settings, dict) or settings.get("mode") in ("batch", "reproduce"):
        return []
    people = settings.get("roles")
    if not isinstance(people, dict):
        return []
    steps = ["lead", "researcher", "engineer", "reviewer"]
    if index > 0:
        steps.insert(0, "analyst")
    return [
        {"role": key, "profile_id": people[key]} for key in steps if people.get(key)
    ]


def merge_stage_proposal(
    proposal: dict[str, Any], role: str, reply: dict[str, Any], *, project: bool = False
) -> dict[str, Any]:
    """Merge one replied stage into the accumulated same-level proposal."""
    merged: dict[str, Any] = (
        copy.deepcopy(proposal) if isinstance(proposal, dict) else {}
    )
    if role not in ("researcher", "engineer") or not isinstance(reply, dict):
        return merged
    # Registered plugin parameters may be named "approve" or "formula".
    if project:
        merged.update({k: copy.deepcopy(v) for k, v in reply.items() if k != "note"})
        return merged
    cleaned = {
        key: copy.deepcopy(value)
        for key, value in reply.items()
        if key not in _META_KEYS
    }
    if not cleaned:
        return merged
    if "formula" in cleaned:
        return {"formula": cleaned["formula"]}
    merged.pop("formula", None)
    merged.update(cleaned)
    return merged


def reviewer_rejected(role: str, reply: dict[str, Any]) -> bool:
    """Return whether a reviewer stage reply rejects the candidate."""
    if role != "reviewer":
        return False
    return not isinstance(reply, dict) or reply.get("approve") is not True
