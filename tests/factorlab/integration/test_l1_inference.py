"""Real Studio channel adapters, with a private synthetic command in place of a model."""

from __future__ import annotations

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_l1_authoring import as_files, boot, change_volume, post, request
from test_project_studio import client, open_app
from test_project_studio import original as original
from test_project_studio import workspace as workspace

from factorlab.jobs import bridge, channels


@pytest.fixture
def channel(workspace, monkeypatch, tmp_path):
    home = tmp_path / "empty"
    home.mkdir()
    for name in ("HOME", "CODEX_HOME", "PATH"):
        monkeypatch.setenv(name, str(home))
    for name in ("ENABLE_MODEL_CALLS", "CHANNELS_CATALOG", "HTTP_MODELS", "DEMO_AGENT_DIRS"):
        monkeypatch.delenv("FACTORLAB_" + name, raising=False)
    calls = tmp_path / "inputs"
    output = tmp_path / "reply"
    output.write_text('{"recipe":{"days":64}}')
    exe = tmp_path / "test_model"
    exe.write_text(f"""#!{sys.executable}
import json, sys
with open({str(calls)!r},'a') as dst:
    print(json.dumps([sys.argv[1:],json.load(sys.stdin)]), file=dst)
print(open({str(output)!r}).read())
""")
    exe.chmod(0o700)
    file = tmp_path / "commands.json"
    file.write_text(
        json.dumps(
            {
                "commands": [
                    dict(
                        provider="LAB",
                        name="Synthetic",
                        executable=str(exe),
                        args=["{model}", "{effort}"],
                        models=[dict(id="unit", efforts=["low", "high"])],
                        timeout_s=5,
                    )
                ]
            }
        )
    )
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(file))
    app = open_app(workspace)
    with client(app) as c:
        row = next(item for item in c.get("/api/studio/channels").json() if item["provider"] == "LAB")
        summary = c.get("/api/studio/options").json()
        info = dict(
            run_id=summary["run_id"],
            revision=0,
            current=next(v for k, v in summary["releases"].items() if k.startswith("dataset/")),
            local={"revision": ""},
        )
        model = dict(
            mode="command", provider="LAB", revision=row["revision"], model="unit", effort="high"
        )
        body = request(info, model=model, confirm_calls=True, message="请按合成示例调整天数")
        yield app, c, body, output, calls


def test_model_requires_host_and_per_turn_consent_and_uses_the_packaged_skill(channel, monkeypatch):
    app, c, p, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    assert c.get("/api/studio/production").json()["calls_enabled"] is False
    post(c, "generate", p, code="MODEL_CALLS_DISABLED")
    assert not calls.exists()
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    post(c, "generate", p | dict(confirm_calls=False), code="MODEL_CONFIRMATION_REQUIRED")
    for field, value, error in (
        ("revision", "0" * 64, "CHANNEL_REVISION_STALE"),
        ("effort", "bogus", "CHANNEL_EFFORT_UNAVAILABLE"),
        ("model", "bogus", "CHANNEL_MODEL_UNAVAILABLE"),
    ):
        post(c, "generate", p | dict(model=p["model"] | {field: value}), code=error)
    assert not calls.exists()
    doc = post(c, "generate", p, "generate-1")
    assert doc["preview"]["rows"] == 256
    assert post(c, "generate", p, "generate-1") == doc
    assert len(calls.read_text().splitlines()) == 1
    args, prompt = json.loads(calls.read_text())
    assert args == ["unit", "high"]
    assert prompt["model"] == "unit" and prompt["effort"] == "high"
    assert prompt["skill"]["name"] == "factorlab-data"
    assert prompt["message"] == p["message"]
    assert "DailyData" in prompt["skill"]["instructions"]
    assert "execution_open" in prompt["skill"]["fields"]
    assert str(app.state.studio.project.root) not in str(prompt)
    assert "days" in prompt["instruction"] and "240" not in str(prompt["message"])
    output.write_text('{"question":"需要延迟几分钟？"}')
    q = p | {"prior": doc["preview"]["draft_id"], "message": "修改可知时间"}
    result = post(c, "generate", q)
    assert result["status"] == "clarify" and result["answer"] == "需要延迟几分钟？"
    assert "preview" not in result
    second = json.loads(calls.read_text().splitlines()[-1])[1]
    assert second["previous"]["recipe"]["days"] == 64 and p["message"] not in str(second)
    assert len(boot(c)["releases"]) == 0


