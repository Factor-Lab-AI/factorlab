"""Technical Review R2: positive operation grammar and total sample-day cap."""
from __future__ import annotations

from pathlib import Path
import runpy

import pytest

from factorlab.api import DailyData
from factorlab.production.authoring import make_data, offline_recipe

_DEMO = None


def demo() -> DailyData:
    global _DEMO
    if _DEMO is None:
        path = Path(__file__).resolve().parents[2] / "demo/production/prices.py"
        _DEMO = runpy.run_path(str(path))["build"]()
    return _DEMO


def recipe_or_error(message, source):
    try:
        return offline_recipe(message, source)
    except ValueError as exc:
        return str(exc).split(":", 1)[0]


def code(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc).split(":", 1)[0]
    except Exception as exc:
        return type(exc).__name__
    return None


@pytest.mark.parametrize("message,source,expected", [
    ("将可知时间改为收盘后 3 分钟", "current", {"delay_minutes": 3}),
    ("改为 65 个交易日", "sample", {"days": 65}),
    ("把收盘延迟改成 5 分钟", "current", {"delay_minutes": 5}),
    ("Change the delay to 5 minutes after close", "current", {"delay_minutes": 5}),
    ("Change to 65 trading days", "sample", {"days": 65}),
])
def test_positive_operation_synonyms(message, source, expected):
    assert recipe_or_error(message, source) == expected


@pytest.mark.parametrize("message,source", [
    ("请生成腾讯某只个股的行情", "sample"),
    ("请生成贵州茅台的日线", "sample"),
    ("请生成五粮液的行情", "sample"),
    ("Generate 60 trading days for AAPL", "sample"),
    ("Generate daily data for Tencent", "sample"),
    ("Generate 60 trading days for Apple", "sample"),
    ("请为腾讯生成 60 个交易日的行情", "sample"),
    ("请生成 60 个交易日的沪深 300 行情", "sample"),
    ("把收盘价改为 100", "current"),
    ("Change close price to 100", "current"),
    ("把成交量改成 200", "current"),
    ("change volume to 200", "current"),
    ("append 5 days and change volume", "current"),
    ("hello 65 trading days", "sample"),
    ("Generate 65 trading days for fun", "sample"),
    ("随便改 65 个交易日吧", "sample"),
])
def test_unrecognized_targets_and_free_text_rejected(message, source):
    assert recipe_or_error(message, source) == "PRODUCTION_UNSUPPORTED"


def test_append_total_days_must_not_exceed_3650():
    base = make_data(
        "sample", {}, demo(), {"days": 3650, "symbols": ["A"]}, "base", "1.0"
    )
    assert isinstance(base, DailyData)
    assert len(base.sessions) == 3650 and len(base.bars) == 3650
    assert code(lambda: make_data(
        "current", {}, base, {"append_days": 1}, "over", "1.0"
    )) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: make_data(
        "current", {}, base, {"append_days": 365}, "over", "1.0"
    )) == "PRODUCTION_INPUT_INVALID"
    boundary = make_data(
        "sample", {}, demo(), {"days": 3649, "symbols": ["A"]}, "boundary", "1.0"
    )
    assert isinstance(boundary, DailyData)
    grown = make_data("current", {}, boundary, {"append_days": 1}, "grown", "1.0")
    assert isinstance(grown, DailyData)
    assert len(grown.sessions) == 3650 and len(grown.bars) == 3650
    assert grown.sessions[:3649] == boundary.sessions
