"""A provider label alone cannot authorize yfinance collector contents."""

import json

import pytest

from factorlab.six.authoring import legacy, planner, sources


def _accepted(document, intent):
    try:
        return planner._reply(json.dumps(document), intent)
    except ValueError:
        return None


def test_controlled_yfinance_rejects_provider_only_match():
    request = sources.intent("用 yfinance 为 QQQ 写 10 个交易日的采集脚本", {})
    preview = legacy.preview_for(request.fields)
    variants = [{"symbol": "SPY"}, {"days": 9}, {"unit": "calendar"}, {"provider": "OtherFeed"}]
    assert _accepted({"source": request.fields}, request) == {
        "collector": {"spec": preview["spec"], "code": preview["script"]},
    }
    assert all(_accepted({"source": request.fields | change}, request) is None for change in variants)
    assert _accepted({"kind": "collector", "spec": preview["spec"], "code": preview["script"]}, request) is None


def test_controlled_bare_reply_requires_exact_bound_fields(monkeypatch):
    request = sources.intent("用 yfinance 为 ABC 写 12 个交易日的采集脚本", {})
    fields = request.fields
    expected = legacy.preview_for(fields)
    preview_for = legacy.preview_for
    reviewed = []

    def preview(exact):
        reviewed.append(exact)
        return preview_for(exact)

    monkeypatch.setattr(legacy, "preview_for", preview)
    variants = (
        fields | {"days": True},
        fields | {"days": float(fields["days"])},
        fields | {"days": fields["days"] + 1},
        fields | {"symbol": fields["symbol"].lower()},
        fields | {"symbol": 7},
        fields | {"action": "confirm"},
        fields | {"code": "pass"},
        fields | {"recipe": {}},
        fields | {"question": "请选择。"},
        fields | {"extra": None},
        {key: value for key, value in fields.items() if key != "unit"},
    )
    for variant in variants:
        with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_SCHEMA_INVALID$"):
            planner._reply(json.dumps(variant), request)
    for unbound in (None, sources.Intent("yfinance", fields),
                    sources.Intent("synthetic", fields), sources.Intent("collector", fields)):
        with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_SCHEMA_INVALID$"):
            planner._reply(json.dumps(fields), unbound)
    duplicate = json.dumps(fields)[:-1] + ', "days": ' + str(fields["days"]) + '}'
    with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_PARSE_FAILED$"):
        planner._reply(duplicate, request)

    clarification = {"question": "请确认交易日范围。"}
    problems = []
    if planner._reply(json.dumps(clarification), request) != clarification:
        problems.append("clarification")
    actual = _accepted(fields, request)
    if actual != {"collector": {"spec": expected["spec"], "code": expected["script"]}}:
        problems.append("bare reply must produce the local preview")
    if reviewed != [fields]:
        problems.append("preview must receive only the exact trusted fields once")
    instruction = request.instruction()
    if ('outer object with only the "source" key' not in instruction
            or "inner source object has exactly" not in instruction
            or json.dumps({"source": fields}) not in instruction):
        problems.append("instruction must show the exact wrapped object")
    assert not problems, problems