def test_default_host_allows_generate_without_env(channel, monkeypatch):
    _, c, p, _, calls = channel
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS", raising=False)
    assert c.get("/api/studio/production").json()["calls_enabled"] is True
    doc = post(c, "generate", p, "default-on")
    assert doc["preview"]["rows"] == 256
    assert post(c, "generate", p, "default-on") == doc
    assert len(calls.read_text().splitlines()) == 1


def test_model_receives_no_csv_rows_script_or_unapproved_fields(channel, monkeypatch, workspace):
    _, c, p, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    files = as_files(workspace[0])
    change_volume(files, 91432582)
    output.write_text('{"recipe":{"rebuild":true}}')
    res = post(c, "generate", p | dict(source="csv", files=files))
    assert res["preview"]["rows"] == 240
    payload = json.loads(calls.read_text())[1]
    assert "91432582" not in str(payload) and "def build() ->" not in payload["message"]
    assert "sid" in payload["fields"]["bars"] and "files" not in payload
    post(c, "generate", p | dict(message="api_key=PRIVATE_SENTINEL"), code="PRODUCTION_INPUT_INVALID")
    assert len(calls.read_text().splitlines()) == 1


def test_bad_proposals_are_never_saved_or_executed(channel, monkeypatch):
    _, c, p, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    for index, body in enumerate(
        (
            '{"recipe":{"script":"PRIVATE_SENTINEL"}}',
            '{"recipe":{"days":true}}',
            '{"question":"PRIVATE_SENTINEL","recipe":{}}',
            '{"recipe":{"days":0}}',
            '{"recipe":{"days":61,"days":62}}',
            '{"recipe":{"append_days":5,"days":60}}',
            '{"recipe":{"days":NaN}}',
            "[]",
            "not json",
        )
    ):
        output.write_text(body)
        response = c.post(
            "/api/studio/production", json=dict(command_id=f"bad-{index}", action="generate", payload=p)
        )
        assert response.status_code == 422 and "PRIVATE_SENTINEL" not in response.text
    assert not boot(c)["releases"]


def test_cancel_during_call_discards_reply_and_does_not_charge_twice(channel, monkeypatch):
    app, c, p, _, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    start, finish = threading.Event(), threading.Event()
    invoke = channels.invoke

    def block(profile, text):
        start.set()
        assert finish.wait(20)
        return invoke(profile, text)

    monkeypatch.setattr(channels, "invoke", block)
    cancel = dict(run_id=p["run_id"], target="slow")
    with ThreadPoolExecutor(max_workers=2) as pool:
        job = pool.submit(post, c, "generate", p, "slow")
        try:
            assert start.wait(10)
            post(c, "generate", p, "slow", "PRODUCTION_UNKNOWN")
            assert post(c, "cancel", cancel, "stop")["status"] == "cancelled"
            assert post(c, "cancel", cancel, "stop")["status"] == "cancelled"
        finally:
            finish.set()
        assert job.result()["status"] == "cancelled"
    assert post(c, "generate", p, "slow")["status"] == "cancelled"
    assert len(calls.read_text().splitlines()) == 1
    assert boot(c)["releases"] == []


