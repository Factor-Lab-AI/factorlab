"""Recognize consultation and opt-outs in everyday bilingual requests."""

from factorlab.six.authoring.sources import intent


def test_form_of_request():
    examples = {
        "Can I use BlueFeed to write a collection script?": ("clarify", None),
        "I'd like to know how I could use BlueFeed to write a collection script.": ("clarify", None),
        "I don't want to use BlueFeed to write a collection script.": ("clarify", None),
        "我不想用 BlueFeed 写采集脚本。": ("clarify", None),
        "用 BlueFeed 写采集脚本，别使用 yfinance。": ("collector", "BlueFeed"),
        "Could you use BlueFeed to write a collection script?": ("collector", "BlueFeed"),
        "Could you write a collection script using BlueFeed and not using OtherFeed?":
            ("collector", "BlueFeed"),
    }
    actual = {message: intent(message, {}) for message in examples}
    assert {message: (request.kind, request.fields.get("provider"))
            for message, request in actual.items()} == examples
