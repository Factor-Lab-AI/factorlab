"""Deterministic local extraction for shipped bilingual L1 authoring presets."""
from __future__ import annotations

import pytest

from factorlab.production.authoring import offline_recipe


def code(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc).split(":", 1)[0]
    return None


def test_chinese_shipped_presets():
    sample = "为 A、B、C、D 四只虚构证券生成 60 个交易日的日线行情，包含交易日历和成分，按 UTC 记录。"
    assert offline_recipe(sample, "sample") == {"days": 60}
    csv_preset = (
        "用这三份 CSV 生成日频行情。核对日历、成分和行情字段，保留原始开盘价，生成生产脚本和数据快照。"
    )
    assert offline_recipe(csv_preset, "csv") == {}
    delay = "基于当前版本新建一份行情，把收盘行情的可知时间设为收盘后 3 分钟。"
    assert offline_recipe(delay, "current") == {"delay_minutes": 3}
    append = "追加 5 个交易日，保留原有行情，同步更新交易日历、生产脚本和产物。"
    assert offline_recipe(append, "current") == {"append_days": 5}
    delay_edit = "把收盘行情的可知时间调整为收盘后 3 分钟，保持开盘成交价不变，并重新生成产物。"
    assert offline_recipe(delay_edit, "current") == {"delay_minutes": 3}
    rebuild = "沿用当前行情和生产逻辑，重新生成 SQLite 快照和发布清单，保留原版本。"
    assert offline_recipe(rebuild, "current") == {"rebuild": True}


def test_english_shipped_presets():
    sample = (
        "Generate 60 trading days of daily bars for four fictional securities A-D, "
        "including sessions and membership, in UTC."
    )
    assert offline_recipe(sample, "sample") == {"days": 60}
    csv_preset = (
        "Use these three CSV files to generate daily market data. Check calendar, "
        "membership and bars fields, keep the raw execution open, and build the "
        "production script and snapshot."
    )
    assert offline_recipe(csv_preset, "csv") == {}
    delay = "Set close availability to 3 minutes after close and keep the opening price unchanged."
    assert offline_recipe(delay, "current") == {"delay_minutes": 3}
    append = (
        "Append 5 trading days, keep the existing data, and update the calendar, "
        "production script and artifacts."
    )
    assert offline_recipe(append, "current") == {"append_days": 5}
    delay_edit = (
        "Set close availability to 3 minutes after close, keep the opening trade price, "
        "and regenerate the artifacts."
    )
    assert offline_recipe(delay_edit, "current") == {"delay_minutes": 3}
    rebuild = (
        "Keep the current data and production logic and regenerate the SQLite snapshot "
        "and manifest, preserving the original version."
    )
    assert offline_recipe(rebuild, "current") == {"rebuild": True}


def test_supported_numeric_adjustments():
    assert offline_recipe("Generate 30 trading days of daily data.", "sample") == {"days": 30}
    assert offline_recipe("Create 45 sessions of synthetic daily data.", "example") == {
        "days": 45
    }
    assert offline_recipe("追加 12 个交易日", "current") == {"append_days": 12}
    assert offline_recipe("Append 7 business days", "current") == {"append_days": 7}
    assert offline_recipe("延迟 10 分钟", "current") == {"delay_minutes": 10}
    assert offline_recipe("delay 15 minutes", "current") == {"delay_minutes": 15}
    assert offline_recipe("把收盘可知时间延迟 0 分钟", "current") == {"delay_minutes": 0}
    assert offline_recipe("收盘时可知，重新生成", "current") == {"delay_minutes": 0}
    assert offline_recipe("no delay and regenerate", "current") == {"delay_minutes": 0}
    assert offline_recipe("重新生成", "current") == {"rebuild": True}
    assert offline_recipe("rebuild the snapshot", "current") == {"rebuild": True}
    assert offline_recipe("Append 5 trading days and delay 3 minutes", "current") == {
        "append_days": 5, "delay_minutes": 3,
    }


def test_start_date_extraction():
    assert offline_recipe("Generate 20 trading days starting 2025-02-03.", "sample") == {
        "days": 20, "start": "2025-02-03",
    }
    assert offline_recipe("起始日期 2025-02-03，生成 20 个交易日", "example") == {
        "days": 20, "start": "2025-02-03",
    }
    assert offline_recipe("从 2025-02-03 开始生成 20 个交易日", "sample") == {
        "days": 20, "start": "2025-02-03",
    }
    assert code(lambda: offline_recipe("start 2025-02-03 生成 20 个交易日", "current")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("start 2025-02-30 生成 20 个交易日", "sample")) == (
        "PRODUCTION_INPUT_INVALID"
    )


def test_default_sample_generation_without_number_uses_demo_defaults():
    assert offline_recipe("生成合成日线", "sample") == {"days": 60}
    assert offline_recipe("generate synthetic daily data", "sample") == {"days": 60}
    assert offline_recipe("generate daily sample data", "example") == {"days": 60}


@pytest.mark.parametrize("message,source,expected", [
    ("生成分钟线行情", "sample", "PRODUCTION_UNSUPPORTED"),
    ("生成小时线", "sample", "PRODUCTION_UNSUPPORTED"),
    ("生成周线行情", "sample", "PRODUCTION_UNSUPPORTED"),
    ("抓取网页数据", "sample", "PRODUCTION_UNSUPPORTED"),
    ("写一个爬虫采集行情", "sample", "PRODUCTION_UNSUPPORTED"),
    ("执行 SQL 删除数据", "sample", "PRODUCTION_UNSUPPORTED"),
    ("use python to fetch https://example.com and parse it", "sample", "PRODUCTION_UNSUPPORTED"),
    ("预测明天涨跌", "sample", "PRODUCTION_UNSUPPORTED"),
    ("帮我训练模型和策略", "sample", "PRODUCTION_UNSUPPORTED"),
    ("Append 5 minute bars", "current", "PRODUCTION_UNSUPPORTED"),
    ("delete all data", "current", "PRODUCTION_UNSUPPORTED"),
    ("修改一下数据", "current", "PRODUCTION_UNSUPPORTED"),
    ("hello", "sample", "PRODUCTION_UNSUPPORTED"),
    ("", "sample", "PRODUCTION_INPUT_INVALID"),
    ("   ", "current", "PRODUCTION_INPUT_INVALID"),
    ("x" * 2500, "sample", "PRODUCTION_INPUT_INVALID"),
])
def test_unsupported_or_invalid_intents_do_not_claim_success(message, source, expected):
    assert code(lambda: offline_recipe(message, source)) == expected


def test_conflicting_or_out_of_range_numbers_need_clarification():
    assert code(lambda: offline_recipe("延迟 3 分钟，再延迟 5 分钟", "current")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("追加 5 个交易日，再追加 6 个交易日", "current")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("Append 500 trading days", "current")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("delay 2000 minutes", "current")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("Generate 5000 trading days", "sample")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("Generate 0 trading days", "sample")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("追加 5 个交易日", "sample")) == (
        "PRODUCTION_UNSUPPORTED"
    )
    assert code(lambda: offline_recipe("Generate 10 trading days", "current")) == (
        "PRODUCTION_UNSUPPORTED"
    )


def test_invalid_arguments():
    assert code(lambda: offline_recipe(123, "sample")) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: offline_recipe("生成合成日线", "local")) == "PRODUCTION_INPUT_INVALID"
    assert code(lambda: offline_recipe("生成合成日线", None)) == "PRODUCTION_INPUT_INVALID"
