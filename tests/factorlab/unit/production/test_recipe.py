"""Unit tests for L1 recipe loading, validation and normalization."""
from __future__ import annotations

import tomllib

import pytest

from factorlab.production.errors import ProductionError
from factorlab.production.recipe import load_recipe

DOCUMENTED_TOML = """
[product]
name = "us_equity_daily"
version = "2026.12-r1"
start = "2016-01-01"
end_excl = "2026-01-01"
timezone = "America/New_York"
calendar = "XNYS"
refresh = "session_close+4h"
revision_lookback_sessions = 10
quality_policy = "daily_v1"

[[tables]]
name = "bars"
source = "prices_snapshot"
frequency = "1d"
key = ["sid", "bar_end", "available_at"]
columns = ["sid", "bar_end", "available_at", "close", "volume"]
mapping = { close = "close_unadjusted", volume = "volume_raw" }

[[tables]]
name = "reports"
source = "filings_snapshot"
frequency = "event"
key = ["issuer_id", "period_end", "available_at"]
columns = ["issuer_id", "period_end", "available_at", "net_profit"]
"""


def _table(recipe, name):
    return next(t for t in recipe.tables if t.name == name)


def _columns(table):
    return {c.name: c for c in table.columns}


def _base(**product):
    value = {
        "product": {
            "name": "demo",
            "version": "v1",
            "start": "2026-01-05",
            "end_excl": "2026-01-06",
            "timezone": "America/New_York",
            "calendar": "XNYS",
        },
        "tables": [
            {
                "name": "bars",
                "source": "prices",
                "frequency": "1d",
                "key": ["sid", "bar_end", "available_at"],
                "columns": ["sid", "bar_end", "available_at", "close"],
            }
        ],
    }
    value["product"].update(product)
    return value


def test_documented_toml_loads_and_normalizes():
    recipe = load_recipe(DOCUMENTED_TOML)
    assert recipe.product.name == "us_equity_daily"
    assert recipe.product.version == "2026.12-r1"
    assert recipe.product.timezone == "America/New_York"
    assert recipe.product.calendar == "XNYS"
    assert recipe.product.refresh == "session_close+4h"
    assert recipe.product.refresh_plan.offset_minutes == 240
    assert recipe.product.revision_lookback_sessions == 10
    assert recipe.product.quality_policy == "daily_v1"
    assert recipe.product.domain == {"calendar": "XNYS", "timezone": "America/New_York"}
    assert recipe.product.start == "2016-01-01T05:00:00.000000Z"
    assert recipe.product.end_excl == "2026-01-01T05:00:00.000000Z"
    assert recipe.product.calibration == {
        "min_valid_rows": 1,
        "max_quarantine_ratio": 1.0,
        "max_missing_ratio": 1.0,
    }
    assert recipe.product.capabilities == ()
    assert recipe.product.retention is None
    assert recipe.product.producer == {"id": "factorlab.production", "version": "1.0"}

    bars = _table(recipe, "bars")
    assert bars.source == "prices_snapshot"
    assert bars.frequency == "1d"
    assert bars.key == ("sid", "bar_end", "available_at")
    assert bars.mapping == {"close": "close_unadjusted", "volume": "volume_raw"}
    assert bars.clock.event == "bar_end"
    assert bars.clock.known == "available_at"
    assert bars.clock.rule == "source_timestamp"
    assert bars.expected_sessions == ()
    assert bars.warmup_days == 0
    cols = _columns(bars)
    assert [c.name for c in bars.columns] == [
        "sid", "bar_end", "available_at", "close", "volume"]
    assert (cols["sid"].type, cols["sid"].nullable, cols["sid"].semantic) == (
        "text", False, "security_id")
    assert (cols["bar_end"].type, cols["bar_end"].nullable) == ("instant", False)
    assert (cols["available_at"].type, cols["available_at"].nullable) == ("instant", False)
    assert (cols["close"].type, cols["close"].nullable, cols["close"].semantic) == (
        "float64", True, "close")
    assert (cols["volume"].type, cols["volume"].nullable, cols["volume"].semantic) == (
        "float64", True, "volume")

    reports = _table(recipe, "reports")
    assert reports.frequency == "event"
    assert reports.clock.event == "period_end"
    assert reports.clock.known == "available_at"
    rcols = _columns(reports)
    assert rcols["issuer_id"].type == "text"
    assert rcols["issuer_id"].semantic == "issuer_id"
    assert rcols["period_end"].type == "instant"
    assert rcols["net_profit"].type == "float64"
    assert recipe.tables[0].name == "bars" and recipe.tables[1].name == "reports"


