"""Owner takeover: public planning contracts, synthetic data only."""
import json
from types import SimpleNamespace

from factorlab.six.authoring import inputs, planner, sources


def sent(message, source="auto", *, base=None, files=None, previous=None, mode="new"):
    previous = previous or {}
    request = sources.intent(message, previous) if source == "auto" else None
    payload = dict(message=message, source=source, mode=mode, model=dict(model="unit", effort="low"))
    return json.loads(planner._prompt(
        payload, inputs.skill(), files or inputs.Files({}, {}, {}, {}), previous, base, request,
    ))


def test_weekday_spans():
    valid = {"合成 84 个工作日": 84, "合成二十三个交易日": 23, "合成一百零五个工作日": 105,
             "generate 81 weekdays of synthetic data": 81, "合成三千六百五十个工作日": 3650}
    invalid = ["合成三千六百五十一个工作日", "合成0个工作日", "合成 9 个工作日和 8 天", "IBM 9 个工作日"]
    actual = [sources.intent(m, {}).fields.get("days") for m in valid]
    assert actual == list(valid.values()) and all(sources.intent(m, {}).kind == "clarify" for m in invalid)


def test_ordered_symbol_binding():
    messages = [
        "为 X9、M.N、Y-2 三只虚构证券生成合成行情，起始 2025-06-02，11 个工作日",
        "创建 SYN 市场 X9、M.N、Y-2 三只虚构证券的日线",
        "合成标的：X9, M.N, Y-2，收盘即知",
        "合成两只虚构证券",
    ]
    invalid = ["为 Z、Y 三只虚构证券合成行情", "合成标的：Z、Z", "合成 33 只证券",
               "X9、M.N、Y-2 三只证券", "合成标的：X、Y 或 A、B"]
    ids = ["X9", "M.N", "Y-2"]
    requests = [sources.intent(m, {}) for m in messages]
    assert (
        [r.fields.get("symbols") for r in requests] == [ids, ids, ids, ["SYN01", "SYN02"]]
        and requests[0].fields == dict(symbols=ids, start="2025-06-02", days=11)
        and all(sources.intent(m, {}).kind == "clarify" for m in invalid)
        and json.dumps(ids) in sent(messages[0])["instruction"]
    )


def test_synthetic_lifecycle():
    message = "为 ZZ、BB 两只虚构证券合成九个工作日，收盘后十二分钟可知"
    p = sent(message)
    prior = dict(days=9, rows=18, symbols=2, recipe={"days": 9})
    extension = sent("在合成草稿追加三个交易日", previous=prior)
    assert (
        sources.intent(message, {}).fields == dict(days=9, symbols=["ZZ", "BB"], delay_minutes=12)
        and "SYN weekdays in UTC" in p["instruction"]
        and "local defaults" in p["instruction"]
        and '"append_days": 3' in extension["instruction"]
        and extension["previous"] == prior and extension["message"] == "在合成草稿追加三个交易日"
        and "Information-only" not in extension["instruction"]
    )


def test_uploaded_table_context():
    files = inputs.Files({"bars.csv": "private_row"}, {}, {"bars": ["sid", "volume"]}, {"bars": 18})
    prompt = sent("把上传表导入，原始修订不变", "csv", files=files)
    instruction = prompt["instruction"]
    assert (
        "uploaded CSV" in instruction and "rebuild:true" in instruction
        and "rename only" in instruction and "local" in instruction
        and "private_row" not in json.dumps(prompt)
        and prompt["fields"] == files.headers and prompt["counts"] == files.counts
        and "Information-only" not in instruction and "append_days" not in instruction
    )


def test_uncertain_scope_is_not_an_import():
    files = inputs.Files({}, {}, {"bars": ["sid"]}, {"bars": 2})
    prompts = [sent(m, "csv", files=files)["instruction"] for m in (
        "我不确定这份数据的市场或时区，能直接用它替换当前行情吗？", "市场未知，导入文件",
        "I am unsure of the timezone. Import my CSV.", "不要导入，请先问我具体范围",
        "请勿发布或导入数据", "取消本次导入",
    )]
    assert all("question" in text and "recipe" not in text for text in prompts)


