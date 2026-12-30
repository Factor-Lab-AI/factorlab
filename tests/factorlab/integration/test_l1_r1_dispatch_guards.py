"""Negative intent and nonstandard collector provider labels."""

from factorlab.six.authoring import sources


def test_collector_dispatch_requires_authorized_collection_context():
    cases = {
        "请不要写采集脚本，只解释概念": ("clarify", None),
        "请为我编写研究脚本": ("clarify", None),
        "请解释采集脚本的用途": ("clarify", None),
        "用 BlueFeed 生成采集脚本": ("collector", "BlueFeed"),
        "用 BlueFeed 写采集脚本": ("collector", "BlueFeed"),
        "用 蓝鲸数据 写分钟线采集脚本": ("collector", "蓝鲸数据"),
        "用 BlueFeed 读取 /private/data/quotes.csv 写采集脚本": ("clarify", None),
        "用 BlueFeed 读取 quotes/data 写采集脚本": ("clarify", None),
    }
    requests = {text: sources.intent(text, {}) for text in cases}
    assert {text: (req.kind, req.fields.get("provider")) for text, req in requests.items()} == cases
