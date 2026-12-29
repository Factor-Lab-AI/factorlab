"""Coverage-completion edge tests for authoring validation and boundary paths."""
from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import runpy

import pytest

from factorlab.api import DailyData
from factorlab.io.artifacts import Table, publish
from factorlab.production.authoring import (
    from_snapshot, make_data, offline_recipe, render_script, write_inputs,
)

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


def invalid_current(mutated: DailyData) -> str | None:
    return code(lambda: make_data("current", {}, mutated, {}, "x", "1.0"))


def test_recipe_rename_control_character_and_offline_routes():
    assert code(lambda: make_data(
        "csv", {}, demo(), {"rename": {"a\x01": "sid"}}, "x", "1.0"
    )) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: offline_recipe(
        "starting 2025-02-03 and starting 2025-02-04, generate 10 trading days", "sample"
    )) == "PRODUCTION_UNSUPPORTED"
    assert code(lambda: offline_recipe(
        "generate 10 trading days for 2025-02-03", "sample"
    )) == "PRODUCTION_UNSUPPORTED"
    assert code(lambda: offline_recipe(
        "Generate 10 trading days and 20 sessions", "sample"
    )) == "PRODUCTION_UNSUPPORTED"
    assert code(lambda: offline_recipe("wait 5 minutes", "current")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe(
        "收盘时可知，同时延迟 3 分钟", "current"
    )) == "PRODUCTION_UNSUPPORTED"
    assert code(lambda: offline_recipe("start 2025-02-03", "current")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("hello", "csv")) == "PRODUCTION_UNSUPPORTED"
    assert offline_recipe("生成合成日线示例", "sample") == {"days": 60}
    assert offline_recipe("generate daily CSV", "csv") == {}
    assert offline_recipe("导入 CSV 行情", "csv") == {}
    assert offline_recipe("import daily CSV", "csv") == {}
    assert code(lambda: offline_recipe("Generate a portfolio", "sample")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("修改模型", "current")) == "PRODUCTION_UNSUPPORTED"
    assert offline_recipe("start 2025-02-03 for 10 days", "sample") == {
        "start": "2025-02-03", "days": 10,
    }
    assert code(lambda: make_data(
        "sample", {}, demo(), {"rebuild": True, "days": 2}, "r", "1.0"
    )) is None


def test_script_false_literal_and_literal_helper_edges():
    data = make_data("sample", {}, demo(), {"days": 1, "symbols": ["A"]}, "s", "1.0")
    assert isinstance(data, DailyData)
    script = render_script(data, {"rebuild": False})
    assert "False" in script
    from factorlab.production.authoring import script as script_module

    assert script_module._literal(None) == "None"
    try:
        script_module._literal(object())
    except TypeError:
        pass
    else:
        assert False, "expected TypeError"


@pytest.mark.parametrize("mutation", [
    {"sessions": None},
    {"sessions": "abc"},
    {"sessions": b"abc"},
    {"sessions": [["bad"]]},
    {"sessions": [{"open_at": "2025-01-06T09:00:00.000000Z"}]},
    {"sessions": [{"open_at": "bad", "bar_end": "2025-01-06T16:00:00.000000Z",
                   "available_at": "2025-01-06T00:00:00.000000Z"}]},
    {"sessions": [{"open_at": 1, "bar_end": "2025-01-06T16:00:00.000000Z",
                   "available_at": "2025-01-06T00:00:00.000000Z"}]},
    {"membership": [{"sid": 123, "start": "2025-01-06T00:00:00.000000Z",
                     "end_excl": None, "available_at": "2025-01-06T00:00:00.000000Z"}]},
    {"membership": [{"sid": "   ", "start": "2025-01-06T00:00:00.000000Z",
                     "end_excl": None, "available_at": "2025-01-06T00:00:00.000000Z"}]},
    {"membership": [{"sid": "A\x01", "start": "2025-01-06T00:00:00.000000Z",
                     "end_excl": None, "available_at": "2025-01-06T00:00:00.000000Z"}]},
    {"membership": [{"sid": "A", "start": "2025-01-06T00:00:00",
                     "end_excl": None, "available_at": "2025-01-06T00:00:00.000000Z"}]},
    {"membership": [{"sid": "A", "start": "2025-01-06T00:00:00.000000Z",
                     "end_excl": "2025-01-06T00:00:00.000000Z",
                     "available_at": "2025-01-06T00:00:00.000000Z"}]},
    {"membership": [{"sid": "A", "start": "2025-01-06T00:00:00.000000Z",
                     "end_excl": "", "available_at": "2025-01-06T00:00:00.000000Z"}]},
    {"reports": "bad"},
    {"reports": [{"sid": "A", "period_end": "2024-12-31T00:00:00.000000Z",
                  "available_at": "2025-01-06T00:00:00.000000Z", "net_profit": True}]},
    {"reports": [{"sid": "A", "period_end": "2024-12-31T00:00:00.000000Z",
                  "available_at": "2025-01-06T00:00:00.000000Z", "net_profit": "1"}]},
    {"reports": [{"sid": "A", "period_end": "bad",
                  "available_at": "2025-01-06T00:00:00.000000Z", "net_profit": 1.0}]},
    {"domain": {**demo().domain, "market": ""}},
    {"domain": {**demo().domain, "market": 1}},
])
def test_malformed_current_base_tables_raise_input_invalid(mutation):
    base = replace(demo(), **mutation)
    assert invalid_current(base) == "PRODUCTION_INPUT_INVALID"


