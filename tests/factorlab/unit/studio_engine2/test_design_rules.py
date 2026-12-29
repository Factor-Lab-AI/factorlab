"""Unit tests for Studio v2 design validation in studio_rules."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from factorlab.jobs.studio_rules import StudioRuleError, validate_config

BASE_KEYS = {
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
HEX64 = "0123456789abcdef" * 4


def v1_config() -> dict[str, Any]:
    return {
        "name": "v1-job",
        "layer": "L2",
        "dataset": "demo",
        "generations": 1,
        "iterations": 1,
        "candidates": 1,
        "patience": 0,
        "min_delta": 0.0,
        "budget": 1,
        "seed": 7,
        "profile_id": "",
        "params": {},
    }


def roles(**overrides: str) -> dict[str, str]:
    value = {
        "lead": "",
        "researcher": "",
        "engineer": "",
        "reviewer": "",
        "analyst": "",
    }
    value.update(overrides)
    return value


def design(**overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "version": 2,
        "mode": "explore",
        "hypothesis": "动量延续",
        "formula": "",
        "roles": roles(),
        "max_calls": 0,
    }
    value.update(overrides)
    return value


def v2_config(design_value: dict[str, Any] | None = None) -> dict[str, Any]:
    config = v1_config()
    config["design"] = design() if design_value is None else design_value
    return config


def validate_ok(config: object) -> dict[str, Any]:
    """Return validation result or an error marker so missing support fails assertions."""
    try:
        return validate_config(config)
    except StudioRuleError as exc:
        return {"_error": str(exc)}


def assert_invalid(config: object) -> None:
    with pytest.raises(StudioRuleError) as excinfo:
        validate_config(config)
    assert isinstance(excinfo.value, ValueError)
    assert str(excinfo.value) == "INVALID_CONFIG"


def test_v2_design_valid_full_and_optional() -> None:
    bad = v1_config()
    bad["profile_id"] = "old-profile"
    bad["design"] = design()
    copy.deepcopy(bad)
    result = validate_ok(bad)
    assert "_error" not in result, result
    assert result["profile_id"] == "old-profile"
    assert set(result) == BASE_KEYS | {"design"}

    full_design = design(
        mode="improve",
        hypothesis="动量延续",
        formula="rank(B07)-rank(B05)",
        roles=roles(
            lead="manual",
            researcher="profile-r",
            engineer="profile-e",
            reviewer="manual",
            analyst="profile-a",
        ),
        max_calls=17,
        parent={"run_id": "run-abc", "index": 0},
        template_id="tpl-1",
        inputs_sha=HEX64,
    )
    config = v2_config(full_design)
    snapshot = copy.deepcopy(config)
    validated = validate_ok(config)
    assert "_error" not in validated, validated
    assert validated["design"] == full_design
    assert validated["design"]["roles"] == full_design["roles"]
    assert validated["design"]["roles"] is not config["design"]["roles"]
    assert validated["design"]["parent"] is not config["design"]["parent"]
    assert config == snapshot
    assert json.loads(json.dumps(validated, allow_nan=False)) == validated

    optional = design()
    minimal = validate_ok(v2_config(optional))
    assert "_error" not in minimal, minimal
    assert set(minimal["design"]) == {
        "version",
        "mode",
        "hypothesis",
        "formula",
        "roles",
        "max_calls",
    }


@pytest.mark.parametrize("mode", ["batch", "explore", "formula", "improve", "reproduce"])
def test_v2_all_modes_accepted(mode: str) -> None:
    result = validate_ok(v2_config(design(mode=mode)))
    assert "_error" not in result, result
    assert result["design"]["mode"] == mode


def test_v1_config_without_design_keeps_exact_shape() -> None:
    config = v1_config()
    del config["profile_id"]
    del config["params"]
    result = validate_config(config)
    assert set(result) == BASE_KEYS
    assert "design" not in result
    assert result["profile_id"] == ""
    assert result["params"] == {}


def test_design_must_be_dict() -> None:
    for bad in (None, [], "design", 2, True):
        config = v1_config()
        config["design"] = bad
        assert_invalid(config)


@pytest.mark.parametrize(
    "missing",
    ["version", "mode", "hypothesis", "formula", "roles", "max_calls"],
)
def test_design_missing_required_keys(missing: str) -> None:
    value = design()
    del value[missing]
    assert_invalid(v2_config(value))


@pytest.mark.parametrize("extra", ["extra", "Version", "", "profile_id"])
def test_design_unknown_key_rejected(extra: str) -> None:
    value = design()
    value[extra] = "x"
    assert_invalid(v2_config(value))


@pytest.mark.parametrize("version", [1, 3, 0, True, False, 2.0, "2", None])
def test_design_version_must_be_strict_int_2(version: object) -> None:
    assert_invalid(v2_config(design(version=version)))


@pytest.mark.parametrize(
    "mode", ["", "batch ", "BATCH", "search", None, 2, True, ["explore"]]
)
def test_design_mode_rejected(mode: object) -> None:
    assert_invalid(v2_config(design(mode=mode)))


@pytest.mark.parametrize("field", ["hypothesis", "formula"])
@pytest.mark.parametrize("value", [None, 0, 1.5, True, [], {}])
def test_design_text_fields_must_be_str(field: str, value: object) -> None:
    assert_invalid(v2_config(design(**{field: value})))


def test_design_text_fields_allow_empty_and_unicode() -> None:
    result = validate_ok(v2_config(design(hypothesis="", formula="")))
    assert "_error" not in result, result
    assert result["design"]["hypothesis"] == ""
    assert result["design"]["formula"] == ""


@pytest.mark.parametrize("bad_roles", [None, [], "roles", 1, True])
def test_roles_must_be_dict(bad_roles: object) -> None:
    assert_invalid(v2_config(design(roles=bad_roles)))


def test_roles_exact_keys_required() -> None:
    for role in ("lead", "researcher", "engineer", "reviewer", "analyst"):
        value = roles()
        del value[role]
        assert_invalid(v2_config(design(roles=value)))
    value = roles()
    value["extra"] = "x"
    assert_invalid(v2_config(design(roles=value)))


@pytest.mark.parametrize("role", ["lead", "researcher", "engineer", "reviewer", "analyst"])
@pytest.mark.parametrize("value", [None, 1, True, [], {}])
def test_role_value_must_be_str(role: str, value: object) -> None:
    assert_invalid(v2_config(design(roles=roles(**{role: value}))))


@pytest.mark.parametrize(
    "value",
    [" padded", "trail ", "both ", "\t", "bad\nid", "bad\x00id", "x" * 201],
)
def test_role_value_rejects_bad_text(value: str) -> None:
    assert_invalid(v2_config(design(roles=roles(lead=value))))


def test_role_values_allow_empty_manual_and_profile_id() -> None:
    for value in ("", "manual", "profile-a", "p" * 200):
        result = validate_ok(v2_config(design(roles=roles(engineer=value))))
        assert "_error" not in result, result
        assert result["design"]["roles"]["engineer"] == value


@pytest.mark.parametrize("value", [True, False, 1.0, "3", None, -1])
def test_max_calls_strict_non_negative_int(value: object) -> None:
    assert_invalid(v2_config(design(max_calls=value)))


def test_max_calls_zero_and_positive_accepted() -> None:
    for value in (0, 1, 25):
        result = validate_ok(v2_config(design(max_calls=value)))
        assert "_error" not in result, result
        assert result["design"]["max_calls"] == value
        assert type(result["design"]["max_calls"]) is int


@pytest.mark.parametrize("value", [None, [], "parent", 1, True])
def test_parent_must_be_dict(value: object) -> None:
    assert_invalid(v2_config(design(parent=value)))


@pytest.mark.parametrize("key", ["run_id", "index"])
def test_parent_exact_keys(key: str) -> None:
    parent = {"run_id": "r1", "index": 0}
    del parent[key]
    assert_invalid(v2_config(design(parent=parent)))
    assert_invalid(v2_config(design(parent={**parent, "extra": 1})))


@pytest.mark.parametrize("run_id", [None, 1, "", " ", "run id", "x" * 201, "bad\nid"])
def test_parent_run_id_rejected(run_id: object) -> None:
    assert_invalid(v2_config(design(parent={"run_id": run_id, "index": 0})))


@pytest.mark.parametrize("index", [True, False, 0.0, "0", None, -1])
def test_parent_index_rejected(index: object) -> None:
    assert_invalid(v2_config(design(parent={"run_id": "r1", "index": index})))


def test_parent_valid_boundaries() -> None:
    for index in (0, 1, 99):
        result = validate_ok(
            v2_config(design(parent={"run_id": "run-1", "index": index}))
        )
        assert "_error" not in result, result
        assert result["design"]["parent"] == {"run_id": "run-1", "index": index}


@pytest.mark.parametrize("value", [None, 1, True, [], " padded", "bad\nid", "x" * 201])
def test_template_id_rejected(value: object) -> None:
    assert_invalid(v2_config(design(template_id=value)))


def test_template_id_valid_values() -> None:
    for value in ("", "tpl-1", "a" * 200):
        result = validate_ok(v2_config(design(template_id=value)))
        assert "_error" not in result, result
        assert result["design"]["template_id"] == value


def test_inputs_sha_requires_64_lowercase_hex() -> None:
    result = validate_ok(v2_config(design(inputs_sha=HEX64)))
    assert "_error" not in result, result
    assert result["design"]["inputs_sha"] == HEX64
    for bad in (
        HEX64.upper(),
        "a" * 63,
        "a" * 65,
        "g" * 64,
        "",
        None,
        1,
        True,
        " " + HEX64,
        HEX64[:63] + "\n",
    ):
        assert_invalid(v2_config(design(inputs_sha=bad)))


def test_inputs_sha_optional_when_absent() -> None:
    result = validate_ok(v2_config(design()))
    assert "_error" not in result, result
    assert "inputs_sha" not in result["design"]


def test_design_output_is_pure_and_repeatable() -> None:
    config = v2_config(design(roles=roles(lead="manual"), parent={"run_id": "r", "index": 1}))
    snapshot = copy.deepcopy(config)
    first = validate_ok(config)
    second = validate_ok(config)
    assert "_error" not in first, first
    assert first == second
    assert config == snapshot
    first["design"]["roles"]["lead"] = "changed"
    first["design"]["parent"]["index"] = 9
    assert validate_config(config) == second


def test_legacy_exclusion_requires_an_improvement_with_a_parent():
    parent = {"run_id": "earlier", "index": 0}
    for fields in ({"mode": "improve"}, {"parent": parent}):
        with pytest.raises(StudioRuleError):
            validate_config(v2_config(design(exclude_sha=HEX64, **fields)))
    original = design(mode="improve", parent=parent, exclude_sha=HEX64)
    assert validate_config(v2_config(original))["design"] == original