def test_load_recipe_accepts_toml_path_and_dict_with_same_sha(tmp_path):
    path = tmp_path / "recipe.toml"
    path.write_text(DOCUMENTED_TOML, encoding="utf-8")
    from_path = load_recipe(path)
    from_str_path = load_recipe(str(path))
    from_dict = load_recipe(tomllib.loads(DOCUMENTED_TOML))
    assert from_path.sha256 == from_str_path.sha256 == from_dict.sha256
    assert len(from_path.sha256) == 64
    int(from_path.sha256, 16)
    reordered = tomllib.loads(DOCUMENTED_TOML)
    reordered["product"] = dict(reversed(list(reordered["product"].items())))
    assert load_recipe(reordered).sha256 == from_path.sha256
    changed = tomllib.loads(DOCUMENTED_TOML)
    changed["tables"][0]["mapping"]["close"] = "close_adjusted"
    assert load_recipe(changed).sha256 != from_path.sha256


def test_rich_columns_domain_units_and_source_declaration():
    raw = _base(
        market="US",
        id_space="demo.sid.v1",
        universe="DEMO",
        refresh="session_close+4h",
        capabilities=["daily_close"],
        retention={"keep_days": 30},
        producer={"id": "price_import", "version": "2.0"},
        calibration={"min_valid_rows": 2, "max_quarantine_ratio": 0.1,
                     "max_missing_ratio": 0.05},
    )
    raw["product"]["domain"] = {"market": "US"}
    raw["sources"] = {
        "prices": {
            "priority": 1,
            "columns": {"close_unadjusted": {"type": "float64", "unit": "USD/share"}},
        }
    }
    raw["tables"][0].update({
        "mapping": {"close": "close_unadjusted"},
        "columns": {
            "sid": "text",
            "bar_end": {"type": "instant", "semantic": "bar_end"},
            "available_at": {"type": "instant", "semantic": "first_usable"},
            "close": {"type": "float64", "nullable": True, "semantic": "close",
                      "basis": "raw", "min": 0, "max": 1000},
        },
        "clock": {"event": "bar_end", "known": "available_at", "rule": "source_timestamp"},
        "domain": {"universe": "DEMO_A"},
        "units": {"close": "USD/share"},
        "role": "market_bar",
        "grain": "security_time",
        "expected_symbols": ["AAA", "BBB"],
    })
    recipe = load_recipe(raw)
    product = recipe.product
    assert product.domain == {
        "market": "US", "id_space": "demo.sid.v1", "universe": "DEMO",
        "calendar": "XNYS", "timezone": "America/New_York",
    }
    assert product.capabilities == ("daily_close",)
    assert product.retention == {"keep_days": 30}
    assert product.producer == {"id": "price_import", "version": "2.0"}
    assert product.calibration == {
        "min_valid_rows": 2, "max_quarantine_ratio": 0.1, "max_missing_ratio": 0.05}
    table = _table(recipe, "bars")
    cols = _columns(table)
    assert cols["sid"].nullable is False
    assert cols["close"].unit == "USD/share"
    assert cols["close"].basis == "raw"
    assert cols["close"].min_value == 0
    assert cols["close"].max_value == 1000
    assert table.domain["market"] == "US"
    assert table.domain["universe"] == "DEMO_A"
    assert table.domain["timezone"] == "America/New_York"
    assert table.role == "market_bar"
    assert table.expected_symbols == ("AAA", "BBB")
    assert recipe.sources["prices"].priority == 1
    assert recipe.sources["prices"].columns["close_unadjusted"]["unit"] == "USD/share"


