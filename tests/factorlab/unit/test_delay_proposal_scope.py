"""No outbound channel is required to check the Studio response boundary."""
import json
from types import SimpleNamespace

from factorlab.six.authoring import inputs, planner, sources


def contract(source, message):
    data = sources.synthetic_data({"days": 2}, "fixture", "1")
    base = SimpleNamespace(data=lambda: data, manifest=lambda: {"tables": [{"name": "bars", "columns": []}]})
    body = dict(message=message, source=source, mode="new", model=dict(model="unit", effort=""))
    raw, decision = planner._prepare(body, inputs.skill(), inputs.Files({}, {}, {}, {}), {}, base, None, None)
    return json.loads(raw), decision


def accepts(source, message, fields):
    _, decision = contract(source, message)
    try:
        return planner._reply(json.dumps({"recipe": fields}), message=message, decision=decision) == {"recipe": fields}
    except ValueError as exc:
        if str(exc) != "CHANNEL_OUTPUT_SCHEMA_INVALID":
            raise
        return False


def test_proposal_requires_clear_timing_intent():
    denied = [
        "不要调整收盘可知时间", "如何调整收盘可知时间？", "收盘可知时间是什么？",
        "导入并保持收盘可知时间原样", "时区不确定，调整收盘可知时间",
        "导入并原样保留数据，调整收盘可知时间", "调整收盘可知时间为 -4 分钟",
        "调整收盘可知时间为 4 或 5 分钟", "调整收盘可知时间为 1600 分钟",
        "调整收盘可知时间为 0 分钟", "调整收盘可知时间为 12 分钟",
        "按原样保留，调整收盘可知时间", "调整收盘可知时间并追加两天",
    ]
    leaked = [(s, m) for s in ("csv", "current") for m in denied if accepts(s, m, {"delay_minutes": 7})]
    assert not leaked, leaked


def test_proposal_scope_variants():
    prompts = [
        ("csv", "请导入上传的多份 CSV，调整收盘数据的可知时间"),
        ("csv", "导入行情文件并调整收盘可知时间"),
        ("current", "请把收盘可知时间调整一下"),
        ("current", "Adjust the close availability time."),
    ]
    problems = []
    for source, message in prompts:
        wire, decision = contract(source, message)
        if (not decision.propose_delay or "rebuild" in wire["instruction"]
                or not all(accepts(source, message, {"delay_minutes": n}) for n in (0, 8, 1440))
                or any(accepts(source, message, fields) for fields in (
                    {"rebuild": True}, {"delay_minutes": 8, "rename": {"shares": "volume"}},
                    {"delay_minutes": 8, "append_days": 2}, {"delay_minutes": 1441},
                    {"delay_minutes": 2.0}, {"delay_minutes": False},
                ))):
            problems.append(message)
    for source in ("csv", "current"):
        for n in (0, 12):
            message = f"调整收盘可知时间为 {n} 分钟，开盘不改变"
            if not accepts(source, message, {"delay_minutes": n}):
                problems.append((source, message))
    assert not problems, problems


def test_proposal_confirmation_guidance():
    from pathlib import Path

    article = (Path(__file__).resolve().parents[3] / "frontend/src/studio/articles.ts").read_text()
    assert all(text in article for text in (
        "未指定分钟数", "建议值", "确认后才保存", "without specifying minutes", "proposed delay", "confirm to save",
    ))
