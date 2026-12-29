"""Engineering tests of authorization, context minimization and in-flight cancellation.

These use controlled local fixtures. Real CodeBuddy acceptance runs separately.
"""

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from test_agent_settings import payload as changed
from test_assistant_dialogue import confirm, draft, post, request
from test_assistant_scope import LAYERS, URL, meta
from test_l1_inference import channel
from test_project_studio import original, send, workspace

from factorlab.jobs import bridge, channels
from factorlab.six.assistant import scope

# Pytest discovers these shared synthetic fixtures from each test module.
__all__ = ["channel", "original", "workspace"]

ENABLED = "FACTORLAB_ENABLE_MODEL_CALLS"


def test_model_knows_studio_can_preview_unchanged_settings_as_a_draft(channel):
    _, c, profile, output, calls = channel
    m = meta(c, "L3")
    data = request(m, "保持当前配置不变，直接生成草稿。", model=profile["model"], confirm_calls=True)
    output.write_text('{"patch":{"keep":true}}')
    result = post(c, "generate", data)
    assert result["preview"]["config"] == m["initial"]
    prompt = json.loads(calls.read_text())[1]
    assert "draft" in prompt["instruction"] and '"keep":true' in prompt["instruction"]
    assert "plugin" not in prompt["current"]["params"]


@pytest.mark.parametrize(
    "layer,changes",
    [
        ("L2", {"params": {"lookback": 3}}),
        ("L3", {"params": {"ridge": 0.1}}),
        ("L4", {"params": {"count": 1}}),
        ("L5", {"fee_bps": 7, "slippage_bps": 0}),
    ],
)
def test_confirm_each_turn_and_send_only_the_disclosed_context(channel, monkeypatch, layer, changes):
    app, c, profile, output, calls = channel
    m = meta(c, layer)
    p = request(m, "只按授权更改，测试消息甲", model=profile["model"], confirm_calls=True)
    monkeypatch.setenv(ENABLED, "0")
    post(c, "generate", p, code="MODEL_CALLS_DISABLED")
    monkeypatch.setenv(ENABLED, "1")
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", "[]")
    post(c, "generate", p, code="MODEL_CALLS_DISABLED")
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS")
    post(c, "generate", p | {"confirm_calls": False}, code="MODEL_CONFIRMATION_REQUIRED")
    post(c, "generate", {k: v for k, v in p.items() if k != "confirm_calls"}, code="INVALID_COMMAND")
    for key, value, error in (
        ("revision", "0" * 64, "CHANNEL_REVISION_STALE"),
        ("effort", "bogus", "CHANNEL_EFFORT_UNAVAILABLE"),
        ("model", "bogus", "CHANNEL_MODEL_UNAVAILABLE"),
    ):
        post(c, "generate", p | {"model": p["model"] | {key: value}}, code=error)
    for msg in (
        "api_key=PRIVATE_SENTINEL",
        "read /tmp/example.py",
        "开启自动角色",
        "实盘下单",
        "执行 SQL 删除表",
        "运行脚本",
        "访问其他项目",
    ):
        post(c, "generate", p | {"message": msg}, code="ASSISTANT_INPUT_INVALID")
    assert not calls.exists()
    output.write_text(json.dumps({"patch": changes | {"name": "Confidential title"}}))
    first = post(c, "generate", p, "first")
    assert post(c, "generate", p, "first") == first
    d = first["preview"]
    assert d["config"]["name"] == "Confidential title"
    assert d["config"] == m["initial"] | {"name": "Confidential title"} | (
        changes if layer == "L5" else {"params": m["initial"]["params"] | changes["params"]}
    )
    q = p | {"message": "现在呢", "prior": d["draft_id"]}
    post(c, "generate", q | {"confirm_calls": False}, code="MODEL_CONFIRMATION_REQUIRED")
    output.write_text('{"question":"请明确要保留哪些参数？"}')
    answer = post(c, "generate", q, "query")
    assert answer == {"ok": True, "status": "clarify", "answer": "请明确要保留哪些参数？"}
    assert post(c, "generate", q, "query") == answer
    post(c, "start", confirm(m, d), code="ASSISTANT_INVALID_DRAFT")
    output.write_text('{"patch":{"restore":true,"name":"Rollback"}}')
    final = post(c, "generate", q | {"message": "恢复并改名"}, "last")["preview"]
    assert final["config"] == m["initial"] | {"name": "Rollback"}
    rows = [json.loads(x) for x in calls.read_text().splitlines()]
    assert len(rows) == 3
    for args, prompt in rows:
        assert args == ["unit", "high"] and prompt["layer"] == layer
        skill = prompt["skill"]
        assert skill["name"] == m["skill"]["name"]
        assert hashlib.sha256(skill["instructions"].encode()).hexdigest() == m["skill"]["sha256"]
        assert prompt["model"] == "unit" and prompt["effort"] == "high"
        for secret in (
            str(app.state.studio.project.root),
            m["run_id"],
            m["binding"],
            "Confidential title",
            app.state.studio.options["project_id"],
            d["draft_id"],
            d["digest"],
        ):
            assert secret not in str(prompt)
        assert not {"source", "project", "roles", "history", "ledger", "name"}.intersection(prompt)
        assert not {"name", "strategy", "strategy_sha", "design", "profile_id"}.intersection(
            prompt["current"]
        )
    assert "测试消息甲" not in str(rows[1:])
    if layer == "L5":
        assert rows[1][1]["current"]["fee_bps"] == 7
    else:
        assert rows[1][1]["current"]["params"] == changes["params"]
        assert rows[1][1]["allowed"]["choices"] == m["catalog"][0]["choices"]
    assert not c.get("/api/studio/jobs").json() and not c.get("/api/studio/books").json()
    with app.state.studio.registry._db() as db:
        audit = db.execute(
            "SELECT model, skill, prompt_sha, state FROM assistant_calls "
            "WHERE prompt_sha IS NOT NULL ORDER BY rowid"
        ).fetchall()
        assert [r["state"] for r in audit] == ["ready", "clarify", "ready"]
        assert all(
            json.loads(r["model"]) == p["model"]
            and r["skill"] == m["skill"]["sha256"]
            and len(r["prompt_sha"]) == 64
            for r in audit
        )
        log = "\n".join(db.iterdump())
        for text in (p["message"], answer["answer"], "Confidential title"):
            assert text not in log and json.dumps(text)[1:-1] not in log