def test_product_date_boundaries_respect_product_timezone():
    recipe = load_recipe(_base(
        start="2026-03-08", end_excl="2026-03-09", timezone="America/New_York"))
    # 2026-03-08 is the DST switch date; local midnight is still EST (UTC-5).
    assert recipe.product.start == "2026-03-08T05:00:00.000000Z"
    assert recipe.product.end_excl == "2026-03-09T04:00:00.000000Z"


def test_explicit_clock_can_use_custom_instant_columns():
    raw = _base()
    raw["tables"][0]["columns"] = {
        "sid": "text",
        "at": {"type": "instant", "semantic": "event"},
        "seen": {"type": "instant"},
        "close": "float64",
    }
    raw["tables"][0]["key"] = ["sid", "at", "seen"]
    raw["tables"][0]["clock"] = {"event": "at", "known": "seen"}
    table = load_recipe(raw).tables[0]
    assert (table.clock.event, table.clock.known, table.clock.rule) == (
        "at", "seen", "source_timestamp")


def test_omitted_clock_infers_start_for_membership():
    raw = _base()
    raw["tables"][0]["columns"] = ["sid", "start", "end_excl", "available_at"]
    raw["tables"][0]["key"] = ["sid", "start", "available_at"]
    table = load_recipe(raw).tables[0]
    assert table.clock.event == "start"
    assert table.clock.known == "available_at"
    assert _columns(table)["end_excl"].nullable is True


def _error(raw):
    with pytest.raises(ProductionError) as info:
        load_recipe(raw)
    return info.value


def test_missing_time_semantics_reports_table_fields_and_key():
    raw = _base()
    raw["tables"][0]["columns"] = ["sid", "close"]
    raw["tables"][0]["key"] = ["sid"]
    err = _error(raw)
    assert err.code == "TIME_SEMANTICS_MISSING"
    assert err.context["table"] == "bars"
    assert err.context["key"] == ["sid"]
    assert err.context["field"] in ("event", "known")


def test_clock_must_point_to_instant_columns():
    raw = _base()
    raw["tables"][0]["columns"] = {
        "sid": "text", "at": "text", "seen": "instant", "close": "float64"}
    raw["tables"][0]["key"] = ["sid", "at", "seen"]
    raw["tables"][0]["clock"] = {"event": "at", "known": "seen"}
    err = _error(raw)
    assert err.code == "TIME_SEMANTICS_MISSING"
    assert err.context["table"] == "bars"
    assert err.context["field"] == "at"
    assert err.context["key"] == ["sid", "at", "seen"]


def test_clock_column_missing_is_reported():
    raw = _base()
    raw["tables"][0]["clock"] = {"event": "bar_end", "known": "missing_at"}
    err = _error(raw)
    assert err.code == "TIME_SEMANTICS_MISSING"
    assert err.context["table"] == "bars"
    assert err.context["field"] == "missing_at"


def test_unsupported_column_in_list_form():
    raw = _base()
    raw["tables"][0]["columns"] = ["sid", "bar_end", "available_at", "mystery"]
    err = _error(raw)
    assert err.code == "UNSUPPORTED_COLUMN"
    assert err.context["table"] == "bars"
    assert err.context["column"] == "mystery"


def test_unsupported_column_type_in_rich_form():
    raw = _base()
    raw["tables"][0]["columns"] = {
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": "decimal",
    }
    err = _error(raw)
    assert err.code == "UNSUPPORTED_COLUMN"
    assert err.context["table"] == "bars"
    assert err.context["column"] == "close"
    assert err.context["type"] == "decimal"


def test_column_without_type_in_rich_form_is_rejected():
    raw = _base()
    raw["tables"][0]["columns"] = {
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"unit": "USD/share"},
    }
    err = _error(raw)
    assert err.code == "UNSUPPORTED_COLUMN"
    assert err.context["column"] == "close"


