"""Unit tests for parse_proposal in the Studio model handoff bridge."""

from __future__ import annotations

import copy
import json

import pytest

from factorlab.jobs.bridge_proposal import parse_proposal

ALLOWED = {
    "lookback": {"type": "int", "min": 2, "max": 60},
    "threshold": {"type": "float", "min": 0.0, "max": 1.0},
    "enabled": {"type": "bool"},
    "mode": {"type": "str", "enum": ["fast", "slow"]},
    "note": {"type": "str"},
}


def test_valid_mixed_proposal_returns_plain_dict():
    raw = json.dumps(
        {
            "lookback": 10,
            "threshold": 0.25,
            "enabled": True,
            "mode": "fast",
        }
    )
    result = parse_proposal(raw, ALLOWED)
    assert type(result) is dict
    assert result == {
        "lookback": 10,
        "threshold": 0.25,
        "enabled": True,
        "mode": "fast",
    }
    assert type(result["lookback"]) is int
    assert type(result["threshold"]) is float
    assert type(result["enabled"]) is bool
    assert type(result["mode"]) is str


def test_float_spec_accepts_integer_and_returns_float():
    result = parse_proposal('{"threshold": 1}', ALLOWED)
    assert result == {"threshold": 1.0}
    assert type(result["threshold"]) is float


def test_subset_of_allowed_keys_is_valid():
    assert parse_proposal('{"enabled": false}', ALLOWED) == {"enabled": False}


def test_enum_value_accepted():
    assert parse_proposal('{"mode": "slow"}', ALLOWED) == {"mode": "slow"}


def test_float_enum_matches_numerically_after_normalization():
    allowed = {"ratio": {"type": "float", "enum": [0.5, 1]}}
    assert parse_proposal('{"ratio": 1.0}', allowed) == {"ratio": 1.0}
    assert parse_proposal('{"ratio": 0.5}', allowed) == {"ratio": 0.5}


def test_bounds_are_inclusive():
    allowed = {
        "lookback": {"type": "int", "min": 2, "max": 60},
        "threshold": {"type": "float", "min": 0.0, "max": 1.0},
    }
    assert parse_proposal('{"lookback": 2, "threshold": 0.0}', allowed) == {
        "lookback": 2,
        "threshold": 0.0,
    }
    assert parse_proposal('{"lookback": 60, "threshold": 1.0}', allowed) == {
        "lookback": 60,
        "threshold": 1.0,
    }


def test_single_sided_bounds():
    allowed = {"n": {"type": "int", "min": 0}, "x": {"type": "float", "max": 5}}
    assert parse_proposal('{"n": 1000, "x": -1000.5}', allowed) == {
        "n": 1000,
        "x": -1000.5,
    }


def test_allowed_is_not_mutated_and_result_is_independent():
    allowed = copy.deepcopy(ALLOWED)
    raw = '{"lookback": 5, "threshold": 0.5, "mode": "fast"}'
    result = parse_proposal(raw, allowed)
    assert allowed == ALLOWED
    result["lookback"] = 999
    result["extra"] = "x"
    assert allowed == ALLOWED
    assert result is not allowed

    first = parse_proposal(raw, allowed)
    second = parse_proposal(raw, allowed)
    assert first == second == {"lookback": 5, "threshold": 0.5, "mode": "fast"}
    assert first is not second


