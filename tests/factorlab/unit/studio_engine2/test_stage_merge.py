"""Unit tests for stage proposal merging and reviewer rejection semantics."""

from __future__ import annotations

import copy

from factorlab.jobs.stage_roles import merge_stage_proposal, reviewer_rejected


def test_merge_formula_and_params_switch() -> None:
    old_params = {"factor": "MOM_20", "horizon": 2}
    merged = merge_stage_proposal(old_params, "engineer", {"formula": "rank(B07)-rank(B05)"})
    assert merged == {"formula": "rank(B07)-rank(B05)"}
    assert old_params == {"factor": "MOM_20", "horizon": 2}

    old_formula = {"formula": "rank(B07)-rank(B05)"}
    merged = merge_stage_proposal(old_formula, "researcher", {"factor_id": "B05"})
    assert merged == {"factor_id": "B05"}
    assert old_formula == {"formula": "rank(B07)-rank(B05)"}

    switched = merge_stage_proposal(
        {"factor": "MOM_20", "horizon": 2},
        "engineer",
        {"horizon": 3, "note": "keep note out"},
    )
    assert switched == {"factor": "MOM_20", "horizon": 3}


def test_merge_note_only_does_not_clear_existing_formula() -> None:
    old = {"formula": "rank(B07)-rank(B05)"}
    merged = merge_stage_proposal(old, "engineer", {"note": "just a note"})
    assert merged == {"formula": "rank(B07)-rank(B05)"}
    assert merged is not old


def test_merge_strips_note_and_approve_and_copies_nested_values() -> None:
    proposal = {"factor": "MOM_20", "horizon": 1}
    reply = {
        "horizon": 4,
        "note": "secret note",
        "approve": True,
        "features": ["b", "a"],
    }
    merged = merge_stage_proposal(proposal, "researcher", reply)
    assert merged == {
        "factor": "MOM_20",
        "horizon": 4,
        "features": ["b", "a"],
    }
    assert "note" not in merged and "approve" not in merged
    merged["features"].append("mutated")
    assert reply["features"] == ["b", "a"]
    assert proposal == {"factor": "MOM_20", "horizon": 1}


def test_merge_formula_reply_drops_other_reply_keys() -> None:
    merged = merge_stage_proposal(
        {"factor": "MOM_20"},
        "researcher",
        {"formula": "where_low(B05,0.3,B07)", "factor": "ignored", "note": "n"},
    )
    assert merged == {"formula": "where_low(B05,0.3,B07)"}


def test_merge_empty_formula_value_still_clears_parameters() -> None:
    merged = merge_stage_proposal({"factor": "MOM_20"}, "engineer", {"formula": ""})
    assert merged == {"formula": ""}


def test_merge_non_proposing_roles_contribute_nothing() -> None:
    original = {"factor": "MOM_20", "horizon": 2}
    for role, reply in (
        ("lead", {"note": "goal", "factor": "ignored"}),
        ("analyst", {"note": "review"}),
        ("reviewer", {"approve": True, "note": "ok", "horizon": 99}),
    ):
        merged = merge_stage_proposal(original, role, reply)
        assert merged == original
        assert merged is not original
    assert original == {"factor": "MOM_20", "horizon": 2}


def test_merge_does_not_mutate_and_accepts_non_dict_reply() -> None:
    original = {"factor": "MOM_20"}
    snapshot = copy.deepcopy(original)
    for reply in (None, [], "text", 3):
        merged = merge_stage_proposal(original, "engineer", reply)  # type: ignore[arg-type]
        assert merged == snapshot
    assert original == snapshot


def test_merge_sequence_formula_then_params_then_formula() -> None:
    proposal: dict = {}
    proposal = merge_stage_proposal(proposal, "lead", {"note": "start"})
    assert proposal == {}
    proposal = merge_stage_proposal(
        proposal, "researcher", {"factor": "MOM_20", "horizon": 2, "note": "r"}
    )
    assert proposal == {"factor": "MOM_20", "horizon": 2}
    proposal = merge_stage_proposal(
        proposal, "engineer", {"formula": "rank(B07)-rank(B05)", "note": "e"}
    )
    assert proposal == {"formula": "rank(B07)-rank(B05)"}
    proposal = merge_stage_proposal(
        proposal, "researcher", {"factor_id": "B05", "note": "back"}
    )
    assert proposal == {"factor_id": "B05"}


def test_reviewer_rejected_strict_approval() -> None:
    assert reviewer_rejected("reviewer", {"approve": False}) is True
    assert reviewer_rejected("reviewer", {"approve": False, "note": "no"}) is True
    assert reviewer_rejected("reviewer", {}) is True
    assert reviewer_rejected("reviewer", {"note": "missing approve"}) is True
    assert reviewer_rejected("reviewer", {"approve": "yes"}) is True
    assert reviewer_rejected("reviewer", {"approve": 1}) is True
    assert reviewer_rejected("reviewer", {"approve": True}) is False
    assert reviewer_rejected("reviewer", {"approve": True, "note": "ok"}) is False


def test_reviewer_rejected_ignores_other_roles() -> None:
    for role in ("lead", "researcher", "engineer", "analyst", ""):
        assert reviewer_rejected(role, {"approve": False}) is False
        assert reviewer_rejected(role, {"note": "x"}) is False
    assert reviewer_rejected("reviewer", ["not", "dict"]) is True  # type: ignore[arg-type]
