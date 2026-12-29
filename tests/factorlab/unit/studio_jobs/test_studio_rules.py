"""Unit tests for pure FL Studio jobs config validation."""

from __future__ import annotations

import copy
import json
import math
from typing import Any

import pytest

from factorlab.jobs.studio_rules import StudioRuleError, validate_config

REQUIRED_KEYS = (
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
)
ALL_KEYS = set(REQUIRED_KEYS) | {"profile_id", "params"}
INT_FIELDS = ("generations", "iterations", "candidates", "patience", "budget", "seed")


def valid_config() -> dict[str, Any]:
    return {
        "name": "demo-job",
        "layer": "L2",
        "dataset": "demo",
        "generations": 3,
        "iterations": 5,
        "candidates": 4,
        "patience": 0,
        "min_delta": 0.01,
        "budget": 10,
        "seed": -7,
        "profile_id": "external-profile-1",
        "params": {"alpha": 0.5, "nested": {"items": [1, 2, 3]}, "flag": True},
    }


def assert_invalid(config: object) -> StudioRuleError:
    with pytest.raises(StudioRuleError) as excinfo:
        validate_config(config)
    exc = excinfo.value
    assert isinstance(exc, ValueError)
    assert str(exc) == "INVALID_CONFIG"
    return exc


def test_valid_full_config_returns_new_normalized_dict() -> None:
    config = valid_config()
    result = validate_config(config)

    assert result is not config
    assert set(result) == ALL_KEYS
    assert result["name"] == "demo-job"
    assert result["layer"] == "L2"
    assert result["dataset"] == "demo"
    assert result["generations"] == 3
    assert result["iterations"] == 5
    assert result["candidates"] == 4
    assert result["patience"] == 0
    assert result["min_delta"] == pytest.approx(0.01)
    assert isinstance(result["min_delta"], float)
    assert result["budget"] == 10
    assert result["seed"] == -7
    assert result["profile_id"] == "external-profile-1"
    assert result["params"] == config["params"]
    assert json.dumps(result, allow_nan=False) == json.dumps(result, allow_nan=False)


def test_defaults_applied_for_optional_keys() -> None:
    config = {
        key: value
        for key, value in valid_config().items()
        if key not in {"profile_id", "params"}
    }
    result = validate_config(config)

    assert result["profile_id"] == ""
    assert result["params"] == {}
    assert set(result) == ALL_KEYS
    assert "profile_id" not in config
    assert "params" not in config


@pytest.mark.parametrize("missing", REQUIRED_KEYS)
def test_missing_required_key_rejected(missing: str) -> None:
    config = valid_config()
    del config[missing]
    assert_invalid(config)


@pytest.mark.parametrize("unknown", ["extra", "Name", "profile", "timeout", ""])
def test_unknown_key_rejected(unknown: str) -> None:
    config = valid_config()
    config[unknown] = "x"
    assert_invalid(config)


@pytest.mark.parametrize("config", [None, [], "config", 3, ("name",), True])
def test_config_must_be_dict(config: object) -> None:
    assert_invalid(config)


@pytest.mark.parametrize("layer", ["L1", "L5", "l2", "", "L2 ", None, 2])
def test_bad_layer_rejected(layer: object) -> None:
    config = valid_config()
    config["layer"] = layer
    assert_invalid(config)


@pytest.mark.parametrize("layer", ["L2", "L3", "L4"])
def test_valid_layers_accepted(layer: str) -> None:
    config = valid_config()
    config["layer"] = layer
    assert validate_config(config)["layer"] == layer


@pytest.mark.parametrize("dataset", ["DEMO", "sp500 ", "", "nasdaq", "sp500x", None, 1])
def test_bad_dataset_rejected(dataset: object) -> None:
    config = valid_config()
    config["dataset"] = dataset
    assert_invalid(config)


@pytest.mark.parametrize("dataset", ["demo", "project"])
def test_valid_datasets_accepted(dataset: str) -> None:
    config = valid_config()
    config["dataset"] = dataset
    assert validate_config(config)["dataset"] == dataset


@pytest.mark.parametrize("field", INT_FIELDS)
@pytest.mark.parametrize("value", [True, False])
def test_bool_rejected_for_int_fields(field: str, value: bool) -> None:
    config = valid_config()
    config[field] = value
    assert_invalid(config)


@pytest.mark.parametrize("value", [True, False])
def test_bool_rejected_for_min_delta(value: bool) -> None:
    config = valid_config()
    config["min_delta"] = value
    assert_invalid(config)


@pytest.mark.parametrize("field", INT_FIELDS)
def test_float_rejected_for_int_fields(field: str) -> None:
    config = valid_config()
    config[field] = 1.0
    assert_invalid(config)


