"""A collection request needs script creation or a specified collection source."""

from factorlab.six.authoring.sources import intent


def test_bare_collection_and_denied_access_require_clarification():
    cases = {
        "请采集 QQQ 真实行情": ("clarify", None),
        "未经授权，请用 yfinance 获取 QQQ 最近 10 个交易日的日线": ("clarify", None),
        "采集 BlueFeed 提供的日线行情": ("collector", "BlueFeed"),
        "用「Blue Feed」写采集脚本": ("collector", "Blue Feed"),
        "用 BlueFeed 生成/写采集脚本": ("collector", "BlueFeed"),
    }
    results = {text: intent(text, {}) for text in cases}
    assert {text: (result.kind, result.fields.get("provider")) for text, result in results.items()} == cases