def test_default_host_allows_one_assistant_call_without_env(channel, monkeypatch):
    _, c, profile, output, calls = channel
    monkeypatch.delenv(ENABLED, raising=False)
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS", raising=False)
    m = meta(c, "L2")
    output.write_text(json.dumps({"patch": {"name": "默认允许"}}))
    p = request(m, "默认允许测试", model=profile["model"], confirm_calls=True)
    result = post(c, "generate", p, "default-on")
    assert result["preview"]["config"]["name"] == "默认允许"
    assert len(calls.read_text().splitlines()) == 1


@pytest.mark.parametrize("layer", LAYERS)
def test_native_agent_must_be_enabled_and_authorized(channel, monkeypatch, tmp_path, layer):
    _, c, _, _, _ = channel
    exe = tmp_path / "bin/codebuddy"
    exe.parent.mkdir()
    trace = tmp_path / "count"
    exe.write_text(f"""#!{sys.executable}
import sys, json

with open({str(trace)!r}, "a") as f:
    print(json.dumps(sys.argv[1:]), file=f)
if sys.argv[1:] == ["--version"]:
    print("2.8.0")
else:
    assert json.load(sys.stdin)["layer"] == {layer!r}
    print(json.dumps({{"patch":{{"name":"Verified"}}}}))
""")
    exe.chmod(0o700)
    monkeypatch.setenv(ENABLED, "1")
    monkeypatch.setenv(
        "FACTORLAB_CHANNELS_CATALOG", '{"CODEBUDDY":[{"id":"fixture","efforts":["high"]}]}'
    )

    def selection():
        row = next(r for r in c.get("/api/studio/channels").json() if r["provider"] == "CODEBUDDY")
        return {
            "mode": "cli",
            "model": "fixture",
            "effort": "high",
            "provider": "CODEBUDDY",
            "revision": row["revision"],
        }

    m = meta(c, layer)
    post(c, "generate", request(m, model=selection(), confirm_calls=True), code="CHANNEL_NOT_INSTALLED")
    monkeypatch.setenv("PATH", str(exe.parent))
    payload = request(m, model=selection(), confirm_calls=True)
    send(c, changed(c, "CODEBUDDY", enabled=False), "enable", "agents", "off")
    post(c, "generate", payload, code="AGENT_DISABLED")
    assert not trace.exists()
    send(c, changed(c, "CODEBUDDY", enabled=True), "enable", "agents", "on")
    ready = post(c, "generate", payload, "native")
    assert ready["preview"]["config"] == m["initial"] | {"name": "Verified"}
    assert post(c, "generate", payload, "native") == ready
    (argv,) = [json.loads(line) for line in trace.read_text().splitlines() if "--print" in line]
    assert argv[argv.index("--model") + 1] == "fixture" and argv[argv.index("--effort") + 1] == "high"
    assert argv[argv.index("--tools") + 1] == "" and "--no-session-persistence" in argv