def snapshot():
    data = sources.synthetic_data(dict(days=8, symbols=["HIDDEN9"]), "private_prices", "2")
    table = dict(name="bars", columns=[dict(name=k) for k in data.bars[0]])
    return SimpleNamespace(data=lambda: data, manifest=lambda: {"tables": [table]}, pin="private_version")


def test_selected_copy():
    p = sent("以选中行情为来源创建独立副本", "current", base=snapshot())
    text = p["instruction"]
    assert (
        "bound locally" in text and "copy" in text and "rebuild:true" in text
        and "append_days" not in text and "Information-only" not in text
        and p["counts"] == {"bars": 8} and "sid" in p["fields"]["bars"]
        and all(key not in json.dumps(p) for key in ["HIDDEN9", "private_prices", "private_version"])
    )


def test_close_delay_edit():
    prior = dict(recipe={"append_days": 2}, days=10, rows=10, symbols=1)
    messages = ["只把收盘可知时间改成收盘后十五分钟，保持开盘", "延迟 6 分钟", "取消延迟", "delay close by 8 minutes"]
    plans = [sent(m, "current", base=snapshot(), previous=prior, mode="edit") for m in messages]
    missing = sent("延迟几分钟", "current", base=snapshot(), mode="edit")
    assert (
        all(f"delay_minutes={n} " in p["instruction"] and "append_days" not in p["instruction"]
            and p["previous"] == prior and "bound locally" in p["instruction"]
            for p, n in zip(plans, [15, 6, 0, 8], strict=True))
        and "recipe" not in missing["instruction"] and "question" in missing["instruction"]
    )


def test_only_reproducible_current_can_extend():
    base = snapshot()
    data = base.data()
    plans = [sent(m, "current", base=base, mode="edit") for m in (
        "在已选行情追加七个交易日", "append 11 trading days", "追加366个交易日", "追加几天",
    )]
    data.bars[0]["volume"] += 1
    changed = sent("追加七个交易日", "current", base=base, mode="edit")
    assert (
        "append_days=7 only" in plans[0]["instruction"]
        and "append_days=11 only" in plans[1]["instruction"]
        and all("question" in p["instruction"] and "recipe" not in p["instruction"]
                for p in [*plans[2:], changed])
        and "HIDDEN9" not in json.dumps(plans)
    )


def test_local_collector_input_convention():
    messages = [
        "新建 Cedar 来源，取本地 JSON 数组 key/day/size",
        "使用我选的 Birch 本地 UTF-8 CSV，列名为日期和数值，生成日频采集代码",
        "Create a collection script using Echo for a local JSON file named alpha.json",
    ]
    prompts = [sent(m) for m in messages]
    api = sent("Use Lake API to write a collection script.")
    assert (
        all("collector" in p["skill"] and "project-relative" in p["instruction"]
            and "never probe" in p["instruction"] and "preserve explicit" in p["instruction"]
            and "recipe" not in p["instruction"] and p["message"] == m
            for p, m in zip(prompts, messages, strict=True))
        and "project-relative" not in api["instruction"]
    )


def test_preservation_is_not_operation_denial():
    imports = [
        "导入三表，映射列名，不要修改时间。",
        "请勿修改现有数据，请将上传的 CSV 转成独立行情",
        "导入上传的三表，请勿发布",
    ]
    rejected = ["不要修改当前行情", "禁止导入", "取消本次导入", "请先问我", "请勿发布或导入数据"]
    actual = [sent(m, "csv")["instruction"] for m in imports + rejected]
    assert ["recipe" in p for p in actual] == [True] * len(imports) + [False] * len(rejected)


def test_utc_workdays_and_immediate_close():
    requests = [
        sources.intent("生成 SYN 市场 M、T 两只证券从 2026-07-09 起 46 个 UTC 工作日，收盘即时可知。", {}),
        sources.intent("请生成八个 UTC 工作日的合成行情，收盘时就能看到收盘行情", {}),
        sources.intent("generate 42 UTC business days of synthetic prices", {}),
    ]
    assert [r.fields for r in requests] == [
        dict(days=46, start="2026-07-09", symbols=["M", "T"], delay_minutes=0),
        dict(days=8, delay_minutes=0), dict(days=42),
    ]


