"""Offline Studio tests using the existing isolated counting command."""
import json

from test_l1_authoring import as_files, boot
from test_l1_bound_edits import INVALID, propose
from test_l1_inference import channel as channel
from test_project_studio import original as original, workspace as workspace


def last(calls):
    return json.loads(calls.read_text().splitlines()[-1])[1]


def test_csv_request_separates_input_from_success(channel, workspace):
    _, client, body, output, calls = channel
    options = dict(mode="new", source="csv", files=as_files(workspace[0]))
    message = "导入上传的合成日线 CSV，保留时间、修订与原始开盘。"
    output.write_text('{"source":"csv","recipe":{"rebuild":true}}')
    response = client.post("/api/studio/production", json=dict(
        action="generate", command_id="echo", payload=body | options | dict(message=message),
    ))
    status, preview = propose(channel, "manual", message, {"rebuild": True}, **options)
    wire = last(calls)
    text = wire["instruction"]
    assert (
        "input only" in text.lower() and "source" in text and "mode" in text
        and "Keep the selected source" not in text
        and "complete success" in text.lower()
        and text.count('"recipe"') == 1
        and json.loads(text.split("Required operation: ")[-1]) == {"recipe": {"rebuild": True}}
    ), text
    assert response.status_code == 422 and response.json()["code"] == INVALID
    assert "preview" not in response.json() and status == "ready" and preview["rows"] == 240
    assert wire["source"] == "csv" and wire["mode"] == "new" and wire["message"] == message
    assert wire["counts"]["bars"] == 240 and "volume" in wire["fields"]["bars"]
    assert len(calls.read_text().splitlines()) == 2 and not boot(client)["releases"]


def test_previous_operation_is_input_not_a_second_delta(channel):
    _, client, _, _, calls = channel
    first = propose(channel, "append-first", "追加五个交易日。", {"append_days": 5})
    delayed = propose(channel, "shift", "仅将收盘可知时间改成收盘后三分钟。",
                      {"delay_minutes": 3}, prior=first[1]["draft_id"])
    wire = last(calls)
    text = wire["instruction"]
    assert (
        "Keep previous changes" not in text and "previous.recipe" in text
        and "already applied" in text and "repeat" in text
        and "append_days" not in text and text.count('"recipe"') == 1
        and json.loads(text.split("Required operation: ")[-1]) == {"recipe": {"delay_minutes": 3}}
    ), text
    assert wire["counts"] == {"bars": 240} and wire["previous"]["recipe"] == {"append_days": 5}
    assert wire["previous"]["rows"] == first[1]["rows"] == delayed[1]["rows"] == 260
    assert delayed[1]["sample"] and all("T16:03" in row["available_at"] for row in delayed[1]["sample"])
    wrong = propose(channel, "bad", "仅修改到收盘后6分钟", {"append_days": 5, "delay_minutes": 6},
                    prior=delayed[1]["draft_id"])
    assert wrong == INVALID
    for days in (2, 5):
        message = f"追加 {days} 个交易日"
        start = propose(channel, f"start-{days}", message, {"append_days": days})
        repeat = propose(channel, f"again-{days}", message, {"append_days": days}, prior=start[1]["draft_id"])
        assert repeat[1]["rows"] == 240 + 8 * days
    assert len(calls.read_text().splitlines()) == 7 and not boot(client)["releases"]