def test_unknown_column_spec_option_is_rejected():
    raw = _base()
    raw["tables"][0]["columns"] = {
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"type": "float64", "rounding": "up"},
    }
    err = _error(raw)
    assert err.code == "INVALID_RECIPE"
    assert err.context["field"].endswith("rounding")


def test_key_must_exist_and_be_nonempty_and_unique():
    for key in (["sid", "nope"], [], ["sid", "sid"], "sid"):
        raw = _base()
        raw["tables"][0]["key"] = key
        err = _error(raw)
        assert err.code == "INVALID_KEY"
        assert err.context["table"] == "bars"


def test_key_column_cannot_be_nullable():
    raw = _base()
    raw["tables"][0]["columns"] = {
        "sid": {"type": "text", "nullable": True},
        "bar_end": "instant", "available_at": "instant", "close": "float64",
    }
    err = _error(raw)
    assert err.code == "INVALID_KEY"
    assert err.context["table"] == "bars"
    assert err.context["column"] == "sid"


def test_range_bounds_validated():
    raw = _base()
    raw["tables"][0]["columns"] = {
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"type": "float64", "min": 5, "max": 1},
    }
    err = _error(raw)
    assert err.code == "INVALID_RECIPE"
    assert err.context["table"] == "bars"
    assert err.context["column"] == "close"


def test_range_on_text_column_rejected():
    raw = _base()
    raw["tables"][0]["columns"] = {
        "sid": {"type": "text", "min": 1},
        "bar_end": "instant", "available_at": "instant", "close": "float64",
    }
    err = _error(raw)
    assert err.code == "INVALID_RECIPE"
    assert err.context["column"] == "sid"


def test_mapping_must_target_declared_column():
    raw = _base()
    raw["tables"][0]["mapping"] = {"unknown": "src_close"}
    err = _error(raw)
    assert err.code == "UNSUPPORTED_COLUMN"
    assert err.context["table"] == "bars"
    assert err.context["column"] == "unknown"


def test_unit_conflict_between_column_spec_and_table_units():
    raw = _base()
    raw["tables"][0]["columns"] = {
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"type": "float64", "unit": "USD/share"},
    }
    raw["tables"][0]["units"] = {"close": "EUR/share"}
    err = _error(raw)
    assert err.code == "UNIT_CONFLICT"
    assert err.context["table"] == "bars"
    assert err.context["column"] == "close"
    assert set(err.context["units"]) == {"USD/share", "EUR/share"}


def test_unit_conflict_between_source_declaration_and_output():
    raw = _base()
    raw["sources"] = {"prices": {"units": {"close_raw": "USD/share"}}}
    raw["tables"][0]["mapping"] = {"close": "close_raw"}
    raw["tables"][0]["columns"] = {
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"type": "float64", "unit": "EUR/share"},
    }
    err = _error(raw)
    assert err.code == "UNIT_CONFLICT"
    assert err.context["table"] == "bars"
    assert err.context["column"] == "close"
    assert err.context["field"] == "close_raw"


def test_unit_conflict_when_same_source_field_used_with_two_units():
    raw = _base()
    raw["tables"].append({
        "name": "bars_copy",
        "source": "prices",
        "frequency": "1d",
        "key": ["sid", "bar_end", "available_at"],
        "columns": {
            "sid": "text", "bar_end": "instant", "available_at": "instant",
            "close": {"type": "float64", "unit": "EUR/share"},
        },
    })
    raw["tables"][0]["columns"] = {
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"type": "float64", "unit": "USD/share"},
    }
    err = _error(raw)
    assert err.code == "UNIT_CONFLICT"
    assert "EUR/share" in err.context["units"]
    assert "USD/share" in err.context["units"]


def test_units_must_reference_declared_columns():
    raw = _base()
    raw["tables"][0]["units"] = {"nope": "USD"}
    err = _error(raw)
    assert err.code == "UNSUPPORTED_COLUMN"
    assert err.context["column"] == "nope"


