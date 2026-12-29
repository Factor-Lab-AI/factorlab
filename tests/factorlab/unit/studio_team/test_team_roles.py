"""Unit tests for Studio role dictionary helpers."""

from __future__ import annotations

import copy

import pytest

from factorlab.jobs.team_roles import ROLE_KEYS, default_roles, normalize_roles

ROLE_KEYS_EXPECTED = ("lead", "researcher", "engineer", "reviewer", "analyst")
INVALID_MSG = "INVALID_ROLES"


def _roles_with(**overrides: object) -> dict[str, object]:
    roles: dict[str, object] = {key: "" for key in ROLE_KEYS_EXPECTED}
    roles.update(overrides)
    return roles


def _assert_invalid(roles: object, label: str = "") -> None:
    prefix = f"{label}: " if label else ""
    try:
        result = normalize_roles(roles)
    except ValueError as exc:
        assert str(exc) == INVALID_MSG, f"{prefix}unexpected error message {str(exc)!r}"
        return
    except Exception as exc:
        raise AssertionError(
            f"{prefix}expected ValueError({INVALID_MSG!r}), got {type(exc).__name__}: {exc}"
        ) from exc
    raise AssertionError(f"{prefix}expected ValueError({INVALID_MSG!r}), got result {result!r}")


def test_role_keys_exact_content_and_order() -> None:
    assert isinstance(ROLE_KEYS, tuple)
    assert ROLE_KEYS == ROLE_KEYS_EXPECTED
    assert all(isinstance(key, str) for key in ROLE_KEYS)


def test_default_roles_returns_all_empty_roles_in_order() -> None:
    expected = {key: "" for key in ROLE_KEYS_EXPECTED}
    roles = default_roles()
    assert isinstance(roles, dict)
    assert roles == expected
    assert tuple(roles) == ROLE_KEYS_EXPECTED


def test_default_roles_returns_independent_dict_each_call() -> None:
    expected = {key: "" for key in ROLE_KEYS_EXPECTED}
    first = default_roles()
    first["lead"] = "changed"
    second = default_roles()
    assert first is not second
    assert second == expected
    assert default_roles() == expected
    third = default_roles()
    assert third is not second
    assert third == expected


def test_normalize_accepts_all_empty_strings() -> None:
    roles = {key: "" for key in ROLE_KEYS_EXPECTED}
    result = normalize_roles(roles)
    assert result == roles
    assert tuple(result) == ROLE_KEYS_EXPECTED
    assert result is not roles


def test_normalize_accepts_all_manual() -> None:
    roles = {key: "manual" for key in ROLE_KEYS_EXPECTED}
    assert normalize_roles(roles) == roles


def test_normalize_accepts_profile_ids() -> None:
    roles = {
        "lead": "profile-lead-01",
        "researcher": "profile.researcher.v2",
        "engineer": "eng_42",
        "reviewer": "rev:nightly",
        "analyst": "analyst_7",
    }
    assert tuple(roles) == ROLE_KEYS_EXPECTED
    result = normalize_roles(roles)
    assert result == roles
    assert tuple(result) == ROLE_KEYS_EXPECTED


def test_normalize_accepts_mixed_valid_values() -> None:
    roles = {
        "lead": "",
        "researcher": "manual",
        "engineer": "profile-eng-1",
        "reviewer": "研究员-α",
        "analyst": "analyst.v3",
    }
    assert normalize_roles(roles) == roles


def test_normalize_accepts_unicode_names() -> None:
    roles = _roles_with(
        lead="负责人",
        researcher="量化研究员",
        engineer="工程师-β",
        reviewer="数据 审核员",
        analyst="分析师α",
    )
    assert normalize_roles(roles) == roles


def test_normalize_accepts_values_at_max_length() -> None:
    boundary = "manual" + "a" * (200 - len("manual"))
    assert len(boundary) == 200
    for value in (boundary, "a" * 200, "研" * 200):
        roles = _roles_with(lead=value)
        result = normalize_roles(roles)
        assert result == roles
        assert result.get("lead") == value


def test_normalize_preserves_key_order_and_does_not_mutate_input() -> None:
    roles = {key: f"profile-{key}" for key in reversed(ROLE_KEYS_EXPECTED)}
    snapshot = copy.deepcopy(roles)
    original_order = list(roles)
    result = normalize_roles(roles)
    assert result == roles
    assert result is not roles
    assert tuple(result) == ROLE_KEYS_EXPECTED
    assert list(roles) == original_order
    assert roles == snapshot
    result["lead"] = "changed"
    assert result.get("lead") == "changed"
    assert roles.get("lead") == "profile-lead"
    assert roles == snapshot


