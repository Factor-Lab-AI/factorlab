"""Negative frequency qualifiers preserve the yfinance daily contract."""

import json

import pytest

from factorlab.six.authoring import planner, sources
from test_l1_collector_intent import CODE, SPEC


DAILY = "用 yfinance 为 QQQ 写 {days} 个交易日的日线采集脚本"
FIELDS = dict(provider="yfinance", symbol="QQQ", days=10, unit="sessions", interval="1d")
SCHEMA_ERROR = "CHANNEL_OUTPUT_SCHEMA_INVALID"


def test_daily():
    examples = [
        DAILY.format(days=10) + "，不要分钟线",
        "用 yfinance 为 QQQ 写 10 个交易日的日K线采集脚本，不含周线或月线",
        "用 yfinance 为 QQQ 写 10 个交易日的日频采集脚本，而非小时线",
        "Write a daily collection script using yfinance for QQQ for 10 trading days, not INTRADAY.",
        "Write a 1d collection script using yfinance for QQQ for 10 trading days instead of 5m.",
        "Write a daily collection script using yfinance for QQQ for 10 trading days without weekly bars.",
        "用 yfinance 为 QQQ 写 10 个交易日的日线采集脚本，不需要 WEEKLY，不要运行",
        "用 yfinance 为 QQQ 写 10 个交易日的日线采集脚本，排除分钟线",
    ]
    results = [sources.intent(message, {}) for message in examples]
    assert [(request.kind, request.fields) for request in results] == [
        ("controlled", FIELDS)
    ] * len(examples)


def test_bounds():
    requests = [sources.intent(DAILY.format(days=days) + "，不要分钟线", {})
                for days in (0, 1, 365, 366)]
    assert [(request.kind, request.fields) for request in requests] == [
        ("clarify", {}),
        ("controlled", FIELDS | {"days": 1}),
        ("controlled", FIELDS | {"days": 365}),
        ("clarify", {}),
    ]


def test_exclusion():
    examples = [
        "用 yfinance 为 QQQ 写 10 个交易日的采集脚本，不要分钟线",
        "用 yfinance 为 QQQ 写 10 个交易日的采集脚本，不要日线",
        "Write a collection script using yfinance for QQQ for 10 trading days, not daily.",
        "不要生成 yfinance 的日线采集脚本，不要分钟线",
        "未获授权，用 yfinance 为 QQQ 写 10 个交易日的日线采集脚本，不要分钟线",
    ]
    assert [sources.intent(message, {}).kind for message in examples] == ["clarify"] * len(examples)


def test_ambiguity():
    examples = [
        DAILY.format(days=10) + "，也要周线，不要分钟线",
        DAILY.format(days=10) + "，也要周线",
        "用 yfinance 为 QQQ 写日线和分钟线采集脚本",
    ]
    assert [sources.intent(message, {}).kind for message in examples] == ["clarify"] * len(examples)


def test_reply():
    request = sources.intent(DAILY.format(days=10) + "，不要分钟线", {})
    model = {"kind": "collector", "spec": SPEC | {"provider": "yfinance"}, "code": CODE}

    def rejected(reply, expected=request):
        try:
            planner._reply(json.dumps(reply), expected)
        except ValueError as error:
            return str(error) == SCHEMA_ERROR
        return False

    assert rejected(model)
    for changes in (
        {"provider": "BlueFeed"}, {"symbol": "SPY"}, {"days": 9}, {"days": 10.0},
        {"unit": "calendar"}, {"interval": "5m"},
    ):
        assert rejected({"source": FIELDS | changes})
    accepted = planner._reply(json.dumps({"source": FIELDS}), request)["collector"]
    assert 'SYMBOL = "QQQ"' in accepted["code"]
    assert 'DAYS = 10' in accepted["code"]
    assert 'UNIT = "sessions"' in accepted["code"]
    assert 'interval="1d"' in accepted["code"]

    over_limit = sources.intent(DAILY.format(days=366) + "，不要分钟线", {})
    assert rejected({"source": FIELDS | {"days": 366}}, over_limit)
    assert planner._reply('{"question":"请指定 1 至 365 个交易日。"}', over_limit) == {
        "question": "请指定 1 至 365 个交易日。"
    }

    open_request = sources.intent("用 yfinance 为 QQQ 写周线采集脚本，不要日线", {})
    assert planner._reply(json.dumps(model), open_request)["collector"]["code"] == CODE


def test_non_daily_conflict():
    assert sources.intent("用 yfinance 为 QQQ 写周线和月线采集脚本，不要日线", {}).kind == "clarify"


def test_parentheses():
    requests = [sources.intent(DAILY.format(days=10) + suffix, {}) for suffix in (
        "（不要用分钟线）", "（不要使用分钟线）", "（不使用分钟线）",
    )]
    assert [(r.kind, r.fields) for r in requests] == [("controlled", FIELDS)] * 3


def test_custom_daily():
    message = "用 yfinance 为 QQQ 写 {days} 个交易日的自定义日线采集脚本"
    excluded = "，排除分钟线"
    requests = [sources.intent(message.format(days=days) + suffix, {})
                for days, suffix in ((10, ""), (10, excluded), (366, excluded))]
    assert [(r.kind, r.fields) for r in requests] == [
        ("collector", {"provider": "yfinance"}),
        ("collector", {"provider": "yfinance"}),
        ("clarify", {}),
    ]
    model = {"kind": "collector", "spec": SPEC | {"provider": "yfinance"}, "code": CODE}
    # The open protocol preserves the submitted code.
    assert planner._reply(json.dumps(model), requests[1])["collector"]["code"] == CODE