def test_missing_or_invalid_product_fields():
    for field in ("name", "version", "start", "end_excl", "timezone", "calendar"):
        raw = _base()
        del raw["product"][field]
        err = _error(raw)
        assert err.code == "INVALID_RECIPE"
        assert field in err.context["field"]
    for field, value in (
        ("start", "2026-01-06"), ("end_excl", "2026-01-05"), ("start", "not-a-date"),
        ("timezone", "Mars/Olympus"), ("calendar", ""), ("name", "bad/name"),
        ("version", "../v1"), ("revision_lookback_sessions", -1),
        ("revision_lookback_sessions", True), ("quality_policy", ""),
        ("unknown_key", 1),
    ):
        raw = _base()
        raw["product"][field] = value
        err = _error(raw)
        assert err.code == "INVALID_RECIPE"
        assert field in err.context["field"]


def test_invalid_refresh_in_recipe_is_reported():
    raw = _base(refresh="tomorrow")
    err = _error(raw)
    assert err.code == "INVALID_REFRESH"
    assert err.context["field"] == "product.refresh"


def test_unknown_top_level_and_table_keys_rejected():
    raw = _base()
    raw["extra"] = 1
    err = _error(raw)
    assert err.code == "INVALID_RECIPE"
    raw = _base()
    raw["tables"][0]["typo"] = 1
    err = _error(raw)
    assert err.code == "INVALID_RECIPE"
    assert "typo" in err.context["field"]


def test_table_names_must_be_unique_safe_and_not_reserved():
    raw = _base()
    raw["tables"].append(dict(raw["tables"][0]))
    err = _error(raw)
    assert err.code == "INVALID_RECIPE"
    assert err.context["field"] == "tables[1].name"
    for bad in ("bad-name", "1bars", "input_ref", "source_snapshot", "quality_issue"):
        raw = _base()
        raw["tables"][0]["name"] = bad
        err = _error(raw)
        assert err.code == "INVALID_RECIPE"
        assert err.context["field"].endswith(".name")


def test_calibration_policy_validation():
    raw = _base()
    raw["product"]["calibration"] = {"min_valid_rows": 0, "max_quarantine_ratio": 0.2}
    recipe = load_recipe(raw)
    assert recipe.product.calibration["min_valid_rows"] == 0
    assert recipe.product.calibration["max_quarantine_ratio"] == 0.2
    assert recipe.product.calibration["max_missing_ratio"] == 1.0
    for bad in (
        {"min_valid_rows": -1}, {"min_valid_rows": True},
        {"max_quarantine_ratio": 1.5}, {"max_missing_ratio": -0.1},
        {"max_quarantine_ratio": "0.1"}, {"mystery": 1},
    ):
        raw = _base()
        raw["product"]["calibration"] = bad
        err = _error(raw)
        assert err.code == "INVALID_RECIPE"
        assert "calibration" in err.context["field"]


def test_load_recipe_rejects_missing_file_and_bad_toml(tmp_path):
    missing = tmp_path / "missing.toml"
    with pytest.raises(ProductionError) as info:
        load_recipe(missing)
    assert info.value.code == "INVALID_RECIPE"
    assert str(tmp_path) not in str(info.value.context)
    bad = tmp_path / "bad.toml"
    bad.write_text("[product\n", encoding="utf-8")
    with pytest.raises(ProductionError) as info:
        load_recipe(bad)
    assert info.value.code == "INVALID_RECIPE"
    assert str(tmp_path) not in str(info.value.context)


def test_load_recipe_accepts_toml_string_and_rejects_other_types():
    recipe = load_recipe(DOCUMENTED_TOML)
    assert recipe.product.name == "us_equity_daily"
    with pytest.raises(ProductionError) as info:
        load_recipe(123)
    assert info.value.code == "INVALID_RECIPE"