def test_rejects_invalid_roles() -> None:
    invalid_inputs: list[tuple[str, object]] = []
    for key in ROLE_KEYS_EXPECTED:
        missing = {role: "" for role in ROLE_KEYS_EXPECTED if role != key}
        invalid_inputs.append((f"missing:{key}", missing))
    invalid_inputs.extend(
        [
            ("empty", {}),
            ("extra-key", _roles_with(extra="")),
            ("extra-key-with-value", _roles_with(lead="x", manager="")),
            ("none", None),
            ("list", []),
            ("tuple", ()),
            ("str", "roles"),
            ("int", 1),
            ("bool", True),
            ("non-str-int", _roles_with(lead=1)),
            ("non-str-none", _roles_with(lead=None)),
            ("non-str-bool", _roles_with(lead=True)),
            ("non-str-list", _roles_with(lead=["manual"])),
            ("non-str-dict", _roles_with(lead={"id": "x"})),
            ("leading-space", _roles_with(lead=" lead")),
            ("trailing-space", _roles_with(lead="lead ")),
            ("tab", _roles_with(lead="\t")),
            ("newline", _roles_with(lead="\n")),
            ("control-nul", _roles_with(lead="a\x00b")),
            ("control-del", _roles_with(lead="a\x7fb")),
            ("control-unit-separator", _roles_with(lead="\x1f")),
            ("too-long", _roles_with(lead="a" * 201)),
        ]
    )
    for label, invalid in invalid_inputs:
        _assert_invalid(invalid, label)


@pytest.mark.parametrize("missing_key", ROLE_KEYS_EXPECTED)
def test_rejects_each_missing_role_key(missing_key: str) -> None:
    roles = {key: "manual" for key in ROLE_KEYS_EXPECTED if key != missing_key}
    _assert_invalid(roles, f"missing:{missing_key}")


def test_rejects_empty_roles_dict() -> None:
    _assert_invalid({}, "empty")


def test_rejects_extra_role_key() -> None:
    _assert_invalid(_roles_with(extra=""), "extra")


@pytest.mark.parametrize(
    "roles",
    [None, [], (), "roles", 1, True],
    ids=["none", "list", "tuple", "str", "int", "bool"],
)
def test_rejects_non_dict_roles(roles: object) -> None:
    _assert_invalid(roles)


@pytest.mark.parametrize(
    "value",
    [1, None, True, ["manual"], {"id": "profile"}],
    ids=["int", "none", "bool", "list", "dict"],
)
def test_rejects_non_string_role_value(value: object) -> None:
    _assert_invalid(_roles_with(lead=value))


@pytest.mark.parametrize(
    "value",
    [" lead", "x ", "\t", "\n", "  ", "lead\t", "\tlead"],
    ids=[
        "leading-space",
        "trailing-space",
        "tab",
        "newline",
        "spaces",
        "trailing-tab",
        "leading-tab",
    ],
)
def test_rejects_leading_or_trailing_whitespace(value: str) -> None:
    _assert_invalid(_roles_with(lead=value))


@pytest.mark.parametrize(
    "value",
    ["\n", "a\x00b", "a\x7fb", "\x1f", "a\rb", "a\x1fb", "\x7f"],
    ids=[
        "newline",
        "nul",
        "del",
        "unit-separator",
        "carriage-return",
        "embedded-unit-separator",
        "bare-del",
    ],
)
def test_rejects_control_characters(value: str) -> None:
    _assert_invalid(_roles_with(lead=value))


@pytest.mark.parametrize(
    "value",
    ["a" * 201, "manual" + "a" * 195, "研" * 201],
    ids=["ascii-201", "manual-prefixed-201", "unicode-201"],
)
def test_rejects_values_longer_than_200(value: str) -> None:
    assert len(value) == 201
    _assert_invalid(_roles_with(lead=value))


@pytest.mark.parametrize("role_key", ROLE_KEYS_EXPECTED)
def test_rejects_invalid_value_on_each_role_key(role_key: str) -> None:
    _assert_invalid(_roles_with(**{role_key: " bad"}), f"{role_key}:whitespace")
    _assert_invalid(_roles_with(**{role_key: 1}), f"{role_key}:non-str")
    _assert_invalid(_roles_with(**{role_key: "a" * 201}), f"{role_key}:too-long")