@pytest.mark.parametrize("layer", LAYERS)
def test_bad_model_edits_never_fall_through_or_launch(channel, monkeypatch, layer):
    _, c, profile, output, calls = channel
    monkeypatch.setenv(ENABLED, "1")
    m = meta(c, layer)
    payload = request(m, model=profile["model"], confirm_calls=True)
    invalid = [
        '{"patch":{"name":"Nice","script":"PRIVATE_SENTINEL"}}',
        '{"patch":{}}',
        '{"patch":{"name":"Yes"},"question":"No"}',
        '{"patch":{"name":"a","name":"b"}}',
        '{"patch":{"restore":1}}',
        '{"question":"<script>PRIVATE_SENTINEL</script>"}',
        '{"patch":{"profile_id":"automatic"}}',
        '{"patch":{"confirm_calls":true}}',
        '{"patch":{"keep":true,"other":1}}',
        '{"patch":{"name":" "}}',
        "[]",
        "not-json",
    ]
    if layer == "L5":
        invalid += [
            '{"patch":{"initial_cash":true}}',
            '{"patch":{"fee_bps":"7"}}',
            '{"patch":{"symbols":[false]}}',
            '{"patch":{"frequency":"1m"}}',
            '{"patch":{"benchmark":"B"}}',
            '{"patch":{"strategy":"fake"}}',
        ]
    else:
        (key,) = m["catalog"][0]["choices"]
        invalid += [json.dumps({"patch": {"params": {key: value}}}) for value in ("1", True, None, 999)]
        invalid += [
            '{"patch":{"params":{"plugin":"foreign"}}}',
            '{"patch":{"unlock":["unknown"]}}',
            '{"patch":{"budget":true}}',
            '{"patch":{"min_delta":NaN}}',
            '{"patch":{"design":{"roles":{}}}}',
            '{"patch":{"seed":9007199254740992}}',
        ]
    for n, raw in enumerate(invalid):
        output.write_text(raw)
        res = c.post(URL, json={"action": "generate", "command_id": f"invalid-{n}", "payload": payload})
        assert res.status_code == 422 and "PRIVATE_SENTINEL" not in res.text, res.text
        assert res.json()["code"] in {
            "CHANNEL_OUTPUT_INVALID",
            "INVALID_COMMAND",
            "INVALID_PARAMS",
            "INVALID_CONFIG",
            "INVALID_PLAN",
        }
    assert len(calls.read_text().splitlines()) == len(invalid)
    assert not c.get("/api/studio/jobs").json() and not c.get("/api/studio/books").json()


