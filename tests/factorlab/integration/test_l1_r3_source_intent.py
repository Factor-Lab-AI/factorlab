"""Explicit providers, exclusions, guidance requests, and bounded daily collection."""

import pytest

from factorlab.six.authoring import planner, sources
from test_l1_collector_intent import CODE, SPEC


def test_source_intent():
    cases = {
        "请不要用 BlueFeed 写采集脚本": ("clarify", None),
        "Do not use BlueFeed to write a collection script.": ("clarify", None),
        "请问怎么用 BlueFeed 写采集脚本？": ("clarify", None),
        "Write a collection script using BlueFeed for QQQ.": ("collector", "BlueFeed"),
        "用 BlueFeed 写采集脚本，不要用 yfinance": ("collector", "BlueFeed"),
        "用 yfinance 为 QQQ 写 366 个交易日的自定义日线采集脚本": ("clarify", None),
        "用 yfinance 为 QQQ 写 365 个交易日的自定义日线采集脚本": ("collector", "yfinance"),
        "用 yfinance 为 QQQ 写 0 个交易日的自定义日线采集脚本": ("clarify", None),
        "用 yfinance 为 QQQ 写 20 个交易日的日线采集脚本": ("controlled", "yfinance"),
        "Write a custom daily collection script using yfinance for QQQ for 366 trading days.": ("clarify", None),
        "用 yfinance 写分钟线采集脚本": ("collector", "yfinance"),
        "Write a collection script using OtherFeed for SPY; do not execute it.": ("collector", "OtherFeed"),
        "不用 yfinance，改用 BlueFeed 写采集脚本": ("collector", "BlueFeed"),
        "Write a collection script using OtherFeed, not using BlueFeed.": ("collector", "OtherFeed"),
        "How should I use BlueFeed to write a collection script?": ("clarify", None),
        "请用 BlueFeed 和 OtherFeed 写采集脚本": ("clarify", None),
    }
    results = {message: sources.intent(message, {}) for message in cases}
    assert {message: (intent.kind, intent.fields.get("provider"))
            for message, intent in results.items()} == cases


def test_open_protocol_and_clarification_reply():
    import json

    model = {"kind": "collector", "spec": SPEC | {"provider": "BlueFeed"}, "code": CODE}
    request = sources.intent("Use BlueFeed API to write a custom collection script for QQQ.", {})
    assert planner._reply(json.dumps(model), request)["collector"]["code"] == CODE
    request = sources.intent("请问如何用 BlueFeed 写采集脚本？", {})
    with pytest.raises(ValueError, match="CHANNEL_OUTPUT_SCHEMA_INVALID"):
        planner._reply(json.dumps(model), request)
