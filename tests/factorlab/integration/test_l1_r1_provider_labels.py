"""Provider extraction distinguishes an actual label from source instructions."""

from factorlab.six.authoring.sources import intent


def test_provider_labels_do_not_capture_source_commands_as_names():
    expected = {
        "新建数据源，从第三方 API 抓取实时行情写入采集脚本": ("clarify", None),
        "为 QQQ 新建来源并编写采集脚本，按我附带的规则抓取每日收盘数据和成交量": ("clarify", None),
        "Add a new data source that fetches from the ExampleFeed API using a collection script":
            ("collector", "ExampleFeed"),
        "请解释如何写采集脚本": ("clarify", None),
        "未经授权，请用 BlueFeed 写采集脚本": ("clarify", None),
    }
    results = {text: intent(text, {}) for text in expected}
    assert {text: (result.kind, result.fields.get("provider")) for text, result in results.items()} == expected