@pytest.mark.parametrize(
    "text",
    [None, 123, 1.5, b'{"enabled": true}', ["{}"], {"enabled": True}, object()],
)
def test_rejects_non_string_text(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


@pytest.mark.parametrize("text", ["", " ", "\n\t  ", "   \r\n "])
def test_rejects_empty_or_whitespace_text(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "not json",
        "{'enabled': true}",
        '{"enabled": True}',
        '{"enabled": False}',
        '{"enabled": None}',
        '{"enabled": true,}',
        '// comment\n{"enabled": true}',
    ],
)
def test_rejects_invalid_json(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


@pytest.mark.parametrize(
    "text",
    ["[]", "[1, 2]", "1", "-1.5", '"text"', "true", "false", "null", "{}", "  { }  "],
)
def test_rejects_non_object_or_empty_object_top_level(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


@pytest.mark.parametrize(
    "text",
    [
        '```json\n{"enabled": true}\n```',
        '```\n{"enabled": true}\n```',
        '{"enabled": true} trailing prose',
        'leading prose {"enabled": true}',
        'Here is the proposal:\n{"enabled": true}',
    ],
)
def test_rejects_markdown_fences_and_prose(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


@pytest.mark.parametrize(
    "text",
    [
        '{"enabled": true, "enabled": false}',
        '{"lookback": 5, "lookback": 6}',
        '{"mode": "fast", "mode": "slow"}',
    ],
)
def test_rejects_duplicate_keys(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


def test_rejects_duplicate_keys_at_nested_level():
    allowed = {"nested": {"type": "int"}}
    with pytest.raises(ValueError):
        parse_proposal('{"nested": {"a": 1, "a": 2}}', allowed)


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_rejects_non_standard_json_constants(literal):
    with pytest.raises(ValueError):
        parse_proposal('{"threshold": ' + literal + "}", ALLOWED)


def test_rejects_float_overflow_to_infinity():
    allowed = {"x": {"type": "float"}}
    with pytest.raises(ValueError):
        parse_proposal('{"x": 1e999}', allowed)


def test_rejects_deeply_nested_json_without_recursion_error():
    text = "[" * 6000 + "]" * 6000
    assert len(text) <= 16384
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


def test_text_length_limit_uses_raw_length():
    base = '{"enabled": true}'
    at_limit = base + " " * (16384 - len(base))
    assert len(at_limit) == 16384
    assert parse_proposal(at_limit, ALLOWED) == {"enabled": True}

    over_limit = base + " " * (16384 - len(base) + 1)
    with pytest.raises(ValueError):
        parse_proposal(over_limit, ALLOWED)


def test_rejects_unknown_parameter():
    with pytest.raises(ValueError):
        parse_proposal('{"unknown_param": 1}', ALLOWED)


@pytest.mark.parametrize(
    "text",
    [
        '{"lookback": true}',
        '{"lookback": false}',
        '{"lookback": 3.0}',
        '{"lookback": 3.5}',
        '{"lookback": "5"}',
        '{"lookback": null}',
        '{"lookback": [5]}',
        '{"lookback": {"v": 5}}',
    ],
)
def test_rejects_non_int_for_int_spec(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


@pytest.mark.parametrize(
    "text",
    [
        '{"threshold": true}',
        '{"threshold": false}',
        '{"threshold": "0.5"}',
        '{"threshold": null}',
        '{"threshold": []}',
    ],
)
def test_rejects_non_number_or_bool_for_float_spec(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


@pytest.mark.parametrize(
    "text",
    [
        '{"enabled": 0}',
        '{"enabled": 1}',
        '{"enabled": "true"}',
        '{"enabled": null}',
    ],
)
def test_rejects_non_bool_for_bool_spec(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


@pytest.mark.parametrize(
    "text",
    [
        '{"note": 1}',
        '{"note": true}',
        '{"note": null}',
        '{"note": ["a"]}',
    ],
)
def test_rejects_non_string_for_str_spec(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


@pytest.mark.parametrize(
    "text",
    [
        '{"lookback": 1}',
        '{"lookback": 61}',
        '{"threshold": -0.01}',
        '{"threshold": 1.01}',
    ],
)
def test_rejects_out_of_bounds(text):
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


def test_rejects_out_of_bounds_on_single_sided_specs():
    allowed = {"n": {"type": "int", "min": 0}, "x": {"type": "float", "max": 5}}
    with pytest.raises(ValueError):
        parse_proposal('{"n": -1}', allowed)
    with pytest.raises(ValueError):
        parse_proposal('{"x": 5.0001}', allowed)


def test_rejects_enum_mismatch():
    with pytest.raises(ValueError):
        parse_proposal('{"mode": "medium"}', ALLOWED)
    with pytest.raises(ValueError):
        parse_proposal('{"mode": "FAST"}', ALLOWED)
    with pytest.raises(ValueError):
        parse_proposal('{"mode": 1}', ALLOWED)


@pytest.mark.parametrize(
    ("allowed", "text"),
    [
        ({"flag": {"type": "int", "enum": [0, 1]}}, '{"flag": true}'),
        ({"flag": {"type": "int", "enum": [0, 1]}}, '{"flag": false}'),
        ({"flag": {"type": "int", "enum": [0, 1]}}, '{"flag": 1.0}'),
        ({"flag": {"type": "bool", "enum": [True]}}, '{"flag": 1}'),
        ({"flag": {"type": "bool", "enum": [True]}}, '{"flag": 0}'),
        ({"ratio": {"type": "float", "enum": [0, 1]}}, '{"ratio": true}'),
        ({"ratio": {"type": "float", "enum": [0, 1]}}, '{"ratio": 2}'),
        ({"name": {"type": "str", "enum": ["fast"]}}, '{"name": true}'),
    ],
)
def test_rejects_enum_bool_int_confusion(allowed, text):
    with pytest.raises(ValueError):
        parse_proposal(text, allowed)


@pytest.mark.parametrize(
    "value",
    [
        "line\nbreak",
        "tab\tchar",
        "null\x00char",
        "del\x7fchar",
        "carriage\rreturn",
        "a" * 201,
        "back`tick",
        "`",
        "file://x",
        "FILE://x",
        "/etc/passwd",
        "~/a",
        "C:\\a",
        "C:/a",
        "c:/a",
        "\\\\server\\share",
    ],
)
def test_rejects_unsafe_string_values(value):
    text = json.dumps({"note": value})
    with pytest.raises(ValueError):
        parse_proposal(text, ALLOWED)


def test_accepts_safe_string_boundaries():
    boundary = "a" * 200
    assert parse_proposal(json.dumps({"note": boundary}), ALLOWED) == {"note": boundary}
    assert parse_proposal('{"note": ""}', ALLOWED) == {"note": ""}
    assert parse_proposal(json.dumps({"note": "plain value 123"}), ALLOWED) == {
        "note": "plain value 123"
    }


@pytest.mark.parametrize(
    "bad_allowed",
    [
        {},
        None,
        [],
        "lookback",
        {"lookback": {"min": 1}},
        {"lookback": {"type": "integer"}},
        {"lookback": {"type": "int", "min": 10, "max": 5}},
        {"lookback": {"type": "int", "min": "1"}},
        {"lookback": {"type": "int", "min": True}},
        {"lookback": {"type": "float", "max": float("nan")}},
        {"lookback": {"type": "float", "max": float("inf")}},
        {"enabled": {"type": "bool", "min": False}},
        {"note": {"type": "str", "max": 3}},
        {"mode": {"type": "str", "enum": []}},
        {"mode": {"type": "str", "enum": "fast"}},
        {"mode": {"type": "str", "enum": ["fast", 1]}},
        {"lookback": {"type": "int", "enum": [1, True]}},
        {"lookback": {"type": "int", "enum": ["1"]}},
        {"ratio": {"type": "float", "enum": [float("nan")]}},
        {"flag": {"type": "bool", "enum": [1]}},
        {"lookback": {"type": "int", "default": 5}},
        {"lookback": {"type": "int", "extra": None}},
        {"lookback": "int"},
        {1: {"type": "int"}},
        {"": {"type": "int"}},
    ],
)
def test_rejects_malformed_allowed(bad_allowed):
    with pytest.raises(ValueError):
        parse_proposal('{"lookback": 5}', bad_allowed)


def test_error_message_hides_unknown_parameter_name():
    raw = json.dumps({"SECRET_PARAM_NAME_5f2a": "SECRET_VALUE_8d1c"})
    with pytest.raises(ValueError) as excinfo:
        parse_proposal(raw, ALLOWED)
    message = str(excinfo.value)
    assert message.startswith("parse_proposal:")
    assert "SECRET_PARAM_NAME_5f2a" not in message
    assert "SECRET_VALUE_8d1c" not in message


def test_error_message_hides_raw_invalid_json_text():
    raw = '{"note": "SECRET_RAW_TEXT_3e7b'
    with pytest.raises(ValueError) as excinfo:
        parse_proposal(raw, ALLOWED)
    message = str(excinfo.value)
    assert message.startswith("parse_proposal:")
    assert "SECRET_RAW_TEXT_3e7b" not in message


def test_error_message_hides_duplicate_key_names():
    raw = '{"SECRET_DUP_KEY_1": 1, "SECRET_DUP_KEY_1": 2}'
    with pytest.raises(ValueError) as excinfo:
        parse_proposal(raw, ALLOWED)
    message = str(excinfo.value)
    assert message.startswith("parse_proposal:")
    assert "SECRET_DUP_KEY_1" not in message


def test_error_message_hides_malformed_allowed_details():
    allowed = {"SECRET_ALLOWED_NAME": {"type": "SECRET_BAD_TYPE"}}
    with pytest.raises(ValueError) as excinfo:
        parse_proposal('{"SECRET_ALLOWED_NAME": 1}', allowed)
    message = str(excinfo.value)
    assert message.startswith("parse_proposal:")
    assert "SECRET_ALLOWED_NAME" not in message
    assert "SECRET_BAD_TYPE" not in message


def test_error_message_hides_invalid_string_value():
    value = "SECRET_INVALID_VALUE_" + "x" * 190
    with pytest.raises(ValueError) as excinfo:
        parse_proposal(json.dumps({"note": value}), ALLOWED)
    message = str(excinfo.value)
    assert message.startswith("parse_proposal:")
    assert "SECRET_INVALID_VALUE" not in message


def test_json_parse_errors_do_not_chain_raw_exception():
    with pytest.raises(ValueError) as excinfo:
        parse_proposal("{invalid SECRET_JSON_SENTINEL", ALLOWED)
    assert excinfo.value.__cause__ is None
    assert "SECRET_JSON_SENTINEL" not in str(excinfo.value)
