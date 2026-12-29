"""L1 accepts one complete reply. Diagnostics are public, model output is private."""
import json
import sys

import pytest
from test_l1_inference import channel as channel
from test_project_studio import original as original
from test_project_studio import workspace as workspace

from factorlab.six.authoring import planner


@pytest.mark.parametrize("obj", [
    {"question": "已有 240 行，需要查看哪些字段？"},
    {"recipe": {"days": 62, "symbols": ["A", "B"]}},
])
@pytest.mark.parametrize("lang", ["json", "JSON", ""])
def test_complete_fence_is_equivalent_to_plain_json(obj, lang):
    body = json.dumps(obj, ensure_ascii=False, indent=2)
    assert planner._reply(body) == obj
    assert planner._reply(f"  ```{lang} \r\n{body}\r\n```  \n") == obj


@pytest.mark.parametrize("raw", [
    'Before\n```json\n{"question":"valid"}\n```',
    '```json\n{"question":"valid"}\n```\nAfter',
    '```json\n{"question":"a"}\n```\n```json\n{"question":"b"}\n```',
    '```json\n```json\n{"question":"valid"}\n```\n```',
    '```python\n{"question":"valid"}\n```',
    '```json\n{"question":"valid"}',
    '{"question":"a"}{"question":"b"}',
    '{"question":"a","question":"b"}',
    '```json\n{"recipe":{"days":NaN}}\n```',
    ' ' * (256 * 1024) + '{"question":"valid"}',
    '\ud800', None,
])
def test_ambiguous_or_malformed_envelopes_fail_closed(raw):
    with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_PARSE_FAILED$"):
        planner._reply(raw)


@pytest.mark.parametrize("raw", [
    '[]', 'true', 'null', '{"answer":"bad"}', '{"question":"bad","recipe":{}}',
    '{"recipe":{"days":true}}', '{"recipe":{"days":0}}', '{"recipe":{"command":"x"}}',
    '{"question":"password=PRIVATE_SENTINEL"}', '{"question":"<script>"}',
    '{"question":"file:///PRIVATE_SENTINEL"}', '{"question":"   "}',
])
def test_fences_do_not_weaken_the_domain_or_safety_checks(raw):
    with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_SCHEMA_INVALID$"):
        planner._reply("```json\n" + raw + "\n```")


@pytest.mark.parametrize(("body", "expected"), [
    ('PRIVATE_SENTINEL\n{"question":"a"}', 'CHANNEL_OUTPUT_PARSE_FAILED'),
    ('```json\n{"recipe":{"script":"PRIVATE_SENTINEL"}}\n```', 'CHANNEL_OUTPUT_SCHEMA_INVALID'),
])
def test_rejections_have_safe_stable_receipts_and_require_manual_retry(channel, tmp_path, monkeypatch, body, expected):
    app, client, payload, output, calls = channel
    # Registered custom commands require strict JSON at the transport layer. Exercise
    # the actual CodeBuddy text adapter with an isolated counting executable here.
    stub = tmp_path / "codebuddy"
    stub.write_text(f"""#!{sys.executable}
from pathlib import Path
import json, sys
if sys.argv[1] == '--version':
    print('2.191.6')
else:
    with open({str(calls)!r}, 'a') as out:
        print(json.dumps([sys.argv[1:], json.load(sys.stdin)]), file=out)
    print(Path({str(output)!r}).read_text())
""")
    stub.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    row = next(v for v in client.get("/api/studio/channels").json() if v["provider"] == "CODEBUDDY")
    payload = payload | {"model": dict(mode="cli", provider="CODEBUDDY", model="deepseek-v4.1-flash",
                                      revision=row["revision"], effort="")}
    output.write_text(body)

    def send(key):
        return client.post("/api/studio/production", json={
            "command_id": key, "action": "generate", "payload": payload,
        })

    for _ in range(2):
        reply = send("failed")
        assert reply.status_code == 422
        assert reply.json()["code"] == expected
        assert "PRIVATE_SENTINEL" not in reply.text
    with app.state.studio.registry._db() as db:
        receipt, = db.execute("SELECT response FROM journal WHERE command_id='failed'").fetchone()
        assert json.loads(receipt) == {"error": expected}
        assert db.execute("SELECT state FROM production_calls WHERE command_id='failed'").fetchone()[0] == "failed"
    assert len(calls.read_text().splitlines()) == 1
    args, prompt = json.loads(calls.read_text())
    assert "--effort" not in args and prompt["effort"] == ""
    assert prompt["skill"]["name"] == "factorlab-data"
    output.write_text('```json\n{"question":"请说明要查看的字段。"}\n```')
    answer = send("retry").json()
    assert answer == {"ok": True, "status": "clarify", "answer": "请说明要查看的字段。"}
    assert len(calls.read_text().splitlines()) == 2
    assert not client.get("/api/studio/production").json()["releases"]
