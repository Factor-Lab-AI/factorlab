"""Strict recipe, source and scope validation for make_data."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import runpy

import pytest

from factorlab.api import DailyData
from factorlab.production.authoring import make_data

_DEMO = None


def demo() -> DailyData:
    global _DEMO
    if _DEMO is None:
        path = Path(__file__).resolve().parents[2] / "demo/production/prices.py"
        _DEMO = runpy.run_path(str(path))["build"]()
    return _DEMO


def code(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc).split(":", 1)[0]
    return None


def call(**overrides):
    params = {
        "source": "sample", "files": {}, "base": demo(), "recipe": {},
        "name": "prices_copy", "version": "1.0",
    }
    params.update(overrides)
    return make_data(
        params["source"], params["files"], params["base"], params["recipe"],
        params["name"], params["version"],
    )


@pytest.mark.parametrize("recipe", [None, [], "days=3", 3])
def test_recipe_must_be_mapping(recipe):
    assert code(lambda: call(recipe=recipe)) == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize("recipe", [
    {"unknown": 1}, {"days": 3, "extra": True}, {1: 2}, {"source": "sample"},
])
def test_unknown_or_non_string_recipe_keys_rejected(recipe):
    assert code(lambda: call(recipe=recipe)) == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize("field", ["days", "append_days", "delay_minutes"])
@pytest.mark.parametrize("value", [True, False, 1.0, "1"])
def test_booleans_and_non_integers_rejected_as_counts(field, value):
    recipe = {field: value}
    source = "current" if field == "append_days" else "sample"
    assert code(lambda: call(source=source, recipe=recipe)) == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize("recipe", [
    {"days": 0}, {"days": -1}, {"days": 3651},
    {"append_days": 0}, {"append_days": 366}, {"append_days": -2},
    {"delay_minutes": -1}, {"delay_minutes": 1441},
])
def test_numeric_bounds_enforced(recipe):
    source = "current" if "append_days" in recipe else "sample"
    assert code(lambda: call(source=source, recipe=recipe)) == "PRODUCTION_INPUT_INVALID"


def test_numeric_boundaries_accepted():
    small = call(recipe={"days": 1, "symbols": ["A"], "delay_minutes": 0})
    assert isinstance(small, DailyData)
    assert len(small.sessions) == 1 and len(small.bars) == 1
    long = call(recipe={"days": 3650, "symbols": ["A"]})
    assert isinstance(long, DailyData)
    assert len(long.sessions) == 3650 and len(long.bars) == 3650
    max_delay = call(recipe={"days": 1, "symbols": ["A"], "delay_minutes": 1440})
    assert isinstance(max_delay, DailyData)
    assert max_delay.bars[0]["available_at"] > max_delay.bars[0]["bar_end"]
    appended = call(source="current", recipe={"append_days": 365})
    assert isinstance(appended, DailyData)
    assert len(appended.sessions) == 60 + 365


@pytest.mark.parametrize("symbols", [
    [], "ABCD", {"A": 1}, [1], ["A", "A"], ["A"] * 33,
    ["A B"], [" A"], ["A\tB"], ["A\nB"], ["A\x00B"], [""], [123], None,
])
def test_bad_symbols_rejected(symbols):
    assert code(lambda: call(recipe={"symbols": symbols})) == "PRODUCTION_INPUT_INVALID"


def test_symbols_are_sorted_and_distinct_with_leading_zero_text():
    data = call(recipe={"days": 1, "symbols": ["002", "001"]})
    assert isinstance(data, DailyData)
    assert [row["sid"] for row in data.membership] == ["001", "002"]
    assert [row["sid"] for row in data.bars] == ["001", "002"]
    assert data.bars[0]["sid"] == "001" and data.bars[0]["open"] == 30.0


@pytest.mark.parametrize("start", [
    "", "20250106", "2025-1-6", "2025-13-01", "2025-02-30", "2025-01-06T00:00:00Z",
    "2025/01/06", 20250106, None, True,
])
def test_bad_start_dates_rejected(start):
    assert code(lambda: call(recipe={"start": start})) == "PRODUCTION_INPUT_INVALID"


def test_start_accepts_weekdays_and_steps_over_weekend():
    data = call(recipe={"start": "2025-02-01", "days": 3})
    assert isinstance(data, DailyData)
    assert [row["bar_end"][:10] for row in data.sessions] == [
        "2025-02-03", "2025-02-04", "2025-02-05",
    ]


@pytest.mark.parametrize("rename", [
    "bad", [], {"": "sid"}, {"ticker": ""}, {"ticker": 1}, {1: "sid"},
    {"ticker": "not_a_column"},
])
def test_bad_rename_rejected(rename):
    assert code(lambda: call(source="csv", files={}, recipe={"rename": rename})) == (
        "PRODUCTION_INPUT_INVALID"
    )


@pytest.mark.parametrize("recipe,source", [
    ({"days": 10}, "current"),
    ({"days": 10}, "csv"),
    ({"symbols": ["A"]}, "current"),
    ({"symbols": ["A"]}, "csv"),
    ({"start": "2025-01-06"}, "current"),
    ({"start": "2025-01-06"}, "csv"),
    ({"append_days": 5}, "sample"),
    ({"append_days": 5}, "example"),
    ({"append_days": 5}, "csv"),
    ({"rename": {"ticker": "sid"}}, "sample"),
    ({"rename": {"ticker": "sid"}}, "example"),
    ({"rename": {"ticker": "sid"}}, "current"),
])
def test_action_source_conflicts_rejected(recipe, source):
    assert code(lambda: call(source=source, recipe=recipe)) == "PRODUCTION_UNSUPPORTED"


def test_days_and_append_days_together_are_contradictory():
    assert code(lambda: call(source="current", recipe={"days": 10, "append_days": 5})) == (
        "PRODUCTION_INPUT_INVALID"
    )
    assert code(lambda: call(source="sample", recipe={"days": 10, "append_days": 5})) == (
        "PRODUCTION_INPUT_INVALID"
    )


@pytest.mark.parametrize("rebuild", [1, 0, "true", None, []])
def test_rebuild_must_be_bool(rebuild):
    assert code(lambda: call(recipe={"rebuild": rebuild})) == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize("name,version", [
    ("", "1.0"), ("  ", "1.0"), ("bad/name", "1.0"), ("../x", "1.0"),
    ("prices", ""), ("prices", "bad version"), ("prices", "1/0"),
    ("prices\x00x", "1.0"), (None, "1.0"), ("prices", 1),
])
def test_invalid_name_or_version_rejected(name, version):
    assert code(lambda: call(name=name, version=version)) == "PRODUCTION_INPUT_INVALID"


def test_valid_names_and_versions_accepted():
    data = call(name="sample_daily.v2", version="2026.12-r1")
    assert isinstance(data, DailyData)
    assert data.name == "sample_daily.v2" and data.version == "2026.12-r1"


@pytest.mark.parametrize("source", ["", "local", "api", None, 1])
def test_unknown_sources_rejected(source):
    assert code(lambda: call(source=source)) == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize("source", ["sample", "example"])
def test_fabricated_sources_require_syn_market(source):
    base = demo()
    non_syn = replace(base, domain={**base.domain, "market": "US"})
    assert code(lambda: call(source=source, base=non_syn)) == "PRODUCTION_SCOPE"


def test_append_requires_syn_market_but_delay_allows_trusted_non_syn_snapshot():
    base = demo()
    non_syn = replace(base, domain={**base.domain, "market": "US"})
    assert code(lambda: call(source="current", base=non_syn, recipe={"append_days": 2})) == (
        "PRODUCTION_SCOPE"
    )
    delayed = call(source="current", base=non_syn, recipe={"delay_minutes": 3})
    assert isinstance(delayed, DailyData)
    assert delayed.domain["market"] == "US"


def test_base_must_be_dailydata_with_valid_metadata():
    assert code(lambda: call(base=None)) == "PRODUCTION_INPUT_INVALID"
    base = demo()
    assert code(lambda: call(base=replace(base, domain={"market": "SYN"}))) == (
        "PRODUCTION_INPUT_INVALID"
    )
    assert code(lambda: call(base=replace(base, currency="usd"))) == (
        "PRODUCTION_INPUT_INVALID"
    )
    assert code(lambda: call(base=replace(base, domain={**base.domain, "timezone": "Bad/Zone"}))) == (
        "PRODUCTION_INPUT_INVALID"
    )


def test_files_must_be_empty_mapping_for_non_csv_sources():
    assert code(lambda: call(files=None)) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: call(files={"x": ""})) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: call(source="example", files={"bars.csv": "x"})) == (
        "PRODUCTION_INPUT_INVALID"
    )


def test_csv_requires_required_tables():
    assert code(lambda: call(source="csv", files={})) == "PRODUCTION_FILES_REQUIRED"
    assert code(lambda: call(source="csv", files={"sessions.csv": "x"})) == (
        "PRODUCTION_FILES_REQUIRED"
    )
    assert code(lambda: call(source="csv", files={"bars.csv": "x"})) == (
        "PRODUCTION_FILES_REQUIRED"
    )


def test_csv_rename_bad_shapes_but_missing_files_still_files_required():
    assert code(lambda: call(source="csv", files={"bad.txt": "x"})) == (
        "PRODUCTION_INPUT_INVALID"
    )
    assert code(lambda: call(source="csv", files={"../bars.csv": "x"})) == (
        "PRODUCTION_INPUT_INVALID"
    )


def test_rebuild_and_delay_combine_but_unknown_key_not_ignored():
    data = call(source="current", recipe={"delay_minutes": 3, "rebuild": True})
    assert isinstance(data, DailyData)
    assert all(row["available_at"] != row["bar_end"] for row in data.bars)
    assert code(lambda: call(source="current", recipe={"delay_minutes": 3, "x": 1})) == (
        "PRODUCTION_INPUT_INVALID"
    )