def test_commas_are_not_always_symbol_lists():
    texts = ["generate synthetic data for 8 days, UTC", "generate synthetic prices, 3 symbols for 9 days",
             "合成标的 001、009，12 个工作日", "synthetic symbols: az, bx, cy for 8 days"]
    values = [sources.intent(text, {}).fields for text in texts]
    assert values == [
        {"days": 8}, {"symbols": ["SYN01", "SYN02", "SYN03"], "days": 9},
        {"symbols": ["001", "009"], "days": 12}, {"days": 8, "symbols": ["az", "bx", "cy"]},
    ]


def test_business_alternatives_do_not_mask_adjacent_paths_or_scripts():
    def allowed(question):
        try:
            return planner._reply(json.dumps({"question": question}), message="请说明当前字段")
        except ValueError:
            return None

    invalid = [
        "请读开盘/收盘价格.csv", "开盘/收盘数据.txt", "请确认日历/节假日口径；python -c print(1)",
        "请核对开盘/收盘口径；$(whoami)", "日历/节假日数据；javascript:alert(1)",
        "路径：D:\\我的文档；成分生效/披露时间", "时间表在 https://host；请确认时区/交易日历。",
        "开盘/收盘与账号 password=abc", "请确认时区/交易日历与邮箱 a@b",
    ]
    assert not [q for q in invalid if allowed(q)] and allowed("请确认开盘/收盘口径？")


def test_current_extension_with_delay_uses_actual_prior():
    base = snapshot()
    changed = snapshot()
    changed.data().bars[0]["close"] += 1
    message = "往后追加六个交易日，同时收盘后 9 分钟可知"
    payload = dict(message=message, source="current", mode="edit", model=dict(model="unit", effort=""))
    valid = sent(message, "current", base=base, mode="edit")
    requests = [sent(m, "current", base=base)["instruction"] for m in (
        "追加5天，收盘后 1500 分钟可知", "追加8天和9天", "追加1天，收盘延迟二十三分钟",
    )]
    assert (
        "append_days=6" in valid["instruction"] and "delay_minutes=9" in valid["instruction"]
        and all("recipe" not in p for p in requests[:2])
        and "delay_minutes=23" in requests[2]
        and "recipe" not in json.loads(planner._prompt(
            payload, inputs.skill(), inputs.Files({}, {}, {}, {}), {"days": 8}, base, prior=changed,
        ))["instruction"]
    )


def test_invalid_quantities_do_not_become_zero_delay():
    texts = ["合成行情，收盘延迟二三分钟", "合成行情，收盘延迟十十分钟", "合成收盘即知又延迟6分钟"]
    base = snapshot()
    delay = sent("收盘延迟二三分钟", "current", base=base, mode="edit")
    data = base.data()
    data.bars.extend([data.bars[0]] * 19992)
    large = sent("追加1天", "current", base=base, mode="edit")
    assert (
        all(sources.intent(text, {}).kind == "clarify" for text in texts)
        and "recipe" not in delay["instruction"] and "recipe" not in large["instruction"]
        and "delay_minutes=0 " in sent("取消延迟", "current", base=snapshot())["instruction"]
    )


def test_past_extension_is_not_a_new_action():
    prior = dict(recipe={"append_days": 3}, days=11, rows=11, symbols=1)
    messages = ["沿用上一步已经追加过的草稿，只把收盘行情的可知时间改为每个交易日收盘后 6 分钟。",
                "在已追加的基础上改收盘延迟六分钟", "继续上次追加后的草稿，收盘后 6 分钟可知"]
    instructions = [sent(m, "current", mode="edit", base=snapshot(), previous=prior)["instruction"] for m in messages]
    assert all("delay_minutes=6 only" in i and "append_days" not in i for i in instructions)
