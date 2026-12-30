"""Synthetic Studio requests with the existing local command fixture."""
import json

from test_l1_authoring import as_files, boot, post, save
from test_l1_bound_edits import INVALID, propose
from test_l1_inference import channel as channel
from test_project_studio import original as original, workspace as workspace


def test_csv_delay_is_an_unsaved_proposal(channel, workspace):
    _, client, _, _, calls = channel
    before = boot(client)
    marker = workspace[0] / "artifacts/current.json"
    original_run = marker.read_bytes()
    result = propose(channel, "proposal-csv", "导入日线文件，调整收盘可知时间", {"delay_minutes": 7},
                     source="csv", mode="new", files=as_files(workspace[0]))
    assert result[0] == "ready", result
    draft = result[1]
    assert draft["rows"] == 240 and draft["sample"]
    assert all("T16:07" in row["available_at"] for row in draft["sample"])
    instruction = json.loads(calls.read_text())[1]["instruction"]
    assert "delay_minutes" in instruction and "rebuild" not in instruction
    assert not boot(client)["releases"]
    first = post(client, "save", save(before, draft))["release"]
    assert first["version"] == "1.0"
    selected = boot(client)
    result = propose(channel, "proposal-clear", "取消延迟", {"delay_minutes": 0},
                     revision=selected["revision"], release=first["release_sha256"])
    assert result[0] == "ready" and all("T16:00" in row["available_at"] for row in result[1]["sample"])
    assert len(boot(client)["releases"]) == 1
    second = post(client, "save", save(selected, result[1]))["release"]
    assert second["version"] == "1.1" and marker.read_bytes() == original_run
    assert len(calls.read_text().splitlines()) == 2


def test_current_proposal_rejects_other_edits(channel, workspace):
    message = "调整收盘可知时间"
    wrong = [
        {"rebuild": True}, {"delay_minutes": 9, "rebuild": True},
        {"delay_minutes": 9, "append_days": 2}, {"delay_minutes": True},
        {"delay_minutes": -1}, {"delay_minutes": 1441}, {"delay_minutes": 9.0},
    ]
    rejected = [propose(channel, f"current-{i}", message, value) for i, value in enumerate(wrong)]
    accepted = propose(channel, "current-ok", message, {"delay_minutes": 9})
    question = propose(channel, "current-question", message, None)
    assert rejected == [INVALID] * len(wrong), [i for i, item in enumerate(rejected) if item != INVALID]
    assert accepted[0] == "ready" and accepted[1]["sample"]
    assert all("T16:09" in row["available_at"] for row in accepted[1]["sample"])
    assert question == ("clarify", {})
    csv = dict(files=as_files(workspace[0]), source="csv", mode="new")
    assert propose(channel, "csv-rebuild", message, {"delay_minutes": 0, "rebuild": True}, **csv) == INVALID
    assert propose(channel, "csv-question", message, None, **csv) == ("clarify", {})
    assert not boot(channel[1])["releases"]