@pytest.mark.parametrize("field", ["generations", "iterations", "candidates", "budget"])
@pytest.mark.parametrize("value", [0, -1, -100])
def test_positive_int_fields_out_of_range_rejected(field: str, value: int) -> None:
    config = valid_config()
    config[field] = value
    assert_invalid(config)


def test_patience_negative_rejected_and_zero_accepted() -> None:
    config = valid_config()
    config["patience"] = -1
    assert_invalid(config)

    config["patience"] = 0
    assert validate_config(config)["patience"] == 0


def test_seed_accepts_negative_zero_and_positive() -> None:
    for seed in (-100, 0, 123456):
        config = valid_config()
        config["seed"] = seed
        assert validate_config(config)["seed"] == seed


@pytest.mark.parametrize("value", [-1, -0.001, -1.5, -math.inf])
def test_negative_or_nonfinite_min_delta_rejected(value: float) -> None:
    config = valid_config()
    config["min_delta"] = value
    assert_invalid(config)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_nan_or_inf_min_delta_rejected(value: float) -> None:
    config = valid_config()
    config["min_delta"] = value
    assert_invalid(config)


@pytest.mark.parametrize("value", [0, 3, 2.5, 0.0])
def test_min_delta_numeric_accepted_and_normalized_to_float(value: int | float) -> None:
    config = valid_config()
    config["min_delta"] = value
    result = validate_config(config)
    assert result["min_delta"] == pytest.approx(float(value))
    assert isinstance(result["min_delta"], float)
    assert not isinstance(result["min_delta"], bool)


@pytest.mark.parametrize("minimum", [None, "1", [], {}, object()])
def test_min_delta_non_numeric_rejected(minimum: object) -> None:
    config = valid_config()
    config["min_delta"] = minimum
    assert_invalid(config)


@pytest.mark.parametrize("name", [None, 1, 1.5, [], {}, b"job"])
def test_name_non_str_rejected(name: object) -> None:
    config = valid_config()
    config["name"] = name
    assert_invalid(config)


@pytest.mark.parametrize("name", ["", " ", "   ", "\t\n"])
def test_name_empty_or_whitespace_rejected(name: str) -> None:
    config = valid_config()
    config["name"] = name
    assert_invalid(config)


@pytest.mark.parametrize(
    "name", ["a\x00b", "line\nbreak", "tab\there", "delete\x7f", "\x1f"]
)
def test_name_control_chars_rejected(name: str) -> None:
    config = valid_config()
    config["name"] = name
    assert_invalid(config)


def test_name_length_boundary() -> None:
    config = valid_config()
    config["name"] = "a" * 200
    assert validate_config(config)["name"] == "a" * 200

    config["name"] = "a" * 201
    assert_invalid(config)


def test_name_returned_unchanged_without_stripping() -> None:
    config = valid_config()
    config["name"] = "  padded name  "
    result = validate_config(config)
    assert result["name"] == "  padded name  "


@pytest.mark.parametrize("profile_id", [None, 0, [], {}])
def test_profile_id_non_str_rejected(profile_id: object) -> None:
    config = valid_config()
    config["profile_id"] = profile_id
    assert_invalid(config)


@pytest.mark.parametrize("profile_id", [" lead", "trail ", " both ", " ", "\t"])
def test_profile_id_surrounding_whitespace_rejected(profile_id: str) -> None:
    config = valid_config()
    config["profile_id"] = profile_id
    assert_invalid(config)


@pytest.mark.parametrize("profile_id", ["bad\x00id", "bad\nid", "bad\x7fid", "\x01"])
def test_profile_id_control_chars_rejected(profile_id: str) -> None:
    config = valid_config()
    config["profile_id"] = profile_id
    assert_invalid(config)


def test_profile_id_length_boundary_and_non_empty_valid() -> None:
    config = valid_config()
    config["profile_id"] = "p" * 200
    assert validate_config(config)["profile_id"] == "p" * 200

    config["profile_id"] = "p" * 201
    assert_invalid(config)

    config["profile_id"] = "model profile A"
    assert validate_config(config)["profile_id"] == "model profile A"

    config["profile_id"] = ""
    assert validate_config(config)["profile_id"] == ""


@pytest.mark.parametrize("params", [None, [], "x", 1, ["a"], ("a", 1), True])
def test_params_non_dict_rejected(params: object) -> None:
    config = valid_config()
    config["params"] = params
    assert_invalid(config)


