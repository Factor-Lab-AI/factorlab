"""Unit tests for the stage_roles handoff ordering pure function."""

from __future__ import annotations

import copy

import pytest

from factorlab.jobs.stage_roles import stage_roles

FULL_ROLES = {
    "lead": "lead-profile",
    "researcher": "researcher-profile",
    "engineer": "engineer-profile",
    "reviewer": "reviewer-profile",
    "analyst": "analyst-profile",
}
ORDERED_ROLES = ["analyst", "lead", "researcher", "engineer", "reviewer"]


def _make_config(roles: dict[str, str] | None = None) -> dict:
    if roles is None:
        roles = dict(FULL_ROLES)
    return {
        "design": {
            "version": 2,
            "mode": "research",
            "hypothesis": "synthetic hypothesis",
            "formula": "synthetic formula",
            "roles": roles,
            "max_calls": 4,
        }
    }


def _expected(roles: list[str]) -> list[dict[str, str]]:
    return [{"role": role, "profile_id": FULL_ROLES[role]} for role in roles]


def test_index_zero_skips_analyst():
    assert stage_roles(_make_config(), 0) == _expected(
        ["lead", "researcher", "engineer", "reviewer"]
    )


@pytest.mark.parametrize("index", [1, 2, 5])
def test_index_at_least_one_puts_analyst_first(index: int):
    assert stage_roles(_make_config(), index) == _expected(ORDERED_ROLES)


@pytest.mark.parametrize("role", ORDERED_ROLES)
def test_empty_role_is_omitted(role: str):
    roles = dict(FULL_ROLES)
    roles[role] = ""
    expected = _expected([name for name in ORDERED_ROLES if name != role])
    assert stage_roles(_make_config(roles), 1) == expected


def test_manual_profile_id_is_preserved_verbatim():
    roles = {name: "manual" for name in FULL_ROLES}
    result = stage_roles(_make_config(roles), 1)
    assert result == [
        {"role": role, "profile_id": "manual"} for role in ORDERED_ROLES
    ]


def test_all_empty_roles_returns_empty_list():
    empty_roles = {name: "" for name in FULL_ROLES}
    assert stage_roles(_make_config(empty_roles), 0) == []
    assert stage_roles(_make_config(empty_roles), 1) == []


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"design": None},
        {"design": {}},
        {"design": {"version": 2, "mode": "research"}},
        {"design": {"roles": {}}},
        {"design": {"roles": None}},
        {"other": "value"},
    ],
)
def test_missing_or_empty_design_roles_returns_empty_list(config: dict):
    assert stage_roles(config, 1) == []


def test_missing_role_keys_are_skipped():
    config = _make_config({"lead": "lead-profile", "engineer": "manual"})
    assert stage_roles(config, 1) == [
        {"role": "lead", "profile_id": "lead-profile"},
        {"role": "engineer", "profile_id": "manual"},
    ]


@pytest.mark.parametrize(
    ("index", "expected_roles"),
    [
        (-1, ["lead", "researcher", "engineer", "reviewer"]),
        (0, ["lead", "researcher", "engineer", "reviewer"]),
        (1, ORDERED_ROLES),
        (5, ORDERED_ROLES),
    ],
)
def test_boundary_indices_follow_index_ge_one_rule(
    index: int, expected_roles: list[str]
):
    result = stage_roles(_make_config(), index)
    assert [item["role"] for item in result] == expected_roles
    assert [item["profile_id"] for item in result] == [
        FULL_ROLES[role] for role in expected_roles
    ]


def test_input_and_previous_results_are_isolated():
    config = _make_config()
    snapshot = copy.deepcopy(config)

    first = stage_roles(config, 1)
    assert config == snapshot

    first[0]["profile_id"] = "changed"
    first.clear()
    assert config == snapshot

    second = stage_roles(config, 1)
    third = stage_roles(config, 1)
    assert second == third == _expected(ORDERED_ROLES)
    assert second is not third
    for left, right in zip(second, third):
        assert left is not right


def test_result_items_have_exactly_role_and_profile_id_keys():
    result = stage_roles(_make_config(), 1)
    assert len(result) == len(ORDERED_ROLES)
    for item in result:
        assert set(item) == {"role", "profile_id"}
        assert isinstance(item["role"], str)
        assert isinstance(item["profile_id"], str)
