"""Model prompts stay inside the 32 KiB channel budget by selecting only the flow's reference."""

from __future__ import annotations

import csv
import io
import hashlib
import json

from test_l1_inference import channel as channel, original as original, workspace as workspace
from test_l1_authoring import as_files

from factorlab.project import digest
from factorlab.six.authoring import inputs, planner
from factorlab.six.authoring.inputs import Files

LIMIT = 32 * 1024
TABLES = ("bars", "membership", "sessions", "reports")
SPEC = dict(
    version=1,
    title="样本",
    provider="Fixture",
    description="两条离线记录",
    dependencies=[],
    table="quotes",
    keys=["day"],
    time_column="day",
    expected_rows=2,
    columns=[dict(name="day", type="TEXT"), dict(name="value", type="REAL")],
)
CODE = 'def collect():\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\n'


def _bytes(prompt: dict) -> int:
    text = json.dumps(prompt, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return len(text.encode("utf-8"))


def _last(calls) -> dict:
    return json.loads(calls.read_text().splitlines()[-1])[1]


def _post(c, action, payload, key="call"):
    import uuid

    res = c.post(
        "/api/studio/production",
        json={"command_id": key if key != "call" else uuid.uuid4().hex, "action": action, "payload": payload},
    )
    assert "PRIVATE_SENTINEL" not in res.text
    return res.json()


def test_collector_flow_selects_only_collector_reference(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text(json.dumps({"kind": "collector", "spec": SPEC | {"provider": "ExampleFeed"}, "code": CODE}))
    skill = inputs.skill()
    result = _post(
        c, "generate", body | dict(source="auto", release="", message="新建来源，写一个采集脚本抓取 ExampleFeed 的每日行情")
    )
    assert result.get("status") == "collector_ready"
    sent = _last(calls)
    assert _bytes(sent) < LIMIT
    assert sent["skill"]["name"] == "factorlab-data"
    assert sent["skill"]["sha256"] == skill["sha256"]
    assert "DailyData" in sent["skill"]["instructions"]
    assert "def collect" in sent["skill"]["collector"]
    assert "fields" not in sent["skill"]
    assert "execution_open" not in json.dumps(sent, ensure_ascii=False)


def test_synthetic_provider_flow_keeps_collector_prompt_within_budget(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text(json.dumps({"kind": "collector", "spec": SPEC, "code": CODE}))
    skill = inputs.skill()
    message = "新建来源并采集 Fixture 提供的行情数据"
    result = _post(c, "generate", body | dict(source="auto", release="", message=message))
    assert result.get("status") == "collector_ready"
    sent = _last(calls)
    assert sent["message"] == message
    assert _bytes(sent) < LIMIT
    assert sent["skill"]["sha256"] == skill["sha256"]
    assert "def collect" in sent["skill"]["collector"]
    assert "fields" not in sent["skill"]


def test_long_multibyte_messages_stay_within_budget_without_truncation(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text(json.dumps({"kind": "collector", "spec": SPEC, "code": CODE}))
    skill = inputs.skill()
    prefix = "新建来源并采集 Fixture 提供的行情数据。"
    messages = (
        "为 Fixture 编写采集脚本",
        prefix,
        prefix + "测" * (2400 - len(prefix)),
        prefix + "😀" * (2400 - len(prefix)),
    )
    for index, message in enumerate(messages):
        result = _post(c, "generate", body | dict(source="auto", release="", message=message))
        assert result.get("status") == "collector_ready", result
        sent = _last(calls)
        assert sent["message"] == message
        assert _bytes(sent) < LIMIT
        assert sent["skill"] == {k: skill[k] for k in ("name", "sha256", "instructions", "collector")}
        assert sent["skill"]["sha256"] == digest(inputs.SKILL_FILES)
        for field, path in (("instructions", "SKILL.md"), ("collector", "references/collector.md")):
            assert hashlib.sha256(sent["skill"][field].encode()).hexdigest() == inputs.SKILL_FILES[path]
        assert "fields" not in sent["skill"]
        assert skill["fields"] not in json.dumps(sent, ensure_ascii=False)
        assert sent["model"] == body["model"]["model"] and sent["effort"] == body["model"]["effort"]
        assert sent["source"] == "auto" and sent["mode"] == "new"
        print(json.dumps(dict(case=index, characters=len(message), prompt_bytes=_bytes(sent),
                              skill_pin=sent["skill"]["sha256"], reference_pins=inputs.SKILL_FILES),
                         ensure_ascii=False))


def test_csv_and_edit_flows_use_only_daily_csv_reference(channel, monkeypatch, workspace):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"recipe":{"rebuild":true}}')
    skill = inputs.skill()
    files = as_files(workspace[0])
    result = _post(c, "generate", body | dict(source="csv", files=files, message="导入 CSV 行情"))
    assert result.get("status") == "ready"
    sent = _last(calls)
    assert _bytes(sent) < LIMIT
    assert sent["skill"]["sha256"] == skill["sha256"]
    assert "DailyData" in sent["skill"]["instructions"]
    assert "execution_open" in sent["skill"]["fields"]
    assert "collector" not in sent["skill"]
    payload = body | dict(mode="edit", source="current", message="收盘后 3 分钟才可知")
    errors = []
    for wrong in ({"rebuild": True}, {"delay_minutes": 0}, {"delay_minutes": 3, "append_days": 1}):
        output.write_text(json.dumps({"recipe": wrong}))
        result = _post(c, "generate", payload)
        errors.append((result.get("code"), "preview" in result))
    assert errors == [("CHANNEL_OUTPUT_SCHEMA_INVALID", False)] * 3
    output.write_text(json.dumps({"recipe": {"delay_minutes": 3}}))
    edit = _post(c, "generate", payload)
    assert edit.get("status") == "ready"
    sent = _last(calls)
    assert _bytes(sent) < LIMIT
    assert sent["skill"]["sha256"] == skill["sha256"]
    assert "execution_open" in sent["skill"]["fields"]
    assert "collector" not in sent["skill"]


def test_genuine_oversize_is_rejected_before_any_outbound_request(channel, monkeypatch, workspace):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"recipe":{"rebuild":true}}')
    files = as_files(workspace[0])
    message = "😀" * 2400
    result = _post(c, "generate", body | dict(source="csv", files=files, message=message))
    assert result.get("status") == "ready"
    sent = _last(calls)
    assert sent["message"] == message
    assert _bytes(sent) < LIMIT
    assert sent["skill"]["sha256"] == inputs.skill()["sha256"]
    calls.unlink()
    headers = [("c%02d" % i).ljust(31, "x") for i in range(32)]
    skill = inputs.skill()
    parsed = Files(
        csv={},
        mapping={},
        headers={t: headers for t in ("bars", "membership", "sessions", "reports")},
        counts={t: 400 for t in ("bars", "membership", "sessions", "reports")},
    )
    rename = {(("k%02d" % i).ljust(64, "q")): (("v%02d" % i).ljust(64, "w")) for i in range(32)}
    symbols = [("s%02d" % i).ljust(32, "z") for i in range(32)]
    planner.validate_recipe({"rename": rename, "symbols": symbols})
    previous = {"recipe": {"rename": rename}, "days": 3650, "rows": 20000, "symbols": symbols}
    payload = dict(
        message=message,
        source="csv",
        mode="edit",
        model={"mode": "api", "model": "unit", "effort": "low"},
        confirm_calls=True,
    )
    raw = json.dumps(
        dict(
            instruction=planner.INSTRUCTIONS,
            skill=planner._reference(skill, "csv"),
            message=message,
            source="csv",
            mode="edit",
            model="unit",
            effort="low",
            fields=parsed.headers,
            counts=parsed.counts,
            previous=previous,
        ),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    assert len(raw.encode("utf-8")) > LIMIT
    try:
        planner._prompt(payload, skill, parsed, previous, None, None)
    except ValueError as exc:
        assert str(exc) == "CHANNEL_PROMPT_INVALID"
    else:
        raise AssertionError("oversize prompt was accepted")
    assert not calls.exists()