@pytest.mark.parametrize(
    "params",
    [
        {"bad": {1, 2}},
        {"bad": object()},
        {"nested": {"bad": {1}}},
        {"nested": [1, {"bad": frozenset({1})}]},
        {"bad": b"bytes"},
        {"bad": complex(1, 2)},
    ],
)
def test_params_unserializable_rejected(params: dict[str, Any]) -> None:
    config = valid_config()
    config["params"] = params
    assert_invalid(config)


@pytest.mark.parametrize(
    "params",
    [
        {"x": math.nan},
        {"x": math.inf},
        {"x": -math.inf},
        {"nested": {"x": math.nan}},
        {"nested": [1, 2, {"x": math.inf}]},
        {"nested": [[math.nan]]},
    ],
)
def test_params_nan_or_inf_nested_rejected(params: dict[str, Any]) -> None:
    config = valid_config()
    config["params"] = params
    assert_invalid(config)


def test_params_valid_json_values_accepted() -> None:
    config = valid_config()
    config["params"] = {
        "none": None,
        "bool": False,
        "int": 3,
        "float": 1.25,
        "str": "text",
        "list": [1, "two", None],
        "dict": {"k": {"deeper": [True]}},
    }
    result = validate_config(config)
    assert result["params"] == config["params"]
    assert json.dumps(result["params"], allow_nan=False, sort_keys=True) == json.dumps(
        config["params"], allow_nan=False, sort_keys=True
    )


def test_input_config_not_mutated() -> None:
    config = valid_config()
    config["min_delta"] = 2
    snapshot = copy.deepcopy(config)

    result = validate_config(config)

    assert config == snapshot
    assert isinstance(config["min_delta"], int)
    assert result is not config
    assert result["min_delta"] == 2.0


def test_input_not_mutated_when_defaults_are_filled() -> None:
    config = {
        key: value
        for key, value in valid_config().items()
        if key not in {"profile_id", "params"}
    }
    snapshot = copy.deepcopy(config)

    result = validate_config(config)

    assert config == snapshot
    assert set(config) == set(REQUIRED_KEYS)
    assert result["profile_id"] == ""
    assert result["params"] == {}


def test_params_deep_copied_from_input_and_result() -> None:
    config = valid_config()
    original_params = {"nested": {"values": [1, 2, 3]}, "meta": {"label": "x"}}
    config["params"] = original_params

    result = validate_config(config)
    assert result["params"] is not original_params
    assert result["params"]["nested"] is not original_params["nested"]

    original_params["nested"]["values"].append(4)
    original_params["meta"]["label"] = "changed"
    assert result["params"] == {"nested": {"values": [1, 2, 3]}, "meta": {"label": "x"}}

    result["params"]["nested"]["values"].append(99)
    result["params"]["meta"]["label"] = "mutated"
    assert original_params == {
        "nested": {"values": [1, 2, 3, 4]},
        "meta": {"label": "changed"},
    }


def test_output_keys_exact_and_json_serializable() -> None:
    config = valid_config()
    result = validate_config(config)

    assert type(result) is dict
    assert set(result.keys()) == ALL_KEYS
    assert len(result) == 12
    for key in REQUIRED_KEYS:
        assert key in result
    assert isinstance(result["generations"], int) and not isinstance(
        result["generations"], bool
    )
    assert isinstance(result["iterations"], int)
    assert isinstance(result["candidates"], int)
    assert isinstance(result["patience"], int)
    assert isinstance(result["budget"], int)
    assert isinstance(result["seed"], int)
    assert isinstance(result["profile_id"], str)
    assert isinstance(result["params"], dict)
    encoded = json.dumps(result, allow_nan=False)
    assert json.loads(encoded) == {
        **result,
        "min_delta": result["min_delta"],
    }


def test_valid_minimal_and_boundary_configs() -> None:
    base = {
        key: value
        for key, value in valid_config().items()
        if key not in {"profile_id", "params"}
    }
    base.update(
        {
            "generations": 1,
            "iterations": 1,
            "candidates": 1,
            "patience": 0,
            "min_delta": 0,
            "budget": 1,
            "seed": 0,
            "layer": "L4",
            "dataset": "project",
        }
    )
    result = validate_config(base)
    assert result["generations"] == 1
    assert result["iterations"] == 1
    assert result["candidates"] == 1
    assert result["patience"] == 0
    assert result["min_delta"] == 0.0
    assert result["budget"] == 1
    assert result["seed"] == 0
    assert result["layer"] == "L4"
    assert result["dataset"] == "project"


def test_validation_is_pure_and_repeatable() -> None:
    config = valid_config()
    snapshot = copy.deepcopy(config)
    first = validate_config(config)
    second = validate_config(config)
    assert first == second
    assert config == snapshot
    first["params"]["nested"]["items"].append(999)
    assert validate_config(config) == second