def test_malformed_bars_values_and_session_duplicate_key():
    base = demo()
    duplicate_session = replace(
        base, sessions=[dict(base.sessions[0]), *base.sessions]
    )
    assert invalid_current(duplicate_session) == "PRODUCTION_INPUT_INVALID"
    first_bar = base.bars[0]
    for field, value in [
        ("open", True), ("open", "1.0"), ("open", float("nan")), ("open", 0.0),
        ("execution_open", -1.0), ("split_ratio", 0.0), ("volume", True),
        ("volume", -1), ("volume", "1"), ("volume", 2 ** 63), ("close", True),
        ("close", float("inf")), ("bar_end", "bad"),
    ]:
        mutated = replace(base, bars=[dict(first_bar, **{field: value}), *base.bars[1:]])
        assert invalid_current(mutated) == "PRODUCTION_INPUT_INVALID", (field, value)
    missing_key = dict(first_bar)
    missing_key.pop("volume")
    assert invalid_current(replace(base, bars=[missing_key, *base.bars[1:]])) == (
        "PRODUCTION_INPUT_INVALID"
    )
    bad_close = replace(base, bars=[dict(first_bar, close=None), *base.bars[1:]])
    data = make_data("current", {}, bad_close, {}, "x", "1.0")
    assert isinstance(data, DailyData)
    assert data.bars[0]["close"] is None
    bad_sid = replace(base, bars=[dict(first_bar, sid="A\x01"), *base.bars[1:]])
    assert invalid_current(bad_sid) == "PRODUCTION_INPUT_INVALID"
    bad_sid_type = replace(base, bars=[dict(first_bar, sid=1), *base.bars[1:]])
    assert invalid_current(bad_sid_type) == "PRODUCTION_INPUT_INVALID"


def test_normalize_data_name_and_version_validation():
    base = demo()
    assert code(lambda: write_inputs(Path("unused"), replace(base, name=""))) == (
        "PRODUCTION_INPUT_INVALID"
    )
    assert code(lambda: render_script(replace(base, version=""), {})) == (
        "PRODUCTION_INPUT_INVALID"
    )
    assert code(lambda: render_script(object(), {})) == "PRODUCTION_INPUT_INVALID"


def test_append_synthetic_boundary_rejections():
    base = demo()
    for domain_update in ({"calendar": "XNYS"}, {"timezone": "America/New_York"}):
        candidate = replace(base, domain={**base.domain, **domain_update})
        assert code(lambda: make_data(
            "current", {}, candidate, {"append_days": 1}, "x", "1.0"
        )) == "PRODUCTION_UNSUPPORTED"
    many = [
        {"sid": f"S{index:02d}", "start": base.membership[0]["start"],
         "end_excl": None, "available_at": base.membership[0]["available_at"]}
        for index in range(33)
    ]
    assert code(lambda: make_data(
        "current", {}, replace(base, membership=many), {"append_days": 1}, "x", "1.0"
    )) == "PRODUCTION_UNSUPPORTED"
    assert code(lambda: make_data(
        "current", {}, replace(base, membership=base.membership[:-1]), {"append_days": 1},
        "x", "1.0",
    )) == "PRODUCTION_UNSUPPORTED"
    changed_session = [dict(base.sessions[0], available_at="2025-01-06T01:00:00.000000Z"),
                       *base.sessions[1:]]
    assert code(lambda: make_data(
        "current", {}, replace(base, sessions=changed_session), {"append_days": 1},
        "x", "1.0",
    )) == "PRODUCTION_UNSUPPORTED"
    changed_member = [dict(base.membership[0], end_excl="2026-01-01T00:00:00.000000Z"),
                      *base.membership[1:]]
    assert code(lambda: make_data(
        "current", {}, replace(base, membership=changed_member), {"append_days": 1},
        "x", "1.0",
    )) == "PRODUCTION_UNSUPPORTED"
    assert code(lambda: make_data(
        "current", {}, replace(base, bars=base.bars[1:]), {"append_days": 1}, "x", "1.0"
    )) == "PRODUCTION_UNSUPPORTED"
    assert code(lambda: make_data(
        "sample", {}, base, {"start": "9999-12-31", "days": 2, "symbols": ["A"]}, "x", "1.0"
    )) == "PRODUCTION_INPUT_INVALID"
    near_max = make_data(
        "sample", {}, base,
        {"start": "9999-12-29", "days": 3, "symbols": ["A"]}, "near", "1.0",
    )
    assert isinstance(near_max, DailyData)
    assert code(lambda: make_data(
        "current", {}, near_max, {"append_days": 5}, "x", "1.0"
    )) == "PRODUCTION_UNSUPPORTED"