def test_rich_columns_inline_table_and_nested_toml_columns():
    text = """
[product]
name = "demo"
version = "v1"
start = "2026-01-05"
end_excl = "2026-01-06"
timezone = "Asia/Shanghai"
calendar = "XSHG"

[[tables]]
name = "bars"
source = "minutes"
frequency = "1m"
bar_semantics = "end"
sessions = [["09:30", "11:30"], ["13:00", "15:00"]]
key = ["sid", "bar_end", "available_at"]

[tables.columns]
sid = "text"
bar_end = { type = "instant", semantic = "bar_end" }
available_at = { type = "instant", semantic = "first_usable" }
close = { type = "float64", unit = "CNY/share", basis = "raw", min = 0 }
"""
    table = load_recipe(text).tables[0]
    assert table.frequency == "1m"
    assert table.bar_semantics == "end"
    assert table.sessions == (("09:30", "11:30"), ("13:00", "15:00"))
    cols = _columns(table)
    assert cols["close"].unit == "CNY/share"
    assert cols["close"].basis == "raw"
    assert cols["close"].min_value == 0


def test_minute_table_requires_bar_semantics_and_sessions():
    raw = _base(timezone="Asia/Shanghai", calendar="XSHG")
    raw["tables"][0].update({
        "frequency": "1m", "bar_semantics": "end",
        "columns": ["sid", "bar_end", "available_at", "close"],
    })
    err = _error(raw)
    assert err.code == "TIME_SEMANTICS_MISSING"
    assert err.context["field"] == "sessions"
    raw = _base(timezone="Asia/Shanghai", calendar="XSHG")
    raw["tables"][0].update({
        "frequency": "1m", "sessions": [["09:30", "11:30"]],
        "columns": ["sid", "bar_end", "available_at", "close"],
    })
    err = _error(raw)
    assert err.code == "TIME_SEMANTICS_MISSING"
    assert err.context["field"] == "bar_semantics"


def test_malformed_column_list_types_raise_production_error():
    for columns in ([1], [{"name": "sid"}], ["sid", 1]):
        raw = _base()
        raw["tables"][0]["columns"] = columns
        err = _error(raw)
        assert err.code == "INVALID_RECIPE"
        assert err.context["field"].endswith(".columns")


def test_unsupported_frequency_rejected():
    raw = _base()
    raw["tables"][0]["frequency"] = "weekly"
    err = _error(raw)
    assert err.code == "INVALID_RECIPE"
    assert err.context["field"].endswith("frequency")

def test_expected_sessions_are_sorted_dates_within_local_window():
    raw = _base(end_excl="2026-01-07")
    raw["tables"][0]["expected_sessions"] = ["2026-01-06", "2026-01-05"]
    table = load_recipe(raw).tables[0]
    assert table.expected_sessions == ("2026-01-05", "2026-01-06")
    for bad in (
        [], "2026-01-05", ["2026-01-05", "2026-01-05"],
        ["2026-1-5"], ["bad"], ["2026-01-07"], ["2026-01-04"], [20260105],
    ):
        raw = _base(end_excl="2026-01-07")
        raw["tables"][0]["expected_sessions"] = bad
        err = _error(raw)
        assert err.code == "INVALID_RECIPE"
        assert "expected_sessions" in err.context["field"]


def test_expected_sessions_only_apply_to_daily_or_minute_tables():
    raw = _base()
    raw["tables"].append({
        "name": "reports",
        "source": "filings",
        "frequency": "event",
        "key": ["sid", "period_end", "available_at"],
        "columns": ["sid", "period_end", "available_at", "net_profit"],
        "expected_sessions": ["2026-01-05"],
    })
    err = _error(raw)
    assert err.code == "INVALID_RECIPE"
    assert err.context["field"].endswith("expected_sessions")


def test_warmup_days_validation_and_value():
    raw = _base()
    raw["tables"][0]["warmup_days"] = 45
    assert load_recipe(raw).tables[0].warmup_days == 45
    for bad in (-1, True, "30", 1.5):
        raw = _base()
        raw["tables"][0]["warmup_days"] = bad
        err = _error(raw)
        assert err.code == "INVALID_RECIPE"
        assert err.context["field"].endswith("warmup_days")


