"""Pure validation rules for FL Studio job configuration."""

from __future__ import annotations

import json
import math
import re
from typing import Any

_ALLOWED_KEYS = frozenset(
    {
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
        "design",
    }
)
_REQUIRED_KEYS = frozenset(
    {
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
    }
)
_LAYERS = frozenset({"L2", "L3", "L4"})
_DATASETS = frozenset({"demo", "project"})
_MAX_TEXT_LENGTH = 200
_DESIGN_REQUIRED = frozenset(
    {"version", "mode", "hypothesis", "formula", "roles", "max_calls"}
)
_DESIGN_OPTIONAL = frozenset(
    {
        "service_pins",
        "role_limits",
        "parent",
        "template_id",
        "inputs_sha",
        "exclude_sha",
    }
)
_DESIGN_MODES = frozenset({"batch", "explore", "formula", "improve", "reproduce"})
_ROLE_KEYS = frozenset({"lead", "researcher", "engineer", "reviewer", "analyst"})
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class DuplicateCandidate(ValueError):
    """A valid proposal already tried, retained for attempt accounting."""

    def __init__(self, params: dict) -> None:
        super().__init__("DUPLICATE_CANDIDATE")
        self.params = params


class StudioRuleError(ValueError):
    """Stable validation error; str(exc) is a stable error code."""


def _fail() -> StudioRuleError:
    return StudioRuleError("INVALID_CONFIG")


def _has_control_char(value: str) -> bool:
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def _validate_name(value: object) -> str:
    if not isinstance(value, str):
        raise _fail()
    if not value.strip() or len(value) > _MAX_TEXT_LENGTH or _has_control_char(value):
        raise _fail()
    return value


def _validate_layer(value: object) -> str:
    if not isinstance(value, str) or value not in _LAYERS:
        raise _fail()
    return value


def _validate_dataset(value: object) -> str:
    if not isinstance(value, str) or value not in _DATASETS:
        raise _fail()
    return value


def _validate_int(value: object, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _fail()
    if minimum is not None and value < minimum:
        raise _fail()
    return value


def _validate_min_delta(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _fail()
    try:
        delta = float(value)
    except (OverflowError, ValueError):
        raise _fail() from None
    if not math.isfinite(delta) or delta < 0:
        raise _fail()
    return delta


def _validate_profile_id(value: object) -> str:
    if not isinstance(value, str):
        raise _fail()
    if (
        len(value) > _MAX_TEXT_LENGTH
        or value != value.strip()
        or _has_control_char(value)
    ):
        raise _fail()
    return value


def _validate_params(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _fail()
    try:
        encoded = json.dumps(value, allow_nan=False, sort_keys=True)
        decoded = json.loads(encoded)
    except (TypeError, ValueError, OverflowError):
        raise _fail() from None
    if not isinstance(decoded, dict):
        raise _fail()
    return decoded


def _validate_roles(value: object) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != _ROLE_KEYS:
        raise _fail()
    return {role: _validate_profile_id(value[role]) for role in sorted(_ROLE_KEYS)}


def _validate_parent(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != {"run_id", "index"}:
        raise _fail()
    run_id = value["run_id"]
    if (
        not isinstance(run_id, str)
        or not run_id
        or len(run_id) > _MAX_TEXT_LENGTH
        or _has_control_char(run_id)
        or any(char.isspace() for char in run_id)
    ):
        raise _fail()
    return {
        "run_id": run_id,
        "index": _validate_int(value["index"], minimum=0),
    }


def _validate_inputs_sha(value: object) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise _fail()
    return value


def role_limits(value: object) -> dict[str, int]:
    if not isinstance(value, dict) or not set(value) <= _ROLE_KEYS:
        raise _fail()
    result = {k: _validate_int(v, minimum=0) for k, v in value.items()}
    if any(v > 10000 for v in result.values()):
        raise _fail()
    return result


def _validate_design(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _fail()
    keys = set(value)
    if not _DESIGN_REQUIRED <= keys or not keys <= _DESIGN_REQUIRED | _DESIGN_OPTIONAL:
        raise _fail()
    version = _validate_int(value["version"])
    if version != 2:
        raise _fail()
    mode = value["mode"]
    if not isinstance(mode, str) or mode not in _DESIGN_MODES:
        raise _fail()
    hypothesis = value["hypothesis"]
    formula = value["formula"]
    if not isinstance(hypothesis, str) or not isinstance(formula, str):
        raise _fail()
    result: dict[str, Any] = {
        "version": version,
        "mode": mode,
        "hypothesis": hypothesis,
        "formula": formula,
        "roles": _validate_roles(value["roles"]),
        "max_calls": _validate_int(value["max_calls"], minimum=0),
    }
    if "service_pins" in value:
        pins = value["service_pins"]
        if not isinstance(pins, dict) or not set(pins) <= set(result["roles"].values()):
            raise _fail()
        result["service_pins"] = {k: _validate_inputs_sha(v) for k, v in pins.items()}
    if "role_limits" in value:
        result["role_limits"] = role_limits(value["role_limits"])
    if "parent" in value:
        result["parent"] = _validate_parent(value["parent"])
    if "template_id" in value:
        result["template_id"] = _validate_profile_id(value["template_id"])
    if "exclude_sha" in value:
        if mode != "improve" or "parent" not in value:
            raise _fail()
        result["exclude_sha"] = _validate_inputs_sha(value["exclude_sha"])
    if "inputs_sha" in value:
        result["inputs_sha"] = _validate_inputs_sha(value["inputs_sha"])
    return result


def validate_config(config: object) -> dict[str, Any]:
    """Validate a studio job config and return a normalized deep copy."""
    if not isinstance(config, dict):
        raise _fail()
    keys = set(config)
    if not _REQUIRED_KEYS <= keys or not keys <= _ALLOWED_KEYS:
        raise _fail()

    validated = {
        "name": _validate_name(config["name"]),
        "layer": _validate_layer(config["layer"]),
        "dataset": _validate_dataset(config["dataset"]),
        "generations": _validate_int(config["generations"], minimum=1),
        "iterations": _validate_int(config["iterations"], minimum=1),
        "candidates": _validate_int(config["candidates"], minimum=1),
        "patience": _validate_int(config["patience"], minimum=0),
        "min_delta": _validate_min_delta(config["min_delta"]),
        "budget": _validate_int(config["budget"], minimum=1),
        "seed": _validate_int(config["seed"]),
        "profile_id": _validate_profile_id(config.get("profile_id", "")),
        "params": _validate_params(config.get("params", {})),
    }
    if "design" in config:
        validated["design"] = _validate_design(config["design"])
    return validated
