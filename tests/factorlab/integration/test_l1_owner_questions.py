"""Offline Studio command fixture: no provider, real user data or network."""
import json

from test_l1_inference import channel as channel
from test_project_studio import original as original
from test_project_studio import workspace as workspace


def ask(client, body, output, key, question):
    output.write_text(json.dumps({"question": question}))
    response = client.post("/api/studio/production", json=dict(
        action="generate", command_id=key, payload=body,
    ))
    return response.json()


def test_contextual_financial_terms(channel):
    _, client, body, output, calls = channel
    safe = [
        "成分生效/披露时刻如何选择？", "请确认交易日历/节假日口径？",
        "请说明开盘/收盘价格？", "时区/交易日历与币种是否一致？",
    ]
    unsafe = [
        "/开盘/收盘", "开盘/收盘/", "开盘//收盘", "../开盘/收盘", "file:///时区/交易日历",
        "开盘/收盘.txt", "C:/开盘/收盘", "日历/节假日及 https://example.org", "开盘/收盘 与 a/b",
        "开盘/收盘 和 token", "开盘/收盘 <script>", "开盘/收盘 \\home", "开盘/收盘 `run`",
        "请读取路径开盘/收盘", "from开盘/收盘", "开盘/收盘@home",
    ]
    docs = [ask(client, body, output, f"terms-{i}", q) for i, q in enumerate(safe + unsafe)]
    assert (
        all(d.get("status") == "clarify" and d["answer"] == q.replace("/", "、") and "preview" not in d
            for q, d in zip(safe, docs))
        and all(d.get("code") == "CHANNEL_OUTPUT_SCHEMA_INVALID" for d in docs[len(safe):])
        and len(calls.read_text().splitlines()) == len(docs)
    )


def test_schema_pairs_are_scoped_to_the_turn(channel):
    _, client, body, output, calls = channel
    payload = body | dict(source="auto", release="", message="新建 Birch 来源，取本地 JSON 数组 code/day/o/c/v，生成日频采集代码")
    valid = ["本地 JSON 数组字段为 code/day/o/c/v，原始开收价 o/c 与股数 v，如何确认？", "请确认字段 day/o？"]
    invalid = [
        "字段 code/day/o/c/path？", "字段 o/c.txt", "字段 c/o？", "列名 o/c/v/？", "用户目录 o/c",
        "字段 ../o/c", "字段 o/c 及 secret=123", "字段 o/c 和 /Users/private", "字段 o//c",
        "字段 o/c 与 D:\\private", "打开 o/c", "字段 o/c；curl https://localhost", "字段 o/c 及 file:o/c",
    ]
    docs = [ask(client, payload, output, f"columns-{i}", q) for i, q in enumerate(valid + invalid)]
    other = ask(client, body, output, "columns-other", "请确认字段 day/o？")
    assert (
        all(d.get("status") == "clarify" and d["answer"] == q.replace("/", "、")
            for q, d in zip(valid, docs))
        and all(d.get("code") == "CHANNEL_OUTPUT_SCHEMA_INVALID" for d in docs[len(valid):] + [other])
        and len(calls.read_text().splitlines()) == len(docs) + 1
    )


def test_read_only_request_rejects_a_write_plan(channel):
    _, client, body, output, calls = channel
    output.write_text('{"recipe":{"rebuild":true}}')
    prompts = ["这里有那些数据", "请先问我希望修改什么", "选中的行情市场或时区不确定", "取消本次修改"]
    results = [
        client.post("/api/studio/production", json=dict(
            action="generate", command_id=f"read-{n}",
            payload=body | dict(message=m, mode="edit", source="current"),
        )).json()
        for n, m in enumerate(prompts)
    ]
    assert (
        all(r.get("code") == "CHANNEL_OUTPUT_SCHEMA_INVALID" and "preview" not in r for r in results)
        and len(calls.read_text().splitlines()) == len(prompts)
    )
