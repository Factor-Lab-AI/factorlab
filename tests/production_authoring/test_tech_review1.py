"""Technical Review R1 fixes: delay inheritance, offline intent rejection, template safety."""
from __future__ import annotations

import ast
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import runpy

import pytest

from factorlab.api import DailyData
from factorlab.production.authoring import (
    make_data, offline_recipe, render_script, write_inputs,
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
    except Exception as exc:  # Red visibility for uncaught exceptions
        return type(exc).__name__
    return None


def test_append_inherits_existing_close_delay_and_preserves_existing_rows():
    base = make_data("sample", {}, demo(), {"delay_minutes": 3}, "prices", "1.0")
    appended = make_data("current", {}, base, {"append_days": 5}, "prices", "1.1")
    assert isinstance(appended, DailyData)
    assert len(appended.sessions) == 65 and len(appended.bars) == 260
    tail = [row for row in appended.bars if row["bar_end"].startswith("2025-04-04")]
    assert len(tail) == 4
    assert all(row["available_at"] == "2025-04-04T16:03:00.000000Z" for row in tail)
    present = {tuple(sorted(row.items())) for row in appended.bars}
    for row in base.bars:
        assert tuple(sorted(row.items())) in present
    assert appended.sessions[:60] == base.sessions
    assert appended.membership == base.membership


def test_delay_then_append_matches_append_with_explicit_delay():
    delayed = make_data("sample", {}, demo(), {"delay_minutes": 3}, "p", "1.0")
    first = make_data("current", {}, delayed, {"append_days": 5}, "out", "1.0")
    second = make_data(
        "current", {}, demo(), {"append_days": 5, "delay_minutes": 3}, "out", "1.0"
    )
    assert isinstance(first, DailyData) and isinstance(second, DailyData)
    assert first.sessions == second.sessions
    assert first.membership == second.membership
    assert first.bars == second.bars


def test_append_inherits_delay_with_multiple_revisions_using_earliest_time():
    base = make_data(
        "sample", {}, demo(), {"days": 2, "symbols": ["001"], "delay_minutes": 3}, "s", "1.0"
    )
    assert isinstance(base, DailyData)
    rows = [dict(row) for row in base.bars]
    first = rows[0]
    rows.append({**first, "available_at": "2025-01-06T17:03:00.000000Z",
                 "close": first["close"] + 1.0})
    rows.append({**first, "available_at": "2025-01-06T18:03:00.000000Z",
                 "close": first["close"] + 2.0})
    revised = replace(base, bars=rows)
    appended = make_data("current", {}, revised, {"append_days": 1}, "a", "1.0")
    assert isinstance(appended, DailyData)
    new = [row for row in appended.bars if row["bar_end"].startswith("2025-01-07")]
    assert len(new) == 1
    assert new[0]["available_at"] == "2025-01-07T16:03:00.000000Z"
    assert len(appended.bars) == 5
    present = {tuple(sorted(row.items())) for row in appended.bars}
    for row in revised.bars:
        assert tuple(sorted(row.items())) in present


def test_append_rejects_inconsistent_delay_unless_explicit_delay_decides():
    base = demo()
    rows = [dict(row) for row in base.bars]
    rows[0] = {**rows[0], "available_at": "2025-01-06T16:03:00.000000Z"}
    inconsistent = replace(base, bars=rows)
    assert code(lambda: make_data(
        "current", {}, inconsistent, {"append_days": 1}, "x", "1.0"
    )) == "PRODUCTION_UNSUPPORTED"
    resolved = make_data(
        "current", {}, inconsistent, {"append_days": 1, "delay_minutes": 3}, "x", "1.0"
    )
    assert isinstance(resolved, DailyData)
    assert len(resolved.bars) == 244
    assert all(row["available_at"][11:19] == "16:03:00" for row in resolved.bars)
    reset = make_data(
        "current", {}, inconsistent, {"append_days": 1, "delay_minutes": 0}, "y", "1.0"
    )
    assert isinstance(reset, DailyData)
    assert all(row["available_at"] == row["bar_end"] for row in reset.bars)


def test_extreme_dates_with_delay_or_inferred_shift_fail_with_stable_code():
    near = make_data(
        "sample", {}, demo(), {"start": "9999-12-31", "days": 1, "symbols": ["A"]},
        "near", "1.0",
    )
    assert isinstance(near, DailyData)
    assert code(lambda: make_data(
        "current", {}, near, {"delay_minutes": 1440}, "x", "1.0"
    )) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: make_data(
        "sample", {}, demo(),
        {"start": "9999-12-31", "days": 1, "symbols": ["A"], "delay_minutes": 1440},
        "x", "1.0",
    )) == "PRODUCTION_INPUT_INVALID"
    last_bar_end = datetime(2025, 3, 28, 16, 0, tzinfo=timezone.utc)
    limit = datetime(9999, 12, 31, 16, 0, tzinfo=timezone.utc)
    delta = limit - last_bar_end
    huge_bars = []
    for row in demo().bars:
        bar_end = datetime.fromisoformat(row["bar_end"].replace("Z", "+00:00"))
        available = (bar_end + delta).isoformat(timespec="microseconds").replace("+00:00", "Z")
        huge_bars.append({**row, "available_at": available})
    huge = replace(demo(), bars=huge_bars)
    assert code(lambda: make_data(
        "current", {}, huge, {"append_days": 1}, "x", "1.0"
    )) == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize("message,source", [
    ("请生成45只证券的日线", "sample"),
    ("请生成腾讯某只个股的行情", "sample"),
    ("请生成贵州茅台的日线", "sample"),
    ("生成 A 到 E 五只虚构证券的日线", "sample"),
    ("生成 45 只证券的日线", "sample"),
    ("请生成云南白药行情", "sample"),
    ("把成交量加倍", "current"),
    ("把收盘价改成 100", "current"),
    ("重建这只股票的成交量加倍", "current"),
    ("重建腾讯的数据", "current"),
    ("再追加 5 个交易日并增加 45 只证券", "current"),
    ("追加 5 个交易日并重写价格", "current"),
    ("Generate 45 stocks daily data", "sample"),
    ("generate quote for AAPL", "sample"),
    ("double the volume and rebuild", "current"),
    ("change close price", "current"),
])
def test_offline_recipe_rejects_unsupported_targets_quantities_and_rewrites(message, source):
    assert code(lambda: offline_recipe(message, source)) == "PRODUCTION_UNSUPPORTED"