def test_recipe_validation_branches_cover_structural_errors(tmp_path):
    # non-string key / bad JSON values / non-mapping roots
    with pytest.raises(ProductionError) as info:
        load_recipe({1: "x"})
    assert info.value.code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["retention"] = {"x": float("nan")}
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["retention"] = object()
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["retention"] = {1: "x"}
    assert _error(raw).code == "INVALID_RECIPE"
    assert _error({"tables": _base()["tables"]}).code == "INVALID_RECIPE"
    assert _error({**_base(), "tables": []}).code == "INVALID_RECIPE"
    assert _error({**_base(), "tables": [1]}).code == "INVALID_RECIPE"
    raw = _base()
    del raw["tables"][0]["name"]
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"] = []
    assert _error(raw).code == "INVALID_RECIPE"
    # TOML unquoted dates are not JSON-compatible recipe values.
    bad_toml = (
        '[product]\nname="x"\nversion="v1"\nstart=2026-01-05\nend_excl=2026-01-06\n'
        'timezone="UTC"\ncalendar="XNYS"\n[[tables]]\nname="bars"\nsource="p"\n'
        'frequency="1d"\nkey=["sid"]\ncolumns=["sid"]\n')
    with pytest.raises(ProductionError) as info:
        load_recipe(bad_toml)
    assert info.value.code == "INVALID_RECIPE"


def test_source_declarations_validation_branches():
    cases = [
        ([], "INVALID_RECIPE"),
        ({"": {}}, "INVALID_RECIPE"),
        ({"src": []}, "INVALID_RECIPE"),
        ({"src": {"priority": -1}}, "INVALID_RECIPE"),
        ({"src": {"priority": True}}, "INVALID_RECIPE"),
        ({"src": {"units": []}}, "INVALID_RECIPE"),
        ({"src": {"units": {"": "x"}}}, "INVALID_RECIPE"),
        ({"src": {"units": {"f": " "}}}, "INVALID_RECIPE"),
        ({"src": {"columns": []}}, "INVALID_RECIPE"),
        ({"src": {"columns": {"": "float64"}}}, "INVALID_RECIPE"),
        ({"src": {"columns": {"f": 123}}}, "INVALID_RECIPE"),
        ({"src": {"columns": {"f": "decimal"}}}, "UNSUPPORTED_COLUMN"),
        ({"src": {"columns": {"f": {"unit": " "}}}}, "INVALID_RECIPE"),
        ({"src": {"units": {"f": "USD"},
                  "columns": {"f": {"type": "float64", "unit": "EUR"}}}}, "UNIT_CONFLICT"),
    ]
    for sources, code in cases:
        raw = _base()
        raw["sources"] = sources
        err = _error(raw)
        assert err.code == code
    raw = _base()
    raw["sources"] = {"src": {"columns": {"f": "float64"}, "units": {"f": "USD"}}}
    recipe = load_recipe(raw)
    assert recipe.sources["src"].columns["f"] == {"unit": "USD", "type": "float64"}


def test_product_validation_branches():
    raw = _base()
    raw["product"]["domain"] = []
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["domain"] = {"bad": "x"}
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base(market="US")
    raw["product"]["domain"] = {"market": "CN"}
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["domain"] = {"calendar": "XSHG"}
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["domain"] = {"timezone": "UTC"}
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["calibration"] = []
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["capabilities"] = "x"
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["producer"] = []
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["producer"] = {"id": "p"}
    assert load_recipe(raw).product.producer == {"id": "p", "version": "1.0"}
    raw = _base()
    raw["product"]["producer"] = {"version": "2"}
    assert load_recipe(raw).product.producer == {
        "id": "factorlab.production", "version": "2"}
    raw = _base()
    raw["product"]["start"] = 123
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["start"] = "2026-01-05T00:00:00"
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["product"]["end_excl"] = "2026-01-06T12:00:00Z"
    raw["tables"][0]["expected_sessions"] = ["2026-01-06"]
    assert load_recipe(raw).tables[0].expected_sessions == ("2026-01-06",)