def test_from_snapshot_invalid_reports_type_and_custom_artifacts(tmp_path):
    base = demo()
    from factorlab.production import publish_daily

    prices, _ = publish_daily(tmp_path / "root", base)
    assert code(lambda: from_snapshot(prices, 123)) == "PRODUCTION_INPUT_INVALID"
    other_table = Table(
        columns={"x": {"type": "text", "nullable": False}},
        key=["x"], rows=[{"x": "a"}], domain=dict(base.domain),
    )
    other = publish(
        tmp_path / "custom", kind="dataset", name="other", version="1.0",
        tables={"other": other_table},
    )
    assert code(lambda: from_snapshot(other)) == "PRODUCTION_INPUT_INVALID"
    session_rows = [{
        "open_at": "2025-01-06T09:00:00.000000Z",
        "bar_end": "2025-01-06T16:00:00.000000Z",
        "available_at": "2025-01-06T00:00:00.000000Z",
    }]
    member_rows = [{
        "sid": "A", "start": "2025-01-06T00:00:00.000000Z",
        "end_excl": None, "available_at": "2025-01-06T00:00:00.000000Z",
    }]
    bar_columns = {
        "sid": {"type": "text", "nullable": False},
        "bar_end": {"type": "instant", "nullable": False},
        "available_at": {"type": "instant", "nullable": False},
        "open_at": {"type": "instant", "nullable": False},
        "open_available_at": {"type": "instant", "nullable": False},
        "open": {"type": "float64", "nullable": False},
        "close": {"type": "float64", "nullable": True},
        "volume": {"type": "int64", "nullable": False},
        "execution_open": {"type": "float64", "nullable": False},
        "split_ratio": {"type": "float64", "nullable": False},
    }
    bar_rows = [{
        "sid": "A", "bar_end": "2025-01-06T16:00:00.000000Z",
        "available_at": "2025-01-06T16:00:00.000000Z",
        "open_at": "2025-01-06T09:00:00.000000Z",
        "open_available_at": "2025-01-06T09:00:00.000000Z",
        "open": 1.0, "close": 1.0, "volume": 1,
        "execution_open": 1.0, "split_ratio": 1.0,
    }]
    no_currency = publish(
        tmp_path / "custom", kind="dataset", name="no_currency", version="1.0",
        tables={
            "sessions": Table(
                columns={
                    "open_at": {"type": "instant", "nullable": False},
                    "bar_end": {"type": "instant", "nullable": False},
                    "available_at": {"type": "instant", "nullable": False},
                },
                key=["bar_end"], rows=session_rows, frequency="event",
            ),
            "membership": Table(
                columns={
                    "sid": {"type": "text", "nullable": False},
                    "start": {"type": "instant", "nullable": False},
                    "end_excl": {"type": "instant", "nullable": True},
                    "available_at": {"type": "instant", "nullable": False},
                },
                key=["sid", "start", "available_at"], rows=member_rows, frequency="event",
            ),
            "bars": Table(
                columns=bar_columns, key=["sid", "bar_end", "available_at"],
                rows=bar_rows, domain=dict(base.domain), frequency="event",
            ),
        },
    )
    assert code(lambda: from_snapshot(no_currency)) == "PRODUCTION_INPUT_INVALID"


def test_write_inputs_filesystem_boundary_errors(tmp_path):
    data = make_data("sample", {}, demo(), {"days": 1, "symbols": ["A"]}, "x", "1.0")
    assert isinstance(data, DailyData)
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    assert code(lambda: write_inputs(blocker / "child", data)) == "PRODUCTION_SCOPE"
    project = tmp_path / "project"
    project.mkdir()
    (project / "data").symlink_to(tmp_path)
    assert code(lambda: write_inputs(project, data)) == "PRODUCTION_SCOPE"
    project2 = tmp_path / "project2"
    project2.mkdir()
    (project2 / "data").write_text("x", encoding="utf-8")
    assert code(lambda: write_inputs(project2, data)) == "PRODUCTION_SCOPE"
    project3 = tmp_path / "project3"
    (project3 / "data").mkdir(parents=True)
    target = tmp_path / "outside.csv"
    target.write_text("x", encoding="utf-8")
    (project3 / "data" / "sessions.csv").symlink_to(target)
    assert code(lambda: write_inputs(project3, data)) == "PRODUCTION_SCOPE"
    project4 = tmp_path / "project4"
    (project4 / "data" / "sessions.csv").mkdir(parents=True)
    assert code(lambda: write_inputs(project4, data)) == "PRODUCTION_SCOPE"
    project5 = tmp_path / "project5"
    project5.mkdir()
    os.chmod(project5, 0o500)
    try:
        assert code(lambda: write_inputs(project5, data)) == "PRODUCTION_SCOPE"
    finally:
        os.chmod(project5, 0o700)
    project6 = tmp_path / "project6"
    (project6 / "data").mkdir(parents=True)
    os.chmod(project6 / "data", 0o500)
    try:
        if os.access(project6 / "data", os.W_OK):
            pytest.skip("filesystem allows writes despite read-only mode")
        assert code(lambda: write_inputs(project6, data)) == "PRODUCTION_SCOPE"
    finally:
        os.chmod(project6 / "data", 0o700)
