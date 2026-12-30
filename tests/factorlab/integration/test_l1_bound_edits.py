"""Exercise bound operations through Studio using the offline synthetic command fixture."""
import json

from test_l1_authoring import as_files
from test_l1_inference import channel as channel
from test_project_studio import original as original, workspace as workspace


def propose(channel, key, message, recipe, **options):
    _, client, body, output, calls = channel
    payload = body | dict(mode="edit", source="current", message=message) | options
    output.write_text(json.dumps({"recipe": recipe} if recipe is not None else {"question": "请补充范围。"}))
    response = client.post("/api/studio/production", json=dict(
        command_id=key, action="generate", payload=payload,
    ))
    doc = response.json()
    if response.status_code == 422 and "preview" not in doc:
        return doc.get("code")
    return doc.get("status"), doc.get("preview", {})


INVALID = "CHANNEL_OUTPUT_SCHEMA_INVALID"


def test_bound_copy(channel):
    results = [propose(channel, f"copy-{i}", "复制选中的合成行情作为独立副本", value, mode="new")
               for i, value in enumerate([{"delay_minutes": 4}, {"append_days": 2}, {"rebuild": False},
                                          {"rebuild": True, "delay_minutes": 0}, {"rebuild": True}])]
    assert results[:4] == [INVALID] * 4 and results[4][0] == "ready" and results[4][1]["rows"] == 240


def test_append_and_prior_delta(channel):
    wrong = [{"rebuild": True}, {"append_days": 4}, {"append_days": 5, "delay_minutes": 2}]
    results = [propose(channel, f"extra-{i}", "追加五个交易日。", value) for i, value in enumerate(wrong)]
    accepted = propose(channel, "append-valid", "追加五个交易日。", {"append_days": 5, "rebuild": True})
    follow = "沿用已追加的草稿，只调整为收盘后4分钟可知。"
    key = accepted[1]["draft_id"] if accepted[0] == "ready" else ""
    delay = propose(channel, "only-delay", follow, {"delay_minutes": 4}, prior=key)
    combined = "追加五个交易日，同时收盘后4分钟可知"
    partial = propose(channel, "missing-append", combined, {"delay_minutes": 4})
    both = propose(channel, "both", combined, {"delay_minutes": 4, "append_days": 5})
    question = propose(channel, "ask", combined, None)
    assert (
        results == [INVALID] * 3 and accepted[1]["rows"] == 260 and partial == INVALID
        and delay[0] == both[0] == "ready" and delay[1]["rows"] == both[1]["rows"] == 260
        and all("T16:04" in row["available_at"] for row in delay[1]["sample"])
        and question == ("clarify", {}) and not channel[1].get("/api/studio/production").json()["releases"]
    )


def test_csv_bound_import(channel, workspace):
    files = as_files(workspace[0])
    msg = "请原样导入三张 CSV，保留时区、全部修订和原始开盘价。"

    def csv(key, value, text=msg):
        return propose(channel, key, text, value, files=files, mode="new", source="csv")

    wrong = [csv("csv-wrong", {"rebuild": True, "delay_minutes": 4}),
             csv("csv-delay", {"delay_minutes": 4}),
             csv("csv-false", {"rebuild": False}),
             csv("csv-change", {"rebuild": True}, "导入并将收盘可知时间延迟四分钟")]
    plain = csv("csv-original", {"rebuild": True})
    explicit = csv("csv-explicit", {"delay_minutes": 4}, "导入并将收盘可知时间延迟四分钟")
    unknown = csv("csv-ask", None, "市场与时区不确定")
    files[0]["content"] = files[0]["content"].replace("volume", "shares", 1)
    mapping = {"rename": {"shares": "volume"}}
    mapped = csv("csv-map", mapping, "导入并映射 shares 为 volume，保留修订")
    changed = csv("csv-mix", mapping | {"delay_minutes": 1}, "导入并映射 shares 为 volume，保留修订")
    assert (
        wrong == [INVALID] * 4 and changed == INVALID and unknown == ("clarify", {})
        and plain[0] == explicit[0] == mapped[0] == "ready"
        and all("T16:04" in row["available_at"] for row in explicit[1]["sample"])
        and not channel[1].get("/api/studio/production").json()["releases"]
    )


def test_csv_close_immediacy_binds_zero_only_when_requested(channel, workspace):
    import csv
    import io

    files = as_files(workspace[0])
    bars = next(item for item in files if item["name"] == "bars.csv")
    reader = csv.DictReader(io.StringIO(bars["content"].lstrip("\ufeff")))
    delayed = io.StringIO()
    writer = csv.DictWriter(delayed, fieldnames=reader.fieldnames)
    writer.writeheader()
    for row in reader:
        row["available_at"] = row["bar_end"].replace("T16:00", "T16:08")
        writer.writerow(row)
    bars["content"] = delayed.getvalue()
    opts = dict(source="csv", mode="new", files=files)
    explicit = [
        "导入我上传的三张 CSV，把收盘可知时间改为收盘即时可知，其他保持不变。",
        "导入，收盘即可知", "导入，收盘时立即可知", "导入，取消延迟",
        "导入，收盘后零分钟可知", "导入，延迟 0 分钟", "Import CSV with no delay",
    ]
    preserve = [
        "立即导入，原样保留", "导入，不要改成收盘即时可知，保留原时间",
        "不要取消延迟，原样导入", "导入，别改成收盘后0分钟可知", "Import CSV, do not remove delay",
    ]
    errors = []
    for i, message in enumerate(explicit + preserve):
        zero = message in explicit
        valid = {"delay_minutes": 0} if zero else {"rebuild": True}
        wrong = {"rebuild": True} if zero else {"delay_minutes": 0}
        bad = propose(channel, f"reject-{i}", message, wrong, **opts)
        result = propose(channel, f"apply-{i}", message, valid, **opts)
        instruction = json.loads(channel[-1].read_text().splitlines()[-1])[1]["instruction"]
        expected = "T16:00" if zero else "T16:08"
        if (bad != INVALID or result[0] != "ready" or result[1]["rows"] != 240
                or not result[1]["sample"] or json.dumps({"recipe": valid}) not in instruction
                or not all(expected in row["available_at"] and "T16:00" in row["bar_end"]
                           for row in result[1]["sample"])):
            errors.append((message, result[0], bad == INVALID))
    nonzero = propose(channel, "wrong-positive", explicit[0], {"delay_minutes": 4}, **opts)
    assert not errors and nonzero == INVALID and not channel[1].get("/api/studio/production").json()["releases"], errors
