"""Safety checks use the raw strict JSON object, never reconstructed tool output."""
import json

from factorlab.six.authoring import inputs, planner, sources


def accepted(text, request=None, message="请检查字段"):
    try:
        return planner._reply(json.dumps({"question": text}), request, message=message)
    except ValueError as exc:
        if str(exc) != "CHANNEL_OUTPUT_SCHEMA_INVALID":
            raise
        return None


def test_controls_before_normalization():
    request = sources.intent("给我一份数据", {})
    cases = ["请确认开盘/收盘价格{}？", "CSV/当前行情{}？", "要{}哪个字段？"]
    controls = "\x1e\x1d\x1c\x85\u2028\u2029\u200b\u202e\u2066\ufeff\x00\x7f\t\r\n"
    unexpected = [(i, ord(c)) for i, pattern in enumerate(cases) for c in controls
                  if accepted(pattern.format(c), request)]
    assert not unexpected and accepted("请确认开盘/收盘价格？") == {"question": "请确认开盘、收盘价格？"}


def test_punctuated_alternatives():
    message = "导入 CSV code/day/o/c/v"
    safe = ["用（开盘/收盘）？", "要比较“生效/披露”吗？", "时区/交易日历：请确认。",
            "请确认日历/节假日！", "请选择开盘/收盘", "请确认字段 o/c；", "请核对字段 code/day/o/c/v。"]
    unsafe = ["/开盘/收盘", "开盘/收盘/", "开盘//收盘", "开盘/收盘.csv", "目录开盘/收盘",
              "请确认开盘/收盘与身份证号 110101199001010000", "开盘/收盘价格；import os",
              "开盘/收盘与账户口令", "时区/交易日历：file:///a", "字段 c/o？", "字段 o/c.js",
              "开盘/收盘；../secret", "ABC/DEF", "磁盘 C:\\开盘/收盘", "开盘/收盘，https://host"]
    assert (
        [accepted(q, message=message) for q in safe] == [{"question": q.replace("/", "、")} for q in safe]
        and not any(accepted(q, message=message) for q in unsafe)
    )


def test_impossible_append_cannot_become_rebuild():
    from types import SimpleNamespace
    data = sources.synthetic_data(dict(days=12), "example", "1")
    data.bars[0]["volume"] += 1
    selected = SimpleNamespace(manifest=lambda: {"tables": [dict(name="bars", columns=[])]}, data=lambda: data)
    rejected = []
    for m in ["追加3个交易日", "追加二三个交易日", "收盘延迟4分钟或6分钟", "追加五天和六天"]:
        body = dict(message=m, source="current", mode="edit", model=dict(model="unit", effort=""))
        raw, decision = planner._prepare(body, inputs.skill(), inputs.Files({}, {}, {}, {}), {}, selected, None, None)
        result = planner._reply('{"question":"请核实来源"}', message=m, decision=decision)
        try:
            planner._reply('{"recipe":{"rebuild":true}}', message=m, decision=decision)
        except ValueError as exc:
            rejected.append(("recipe" not in json.loads(raw)["instruction"], result, str(exc)))
    assert rejected == [(True, {"question": "请核实来源"}, "CHANNEL_OUTPUT_SCHEMA_INVALID")] * 4


def test_wire_matches_local_decision():
    from types import SimpleNamespace
    data = sources.synthetic_data(dict(days=9), "sample", "1")
    selected = SimpleNamespace(manifest=lambda: {"tables": [dict(name="bars", columns=[])]}, data=lambda: data)
    rows = [
        ("current", "创建独立副本", {"rebuild": True}),
        ("current", "收盘后四分钟可知", {"delay_minutes": 4}),
        ("current", "追加 3 个交易日", {"append_days": 3}),
        ("current", "收盘后四分钟可知，再追加七天", {"delay_minutes": 4, "append_days": 7}),
        ("csv", "原样导入", {"rebuild": True}),
        ("csv", "导入并延迟三分钟", {"delay_minutes": 3}),
    ]
    problems = []
    for source, message, recipe in rows:
        payload = dict(source=source, mode="new", message=message, model=dict(model="unit", effort=""))
        wire, decision = planner._prepare(payload, inputs.skill(), inputs.Files({}, {}, {}, {}), {}, selected, None, None)
        instruction = json.loads(wire)["instruction"]
        wrapped = json.dumps({"recipe": recipe})
        if wrapped not in instruction or instruction.count('"recipe"') != 1:
            problems.append(message)
    assert not problems, problems


def test_private_markers_before_choice_rewriting():
    request = sources.intent("给我一份数据", {})
    bad = ["CSV/当前行情，身份证号 110101199001010000", "CSV/当前行情，import os",
           "CSV/当前行情，$(whoami)", "CSV/当前行情，python -c print(1)",
           "CSV/当前行情，javascript:alert(1)", "CSV/当前行情，D:\\work"]
    assert (
        not any(accepted(q, request) for q in bad)
        and accepted("CSV/当前行情？", request) == {"question": "CSV或当前行情？"}
        and accepted("CSV/current prices?", request) == {"question": "CSV or current prices?"}
    )


def test_csv_zero_requires_positive_close_scope():
    messages = [
        ("导入，收盘可知时间设为 0 分钟", {"delay_minutes": 0}),
        ("导入，分别按收盘即时可知处理", {"delay_minutes": 0}),
        ("导入，将收盘延迟4分钟且不改开盘价", {"delay_minutes": 4}),
        ("导入，将收盘即时可知改为收盘后4分钟", None),
        ("导入，不需要收盘即时可知，保留原样", {"rebuild": True}),
        ("导入，勿取消延迟", {"rebuild": True}),
        ("立即导入，原样保留", {"rebuild": True}),
    ]
    problems = []
    for message, expected in messages:
        payload = dict(message=message, source="csv", mode="new", model=dict(model="unit", effort=""))
        raw, decision = planner._prepare(payload, inputs.skill(), inputs.Files({}, {}, {}, {}), {}, None, None, None)
        if decision.expected != expected or decision.question_only != (expected is None):
            problems.append((message, decision.expected))
    assert not problems, problems