def test_compatible_uses_confirmed_endpoint_and_effort(channel, monkeypatch):
    _, c, p, _, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setenv("FACTORLAB_HTTP_MODELS", '{"LOCAL":[{"id":"lab","efforts":["high"]}]}')
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:34212/v1")
    monkeypatch.delenv("FACTORLAB_LOCAL_API_KEY", raising=False)
    rows = c.get("/api/studio/channels").json()
    ch = next(i for i in rows if i["provider"] == "LOCAL")
    params = dict(
        provider="LOCAL", mode="compatible", model="lab", effort="high", revision=ch["revision"]
    )
    seen = []

    def trusted_stub(scheme, host, port, path, headers, body, timeout):
        assert (scheme, host, port, path) == ("http", "127.0.0.1", 34212, "/v1/chat/completions")
        seen.append(json.loads(body))
        return json.dumps({"choices": [{"message": {"content": '{"recipe":{"days":63}}'}}]}).encode()

    monkeypatch.setattr(bridge, "_post_json", trusted_stub)
    r = post(c, "generate", p | dict(model=params))
    assert r["preview"]["days"] == 63 and not calls.exists()
    assert seen[0]["model"] == "lab" and seen[0]["reasoning_effort"] == "high"
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:34213/v1")
    post(c, "generate", p | dict(model=params), code="CHANNEL_REVISION_STALE")
    assert len(seen) == 1


@pytest.mark.parametrize(("provider", "executable"), [("CODEX", "codex"), ("CODEBUDDY", "codebuddy")])
def test_installed_adapter_receives_choice_and_no_tools(
    channel, tmp_path, monkeypatch, provider, executable
):
    """A counting synthetic process, never a personal model launcher."""
    from test_agent_settings import payload as changed
    from test_project_studio import send

    _, c, p, _, _ = channel
    folder = tmp_path / "bin"
    folder.mkdir()
    marker = tmp_path / "selected.jsonl"
    version = tmp_path / "versions"
    stub = folder / executable
    stub.write_text(f"""#!{sys.executable}
import json, sys
from pathlib import Path
if sys.argv[1]=='--version':
    Path({str(version)!r}).write_text('probe')
    print('codex-cli 2.3.4' if {provider!r}=='CODEX' else '2.3.4')
    raise SystemExit()
with open({str(marker)!r},'a') as f:
    print(json.dumps([sys.argv[1:],json.load(sys.stdin)]),file=f)
answer=json.dumps({{"recipe":{{"days":68}}}})
if '-o' in sys.argv:
    Path(sys.argv[sys.argv.index('-o')+1]).write_text(answer)
else:
    print(answer)
""")
    stub.chmod(0o700)
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setenv(
        "FACTORLAB_CHANNELS_CATALOG", json.dumps({provider: [dict(id="l1-unit", efforts=["high"])]})
    )
    row = next(r for r in c.get("/api/studio/channels").json() if r["provider"] == provider)
    model = dict(mode="cli", provider=provider, revision=row["revision"], model="l1-unit", effort="high")
    p = p | dict(model=model)
    post(c, "generate", p | dict(confirm_calls=False), code="MODEL_CONFIRMATION_REQUIRED")
    send(c, changed(c, provider, enabled=False), "enable", "agents", "off")
    post(c, "generate", p, code="AGENT_DISABLED")
    assert not marker.exists() and not version.exists()
    send(c, changed(c, provider, enabled=True), "enable", "agents", "on")
    reply = post(c, "generate", p, "confirmed")
    assert reply["preview"]["days"] == 68 and version.exists()
    assert post(c, "generate", p, "confirmed") == reply
    (line,) = marker.read_text().splitlines()
    args, content = json.loads(line)
    assert args[args.index("--model") + 1] == "l1-unit"
    assert content["skill"]["name"] == "factorlab-data"
    if provider == "CODEX":
        assert 'model_reasoning_effort="high"' in args
        assert "read-only" in args and "features.shell_tool=false" in args
    else:
        assert args[args.index("--effort") + 1] == "high"
        assert args[args.index("--tools") + 1] == "" and "--no-session-persistence" in args
