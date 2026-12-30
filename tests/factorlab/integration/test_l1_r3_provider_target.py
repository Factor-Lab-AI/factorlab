"""Disambiguate provider labels from instruments in collection requests."""

from factorlab.six.authoring.sources import intent


def test_provider_cues_and_targets():
    examples = {
        "Write a collection script for QQQ.": ("clarify", None),
        "Write a collection script for SPY using FRED.": ("collector", "FRED"),
        "写采集脚本，数据源：蓝海数据。": ("collector", "蓝海数据"),
        "Write a collection script for QQQ. Data source: BlueFeed.": ("collector", "BlueFeed"),
        "Write a collection script for quotes.csv.": ("collector", "quotes.csv"),
        "请为 BlueFeed 写采集脚本。": ("collector", "BlueFeed"),
    }
    actual = {message: intent(message, {}) for message in examples}
    assert {message: (request.kind, request.fields.get("provider"))
            for message, request in actual.items()} == examples
