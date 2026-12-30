import json
from types import SimpleNamespace

from factorlab.six.authoring import inputs, planner, sources


def test_bound_instruction_is_last():
    files = inputs.Files({}, {}, {"sessions": ["open_at"], "bars": ["sid"]}, {"bars": 240, "sessions": 60})
    history = {"days": 65, "recipe": {"append_days": 5, "rebuild": True}, "rows": 260, "symbols": 4}
    data = sources.synthetic_data(dict(days=60), "example", "1")
    base = SimpleNamespace(data=lambda: data, manifest=lambda: {"tables": [{"name": "bars", "columns": []}]})
    for source, message in [("current", "收盘后3分钟才可知"), ("csv", "导入原样 CSV")]:
        payload = dict(message=message, source=source, mode="edit", model=dict(model="unit", effort="low"))
        raw = planner._prompt(payload, inputs.skill(), files, history, base)
        alternate = dict(reversed(list(history.items())))
        alternate["recipe"] = {"rebuild": True, "append_days": 5}
        other = planner._prompt(payload, inputs.skill(), files, alternate, base)
        doc = json.loads(raw)
        assert list(doc)[-1] == "instruction" and raw == other and doc["previous"] == history
        assert doc["message"] == message and doc["source"] == source and doc["mode"] == "edit"
        assert set(doc) == {"source", "mode", "message", "model", "effort", "fields", "counts",
                            "skill", "previous", "instruction"}
    for message in ("这里有那些数据", "用 Cedar 写采集脚本", "合成 12 个交易日", "用 yfinance 获取 QQQ 最近 5 天日线"):
        payload = dict(message=message, source="auto", mode="new", model=dict(model="unit", effort=""))
        raw = planner._prompt(payload, inputs.skill(), inputs.Files({}, {}, {}, {}), {}, None, sources.intent(message, {}))
        assert raw == json.dumps(json.loads(raw), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