@pytest.mark.parametrize("layer", LAYERS)
def test_cancel_before_or_during_call_and_unknown_result(channel, monkeypatch, layer):
    _, c, profile, output, calls = channel
    monkeypatch.setenv(ENABLED, "1")
    m = meta(c, layer)
    old = draft(c, m, "使用当前配置")
    p = request(m, prior=old["draft_id"], model=profile["model"], confirm_calls=True)
    output.write_text('{"patch":{"name":"Late answer"}}')
    cancel = {"run_id": m["run_id"], "target": "early"}
    post(c, "cancel", cancel)
    assert post(c, "generate", p, "early")["status"] == "cancelled" and not calls.exists()
    entered, release = Event(), Event()
    invoke = channels.invoke

    def hold(*args):
        entered.set()
        assert release.wait(30)
        return invoke(*args)

    monkeypatch.setattr(channels, "invoke", hold)
    with ThreadPoolExecutor(2) as pool:
        task = pool.submit(post, c, "generate", p, "slow")
        try:
            assert entered.wait(5)
            post(c, "generate", p, "slow", "ASSISTANT_UNKNOWN")
            post(c, "generate", p, "sibling", "ASSISTANT_INVALID_DRAFT")
            post(c, "start", confirm(m, old), code="ASSISTANT_INVALID_DRAFT")
            stop = cancel | {"target": "slow"}
            assert post(c, "cancel", stop, "stop")["status"] == "cancelled"
            assert post(c, "cancel", stop, "stop")["status"] == "cancelled"
        finally:
            release.set()
        assert task.result()["status"] == "cancelled"
    assert post(c, "generate", p, "slow")["status"] == "cancelled"
    assert len(calls.read_text().splitlines()) == 1

    def timeout(*args):
        raise ValueError("CHANNEL_TIMEOUT")

    monkeypatch.setattr(channels, "invoke", timeout)
    post(c, "generate", p, "failed", "CHANNEL_TIMEOUT")
    monkeypatch.setattr(channels, "invoke", invoke)
    post(c, "generate", p, "failed", "CHANNEL_TIMEOUT")
    assert len(calls.read_text().splitlines()) == 1


@pytest.mark.parametrize("effort", ["high", ""])
def test_compatible_pin_and_effort(channel, monkeypatch, effort):
    _, c, _, _, calls = channel
    monkeypatch.setenv(ENABLED, "1")
    monkeypatch.setenv("FACTORLAB_HTTP_MODELS", '{"LOCAL":[{"id":"lab","efforts":["high"]}]}')
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:34212/v1")
    if effort:
        monkeypatch.delenv("FACTORLAB_LOCAL_API_KEY", raising=False)
    else:
        monkeypatch.setenv("FACTORLAB_LOCAL_API_KEY", "synthetic-only")
    ch = next(i for i in c.get("/api/studio/channels").json() if i["provider"] == "LOCAL")
    model = {
        "provider": "LOCAL",
        "mode": "compatible",
        "model": "lab",
        "effort": effort,
        "revision": ch["revision"],
    }
    seen = []

    def http(scheme, host, port, path, headers, body, timeout):
        assert (scheme, host, port, path) == ("http", "127.0.0.1", 34212, "/v1/chat/completions")
        assert headers.get("Authorization") == (None if effort else "Bearer synthetic-only")
        assert b"synthetic-only" not in body
        seen.append(json.loads(body))
        return json.dumps({"choices": [{"message": {"content": '{"patch":{"budget":2}}'}}]}).encode()

    monkeypatch.setattr(bridge, "_post_json", http)
    p = request(meta(c), model=model, confirm_calls=True)
    assert post(c, "generate", p)["preview"]["config"]["budget"] == 2
    assert seen[0]["model"] == "lab"
    if effort:
        assert seen[0]["reasoning_effort"] == "high"
    else:
        assert "reasoning_effort" not in seen[0]
    assert json.loads(seen[0]["messages"][1]["content"])["skill"]["name"] == "factorlab-factors"
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:34213/v1")
    post(c, "generate", p, code="CHANNEL_REVISION_STALE")
    assert len(seen) == 1 and not calls.exists()


def test_failed_skill_verification_blocks_calls_and_start(channel, monkeypatch, tmp_path):
    _, c, profile, _, calls = channel
    monkeypatch.setenv(ENABLED, "1")
    m = meta(c)
    d = draft(c, m, "使用当前配置")
    package = tmp_path / "site-packages/factorlab"
    monkeypatch.setattr(scope, "__file__", str(package / "six/assistant/scope.py"))
    md = package / "layer_skills/factorlab-factors/SKILL.md"
    md.parent.mkdir(parents=True)
    md.write_text("altered")
    p = request(m, model=profile["model"], confirm_calls=True)
    assert c.get(URL + "?layer=L2").json()["code"] == "ASSISTANT_SKILL_UNAVAILABLE"
    post(c, "generate", p, code="ASSISTANT_SKILL_UNAVAILABLE")
    post(c, "start", confirm(m, d), code="ASSISTANT_SKILL_UNAVAILABLE")
    assert not calls.exists()
