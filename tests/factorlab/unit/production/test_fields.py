"""Unit tests for L1 column value coercion, types and ranges."""
from __future__ import annotations


import pytest

from factorlab.production.fields import coerce_value, normalize_instant, parse_instant
from factorlab.production.recipe import ColumnSpec


def spec(type_name, *, nullable=True, min_value=None, max_value=None):
    return ColumnSpec(
        name="x", type=type_name, nullable=nullable, semantic=None, unit=None,
        basis=None, min_value=min_value, max_value=max_value,
    )


def test_instant_normalization_is_utc_microseconds():
    assert normalize_instant("2026-01-05T09:31:00+08:00") == "2026-01-05T01:31:00.000000Z"
    assert normalize_instant("2026-01-05T01:31:00Z") == "2026-01-05T01:31:00.000000Z"
    assert normalize_instant("2026-01-05T01:31:00.123456+00:00") == (
        "2026-01-05T01:31:00.123456Z")
    dt = parse_instant("2026-01-05T09:31:00+08:00")
    assert dt.utcoffset().total_seconds() == 0
    assert (dt.hour, dt.minute) == (1, 31)


@pytest.mark.parametrize("value", [
    "2026-01-05", "2026-01-05T01:31:00", "not-a-time", "", 42, None,
])
def test_parse_instant_rejects_naive_or_bad_values(value):
    with pytest.raises(ValueError):
        parse_instant(value)


def test_text_coercion():
    s = spec("text")
    assert coerce_value("abc", s) == (True, "abc", None)
    assert coerce_value("  abc  ", s) == (True, "  abc  ", None)
    assert coerce_value(123, s) == (False, None, "TYPE_ERROR")
    assert coerce_value(None, s) == (True, None, None)
    assert coerce_value("", s) == (True, None, None)
    assert coerce_value("   ", s) == (True, None, None)
    assert coerce_value(None, spec("text", nullable=False)) == (False, None, "NULL_VALUE")


def test_int64_coercion_accepts_strings_and_integral_floats():
    s = spec("int64")
    assert coerce_value(7, s) == (True, 7, None)
    assert coerce_value("42", s) == (True, 42, None)
    assert coerce_value(" -42 ", s) == (True, -42, None)
    assert coerce_value(4.0, s) == (True, 4, None)
    assert coerce_value("4.0", s) == (False, None, "TYPE_ERROR")
    assert coerce_value(4.5, s) == (False, None, "TYPE_ERROR")
    assert coerce_value(True, s) == (False, None, "TYPE_ERROR")
    assert coerce_value("x", s) == (False, None, "TYPE_ERROR")
    assert coerce_value(2 ** 63, s) == (False, None, "RANGE_ERROR")
    assert coerce_value(-(2 ** 63) - 1, s) == (False, None, "RANGE_ERROR")


def test_int64_min_max_inclusive():
    s = spec("int64", min_value=0, max_value=10)
    assert coerce_value(0, s) == (True, 0, None)
    assert coerce_value(10, s) == (True, 10, None)
    assert coerce_value(-1, s) == (False, None, "RANGE_ERROR")
    assert coerce_value(11, s) == (False, None, "RANGE_ERROR")


def test_float64_coercion_and_range():
    s = spec("float64", min_value=0.0, max_value=100.0)
    assert coerce_value("1.5", s) == (True, 1.5, None)
    assert coerce_value(2, s) == (True, 2.0, None)
    assert coerce_value(0, s) == (True, 0.0, None)
    assert coerce_value(100, s) == (True, 100.0, None)
    assert coerce_value(-0.1, s) == (False, None, "RANGE_ERROR")
    assert coerce_value(100.1, s) == (False, None, "RANGE_ERROR")
    assert coerce_value("abc", s) == (False, None, "TYPE_ERROR")
    assert coerce_value(True, s) == (False, None, "TYPE_ERROR")
    assert coerce_value(float("nan"), s) == (False, None, "NON_FINITE")
    assert coerce_value(float("inf"), s) == (False, None, "NON_FINITE")
    assert coerce_value("nan", s) == (False, None, "NON_FINITE")
    assert coerce_value("-inf", s) == (False, None, "NON_FINITE")
    assert coerce_value(None, s) == (True, None, None)
    assert coerce_value(None, spec("float64", nullable=False)) == (False, None, "NULL_VALUE")


def test_instant_coercion_normalizes_and_requires_timezone():
    s = spec("instant")
    assert coerce_value("2026-01-05T09:31:00+08:00", s) == (
        True, "2026-01-05T01:31:00.000000Z", None)
    assert coerce_value("2026-01-05T01:31:00Z", s) == (
        True, "2026-01-05T01:31:00.000000Z", None)
    assert coerce_value("2026-01-05T01:31:00", s) == (False, None, "TYPE_ERROR")
    assert coerce_value("2026-01-05", s) == (False, None, "TYPE_ERROR")
    assert coerce_value(123, s) == (False, None, "TYPE_ERROR")
    assert coerce_value("", s) == (True, None, None)
    assert coerce_value(None, spec("instant", nullable=False)) == (False, None, "NULL_VALUE")


def test_blob_coercion():
    s = spec("blob")
    assert coerce_value(b"abc", s) == (True, b"abc", None)
    assert coerce_value(bytearray(b"ab"), s) == (True, b"ab", None)
    assert coerce_value(memoryview(b"xy"), s) == (True, b"xy", None)
    assert coerce_value("abc", s) == (False, None, "TYPE_ERROR")
    assert coerce_value(None, s) == (True, None, None)


def test_unknown_type_in_spec_is_defensive_error():
    with pytest.raises(ValueError):
        coerce_value(1, spec("decimal"))
