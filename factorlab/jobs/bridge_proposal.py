"""Strictly parse and validate model-proposed FactorLab Studio parameters."""

from __future__ import annotations

import json
import math
import re

_MAX_TEXT_LENGTH = 16384
_MAX_STRING_LENGTH = 200
_MAX_NOTE_LENGTH = 500
_TYPES = frozenset({"int", "float", "bool", "str"})
_NUMERIC_TYPES = frozenset({"int", "float"})
_SPEC_KEYS = frozenset({"type", "min", "max", "enum"})
_DRIVE_PATH = re.compile(r"^[A-Za-z]:[\\/]")

_ERR_ALLOWED = "parse_proposal: invalid allowed"
_ERR_TEXT = "parse_proposal: invalid text"
_ERR_JSON = "parse_proposal: invalid JSON"
_ERR_PROPOSAL = "parse_proposal: invalid proposal"
_ERR_UNKNOWN = "parse_proposal: unknown parameter"
_ERR_VALUE = "parse_proposal: invalid value"


def _is_finite_number(value: object) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


def _enum_item_matches_type(type_name: str, item: object) -> bool:
    if type_name == "int":
        return type(item) is int
    if type_name == "float":
        return _is_finite_number(item)
    if type_name == "bool":
        return type(item) is bool
    return type(item) is str


def _validate_allowed(allowed: object) -> None:
    if not isinstance(allowed, dict) or not allowed:
        raise ValueError(_ERR_ALLOWED)
    for name, spec in allowed.items():
        if type(name) is not str or not name:
            raise ValueError(_ERR_ALLOWED)
        if not isinstance(spec, dict):
            raise ValueError(_ERR_ALLOWED)
        if not set(spec).issubset(_SPEC_KEYS) or "type" not in spec:
            raise ValueError(_ERR_ALLOWED)
        type_name = spec["type"]
        if type(type_name) is not str or type_name not in _TYPES:
            raise ValueError(_ERR_ALLOWED)
        if ("min" in spec or "max" in spec) and type_name not in _NUMERIC_TYPES:
            raise ValueError(_ERR_ALLOWED)
        for key in ("min", "max"):
            if key in spec and not _is_finite_number(spec[key]):
                raise ValueError(_ERR_ALLOWED)
        if "min" in spec and "max" in spec and spec["min"] > spec["max"]:
            raise ValueError(_ERR_ALLOWED)
        if "enum" in spec:
            enum = spec["enum"]
            if not isinstance(enum, list) or not enum:
                raise ValueError(_ERR_ALLOWED)
            for item in enum:
                if not _enum_item_matches_type(type_name, item):
                    raise ValueError(_ERR_ALLOWED)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(_ERR_JSON)
        result[key] = value
    return result


def _reject_constant(_token: str) -> object:
    raise ValueError(_ERR_JSON)


def _is_safe_string(value: str, limit: int) -> bool:
    if len(value) > limit:
        return False
    for char in value:
        code = ord(char)
        if code < 32 or code == 127:
            return False
    if "`" in value:
        return False
    if "file://" in value.lower():
        return False
    if value.startswith(("/", "~/", "\\")):
        return False
    if _DRIVE_PATH.match(value):
        return False
    return True


def _matches_enum(enum: list[object], value: object, type_name: str) -> bool:
    if type_name == "float":
        return any(item == value for item in enum)
    if type_name == "bool":
        return any(type(item) is bool and item == value for item in enum)
    if type_name == "int":
        return any(type(item) is int and item == value for item in enum)
    return any(type(item) is str and item == value for item in enum)


def _check_bounds(value: object, spec: dict[str, object]) -> bool:
    if "min" in spec and value < spec["min"]:
        return False
    if "max" in spec and value > spec["max"]:
        return False
    return True


def _validate_value(value: object, spec: dict[str, object], *, stage_note: bool) -> object:
    type_name = spec["type"]
    if type_name == "int":
        if type(value) is not int or not _check_bounds(value, spec):
            raise ValueError(_ERR_VALUE)
        validated: object = value
    elif type_name == "float":
        if not _is_finite_number(value):
            raise ValueError(_ERR_VALUE)
        try:
            validated = float(value)
        except (OverflowError, ValueError):
            raise ValueError(_ERR_VALUE) from None
        if not _check_bounds(validated, spec):
            raise ValueError(_ERR_VALUE)
    elif type_name == "bool":
        if type(value) is not bool:
            raise ValueError(_ERR_VALUE)
        validated = value
    else:
        limit = _MAX_NOTE_LENGTH if stage_note and "enum" not in spec else _MAX_STRING_LENGTH
        if type(value) is not str or not _is_safe_string(value, limit):
            raise ValueError(_ERR_VALUE)
        validated = value
    if "enum" in spec and not _matches_enum(spec["enum"], validated, type_name):
        raise ValueError(_ERR_VALUE)
    return validated


def parse_proposal(text: str, allowed: dict, *, stage: bool = False) -> dict:
    """Parse strict JSON model output into validated candidate parameters."""
    _validate_allowed(allowed)
    if not isinstance(text, str) or len(text) > _MAX_TEXT_LENGTH or not text.strip():
        raise ValueError(_ERR_TEXT)
    try:
        data = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (ValueError, RecursionError):
        raise ValueError(_ERR_JSON) from None
    if not isinstance(data, dict) or not data:
        raise ValueError(_ERR_PROPOSAL)
    result: dict[str, object] = {}
    for key, value in data.items():
        if key not in allowed:
            raise ValueError(_ERR_UNKNOWN)
        result[key] = _validate_value(value, allowed[key], stage_note=stage and key == "note")
    return result