def test_table_and_column_validation_branches():
    def raw_with(**table):
        raw = _base()
        raw["tables"][0].update(table)
        return raw

    for field in ("source", "frequency", "key", "columns"):
        raw = _base()
        del raw["tables"][0][field]
        assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["tables"][0].update({
        "frequency": "1m", "bar_semantics": "middle",
        "sessions": [["09:30", "10:30"]],
        "columns": ["sid", "bar_end", "available_at", "close"],
    })
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base()
    raw["tables"][0]["sessions"] = [["09:30", "10:30"]]
    assert _error(raw).code == "INVALID_RECIPE"
    assert _error(raw_with(expected_symbols="A")).code == "INVALID_RECIPE"
    assert _error(raw_with(expected_symbols=[1])).code == "INVALID_RECIPE"
    assert _error(raw_with(expected_rows=-1)).code == "INVALID_RECIPE"
    assert _error(raw_with(role=1)).code == "INVALID_RECIPE"
    assert _error(raw_with(columns={})).code == "INVALID_RECIPE"
    assert _error(raw_with(columns=[])).code == "INVALID_RECIPE"
    assert _error(raw_with(columns="sid")).code == "INVALID_RECIPE"
    assert _error(raw_with(columns={"bad-name": "text"})).code == "INVALID_RECIPE"
    assert _error(raw_with(columns={
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"type": "decimal"}})).code == "UNSUPPORTED_COLUMN"
    assert _error(raw_with(columns={
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"type": "float64", "nullable": "yes"}})).code == "INVALID_RECIPE"
    assert _error(raw_with(columns={
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": {"type": "float64", "max": float("inf")}})).code == "INVALID_RECIPE"
    assert _error(raw_with(columns={
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "n": {"type": "int64", "min": 0.5}})).code == "INVALID_RECIPE"
    assert _error(raw_with(columns={
        "sid": "text", "bar_end": "instant", "available_at": "instant",
        "close": 123})).code == "INVALID_RECIPE"
    assert _error(raw_with(columns=["sid", "sid"])).code == "INVALID_RECIPE"
    assert _error(raw_with(columns=["bad-name"])).code == "INVALID_RECIPE"
    assert _error(raw_with(mapping=[])).code == "INVALID_RECIPE"
    assert _error(raw_with(mapping={"close": " "})).code == "INVALID_RECIPE"
    assert _error(raw_with(units=[])).code == "INVALID_RECIPE"
    assert _error(raw_with(clock=[])).code == "INVALID_RECIPE"
    assert _error(raw_with(clock={"event": "", "known": "available_at"})).code == (
        "TIME_SEMANTICS_MISSING")
    assert _error(raw_with(clock={"event": "bar_end", "known": ""})).code == (
        "TIME_SEMANTICS_MISSING")
    raw = raw_with(columns=["sid", "bar_end", "close"], key=["sid"])
    assert _error(raw).code == "TIME_SEMANTICS_MISSING"
    assert _error(raw_with(domain=[])).code == "INVALID_RECIPE"
    assert _error(raw_with(domain={"bad": "x"})).code == "INVALID_RECIPE"
    assert _error(raw_with(domain={"timezone": "Not/AZone"})).code == "INVALID_RECIPE"
    raw = raw_with(columns={
        "sid": "text", "bar_end": "instant", "available_at": "instant", "close": "float64"})
    raw["tables"][0]["frequency"] = "1m"
    raw["tables"][0]["bar_semantics"] = "end"
    raw["tables"][0]["sessions"] = []
    assert _error(raw).code == "INVALID_RECIPE"
    raw = _base(end_excl="2026-01-07")
    raw["tables"][0]["expected_sessions"] = ["2026-13-40"]
    assert _error(raw).code == "INVALID_RECIPE"