SHIPPED_PRESETS = [
    (
        "append", "current",
        "追加 5 个交易日，保留原有行情，同步更新交易日历、生产脚本和产物。",
        "Append 5 trading days while keeping existing bars, and update the sessions "
        "calendar, production script and artifacts together.",
    ),
    (
        "delay", "current",
        "把收盘行情的可知时间调整为收盘后 3 分钟，保持开盘成交价不变，并重新生成产物。",
        "Make close bars available 3 minutes after close, keep open execution prices "
        "unchanged, and rebuild the artifacts.",
    ),
    (
        "rebuild", "current",
        "沿用当前行情和生产逻辑，重新生成 SQLite 快照和发布清单，保留原版本。",
        "Reuse the current bars and production logic to rebuild the SQLite snapshot "
        "and release manifest while keeping the original version.",
    ),
    (
        "example", "example",
        "用这三份 CSV 生成日频行情。核对日历、成分和行情字段，保留原始开盘价，生成生产脚本和数据快照。",
        "Generate daily market data from the three example CSV tables. Check sessions, "
        "membership and bar fields, keep raw open prices, and produce the script and "
        "data snapshot.",
    ),
    (
        "sample", "sample",
        "为 A、B、C、D 四只虚构证券生成 60 个交易日的日线行情，包含交易日历和成分，按 UTC 记录。",
        "Generate 60 sessions of daily bars for four fictional symbols A, B, C and D, "
        "including sessions and membership, recorded in UTC.",
    ),
    (
        "current", "current",
        "基于当前版本新建一份行情，把收盘行情的可知时间设为收盘后 3 分钟。",
        "Create a new market data set from the current release and make close bars "
        "available 3 minutes after close.",
    ),
]


@pytest.mark.parametrize("action,source,zh,en", SHIPPED_PRESETS)
def test_all_shipped_bilingual_presets_remain_usable(action, source, zh, en):
    base = demo()
    for message in (zh, en):
        recipe = offline_recipe(message, source)
        assert isinstance(recipe, dict)
        applied = recipe or {"rebuild": True}
        data = make_data(source, {}, base, applied, "p", "1.0")
        assert isinstance(data, DailyData)
        if action == "append":
            assert recipe == {"append_days": 5}
            assert len(data.sessions) == 65 and len(data.bars) == 260
        elif action == "delay":
            assert recipe == {"delay_minutes": 3}
            assert all(row["available_at"][11:19] == "16:03:00" for row in data.bars)
        elif action == "rebuild":
            assert recipe == {"rebuild": True}
            assert len(data.bars) == 240
        elif action == "example":
            assert data.sessions == base.sessions
            assert data.membership == base.membership
            assert data.bars == base.bars
        elif action == "sample":
            assert recipe == {"days": 60}
            assert data.sessions == base.sessions
            assert data.bars == base.bars
        elif action == "current":
            assert recipe == {"delay_minutes": 3}
            assert all(row["available_at"][11:19] == "16:03:00" for row in data.bars)


def parses(source: str) -> bool:
    try:
        ast.parse(source)
    except SyntaxError:
        return False
    return True


def test_render_script_single_pass_preserves_placeholder_like_metadata(tmp_path):
    marker = "@@CURRENCY@@ @@NAME@@ @@VERSION@@ @@DOMAIN@@ @@RULES@@"
    base = replace(demo(), domain={**demo().domain, "universe": marker})
    data = make_data("current", {}, base, {}, "prices", "1.0")
    assert isinstance(data, DailyData)
    assert data.domain["universe"] == marker
    project = tmp_path / "project"
    write_inputs(project, data)
    production = project / "production"
    production.mkdir()
    script = render_script(data, {"rebuild": True})
    assert marker in script
    assert parses(script)
    path = production / "prices.py"
    path.write_text(script, encoding="utf-8")
    built = runpy.run_path(str(path))["build"]()
    assert isinstance(built, DailyData)
    assert built.domain == data.domain
    assert built == data


def test_render_script_uses_safe_literals_for_quotes_backslashes_and_unicode(tmp_path):
    tricky = 'a"b\'c\\d\n@@CURRENCY@@\n\u2603'
    base = replace(demo(), domain={**demo().domain, "universe": tricky})
    data = make_data("current", {}, base, {}, "prices", "1.0")
    assert isinstance(data, DailyData)
    assert data.domain["universe"] == tricky
    project = tmp_path / "project"
    write_inputs(project, data)
    production = project / "production"
    production.mkdir()
    symbol = 'Q"\\@@NAME@@'
    script = render_script(data, {"symbols": [symbol]})
    assert "@@CURRENCY@@" in script and "@@NAME@@" in script
    assert parses(script)
    assert str(tmp_path) not in script
    path = production / "prices.py"
    path.write_text(script, encoding="utf-8")
    module = runpy.run_path(str(path))
    assert module["RULES"]["symbols"] == [symbol]
    built = module["build"]()
    assert isinstance(built, DailyData)
    assert built.domain == data.domain and built == data
