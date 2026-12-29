"""Confirm/submit recovery, session lifetime and input boundaries."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from test_assistant_dialogue import confirm, draft, post, request
from test_assistant_scope import LAYERS, URL, meta
from test_l1_inference import channel
from test_project_studio import client, open_app, original, workspace

from factorlab.jobs import channels
from factorlab.six.assistant import planner, recipes

# Pytest discovers these shared synthetic fixtures from each test module.
__all__ = ["channel", "original", "workspace"]


@pytest.mark.parametrize("layer", LAYERS)
def test_public_receipts_link_confirmation_to_exactly_one_execution(workspace, layer):
    app = open_app(workspace)
    with client(app) as c:
        m = meta(c, layer)
        d = draft(c, m, "使用当前配置")
        p = confirm(m, d)
        r = post(c, "start", p, "approved")
        records = c.get("/api/studio/records").json()
        (accepted,) = [x for x in records if x["command_id"] == "approved"]
        (actual,) = [x for x in records if x["action"] == "start"]
        assert actual["object_id"] == r.get("account_id", r.get("run_id"))
        assert accepted["action"] == "confirm" and accepted["object_id"] == actual["command_id"]
        assert post(c, "start", p, "approved") == r
        post(c, "start", p, "two", "ASSISTANT_INVALID_DRAFT")
    with client(open_app(workspace)) as new_session:
        post(new_session, "start", p, "approved", "ASSISTANT_SCOPE")
        post(new_session, "start", p, code="ASSISTANT_INVALID_DRAFT")
        assert len(new_session.get("/api/studio/" + actual["resource"]).json()) == 1


@pytest.mark.parametrize("layer", LAYERS)
def test_length_duplicate_json_and_local_binding(workspace, layer):
    with client(open_app(workspace)) as c:
        m = meta(c, layer)
        payload = request(m)
        assert draft(c, m, "使用当前配置".ljust(2400))["config"] == m["initial"]
        post(c, "generate", request(m, "使用当前配置".ljust(2401)), code="INVALID_COMMAND")
        for key, value, code in (
            ("revision", "expired", "CHANNEL_REVISION_STALE"),
            ("model", "other", "CHANNEL_MODEL_UNAVAILABLE"),
            ("effort", "high", "CHANNEL_EFFORT_UNAVAILABLE"),
            ("mode", "manual", "INVALID_PROFILE"),
        ):
            post(c, "generate", payload | {"model": payload["model"] | {key: value}}, code=code)
        assert c.post(URL, json={"value": "x" * 1048576}).status_code == 413
        bad = b'{"action":"generate","payload":{"confirm_calls":false,"confirm_calls":true},"command_id":"consent"}'
        assert (
            c.post(URL, content=bad, headers={"content-type": "application/json"}).json()["code"]
            == "INVALID_COMMAND"
        )
        assert c.post(URL, content=b"x").status_code == 415
        assert c.get("/api/studio/jobs").json() == c.get("/api/studio/books").json() == []


def test_lost_inner_receipt_never_recreates_a_book(workspace, monkeypatch):
    app = open_app(workspace)
    runtime = app.state.studio
    with client(app) as c:
        m = meta(c, "L5")
        d = draft(c, m, "初始资金 1000")
        p = confirm(m, d)
        original_command = runtime.books.command

        def interrupt(*args):
            receipt = original_command(*args)
            assert receipt["ok"]
            raise OSError("simulated loss of connection")

        with monkeypatch.context() as patch:
            patch.setattr(runtime.books, "command", interrupt)
            post(c, "start", p, "book-start", "ASSISTANT_UNKNOWN")
        post(c, "start", p, "book-start", "ASSISTANT_UNKNOWN")
        post(c, "start", p, "different", "ASSISTANT_INVALID_DRAFT")
        assert len(c.get("/api/studio/books").json()) == 1
        runtime.registry.recover(runtime)
        result = post(c, "start", p, "book-start")
        assert [b["account_id"] for b in c.get("/api/studio/books").json()] == [result["account_id"]]


def test_pending_calls_never_replay_and_expired_drafts_are_not_reconstructed(
    channel, monkeypatch, workspace
):
    app, c, profile, _, calls = channel
    rt = app.state.studio
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    m = meta(c)
    p = request(m, model=profile["model"], confirm_calls=True)
    actor = "test-browser"

    def crash(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(channels, "invoke", crash)
        with pytest.raises(KeyboardInterrupt):
            rt.assistant.dispatch("generate", p, "crash", actor)
    other = open_app(workspace)
    with pytest.raises(ValueError, match="ASSISTANT_UNKNOWN"):
        other.state.studio.assistant.dispatch("generate", p, "crash", actor)
    assert not calls.exists()
    with rt.registry._db() as db:
        row = db.execute("SELECT state FROM assistant_calls WHERE command_id='crash'").fetchone()
        assert row["state"] == "interrupted"
    first = draft(c, m, "使用当前配置", key="old")
    for n in range(32):
        draft(c, m, f"seed={n}")
    post(c, "start", confirm(m, first), code="ASSISTANT_INVALID_DRAFT")
    post(c, "generate", request(m), "old", "ASSISTANT_INVALID_DRAFT")


def test_binding_change_or_cancel_cannot_apply_a_late_answer(channel, monkeypatch):
    app, c, profile, out, calls = channel
    m = meta(c)
    first = draft(c, m, "使用当前配置")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    out.write_text('{"patch":{"seed":23}}')
    p = request(m, prior=first["draft_id"], model=profile["model"], confirm_calls=True)
    entered, release = Event(), Event()
    invoke = channels.invoke

    def hold(*args):
        entered.set()
        assert release.wait(10)
        return invoke(*args)

    monkeypatch.setattr(channels, "invoke", hold)
    with ThreadPoolExecutor(2) as pool:
        task = pool.submit(post, c, "generate", p, "edit", "ASSISTANT_SCOPE")
        try:
            assert entered.wait(5)
            app.state.studio.options["catalog"]["L2"][0]["version"] = "2.0"
        finally:
            release.set()
        assert task.result()["code"] == "ASSISTANT_SCOPE"
    assert len(calls.read_text().splitlines()) == 1
    post(c, "start", confirm(m, first), code="ASSISTANT_INVALID_DRAFT")
    post(c, "generate", p, code="ASSISTANT_SCOPE")
    assert not c.get("/api/studio/jobs").json()


def test_separate_layer_and_project_cannot_share_a_preview(workspace, tmp_path):
    from factorlab.project import load_project
    from factorlab.runs import execute
    from factorlab.scaffold import create

    second = tmp_path / "independent"
    create(second)
    execute(load_project(second))
    app = open_app(workspace)
    other = open_app((second, workspace[1]))
    with client(app) as c, client(other) as b:
        old = meta(c)
        new = meta(b)
        assert old["target"] == new["target"] and old["binding"] != new["binding"]
        d = draft(c, old, "lookback=5")
        post(c, "generate", request(meta(c, "L3"), prior=d["draft_id"]), code="ASSISTANT_INVALID_DRAFT")
        post(b, "start", confirm(new, d), code="ASSISTANT_INVALID_DRAFT")
        post(b, "generate", request(old), code="ASSISTANT_SCOPE")
        assert c.get("/api/studio/production").json()["revision"] == 0
        assert not b.get("/api/studio/jobs").json()


def test_no_silent_mixed_commands_and_realistic_local_utterances(workspace):
    with client(open_app(workspace)) as c:
        m = meta(c)
        assert draft(c, m, "把回看窗口设为 8 天")["config"]["params"]["lookback"] == 8
        assert draft(c, m, "将预算调整为 2，随机种子改为 42")["config"]["seed"] == 42
        for layer in LAYERS:
            post(
                c,
                "generate",
                request(meta(c, layer), "使用当前配置，执行脚本"),
                code="ASSISTANT_UNSUPPORTED",
            )
        book = meta(c, "L5")
        cfg = draft(c, book, "把初始资金改成 5 万，费率设为 5 个基点，滑点 1 bp")["config"]
        assert (cfg["initial_cash"], cfg["fee_bps"], cfg["slippage_bps"]) == (50000, 5, 1)
        assert (
            draft(c, book, "initial_cash=1000, fee_bps=10, slippage_bps=0")["config"]["fee_bps"] == 10
        )
        assert draft(c, book, "费率设为 0.05%")["config"]["fee_bps"] == 5
        assert draft(c, book, "symbols=A,B,C")["config"]["symbols"] == ["A", "B", "C"]
        post(c, "generate", request(book, "费率 -1 bp"), code="INVALID_PLAN")


def test_only_registered_plugin_values_can_become_fixed_settings():
    opts = {"flag": [False, True], "kind": ["a", "b"], "seed": [1, 2], "spread": [0.1, 1e-7]}
    m = {"layer": "L3", "target": "model", "catalog": [{"id": "model", "choices": opts}]}
    assert recipes.offline("flag=false, kind=b", m) == {"params": {"flag": False, "kind": "b"}}
    assert recipes.offline("params.seed=2, seed=42", m) == {"params": {"seed": 2}, "seed": 42}
    assert recipes.offline("spread=1e-7", m) == {"params": {"spread": 1e-7}}
    assert recipes.offline("flag=auto", m) == {"unlock": ["flag"]}
    for text in ("flag=false; flag=true", "seed=4, bad=7", "spread=9, select x", "seed=1e99999"):
        with pytest.raises(ValueError, match="ASSISTANT_UNSUPPORTED"):
            recipes.offline(text, m)


def test_disallow_dangerous_commands_and_corrupt_questions():
    for text in (
        "运行脚本",
        "启用自动角色",
        "请发送实盘订单",
        "发实盘单",
        "python /tmp/file.py",
        "执行 SQL",
        "下实盘单",
        "SELECT * FROM accounts",
        "请生成 Python 代码",
        "切换到另一个项目",
    ):
        assert not planner._safe(text), text
    for raw in (
        '{"question":" "}',
        '{"question":"file:///bad"}',
        '{"question":"<iframe>"}',
        '{"patch":false}',
        '{"patch":{"name":"<script>"}}',
        '{"question":"x","question":"y"}',
    ):
        with pytest.raises(ValueError, match="CHANNEL_OUTPUT_INVALID"):
            planner._reply(raw)


@pytest.mark.parametrize("layer", LAYERS)
def test_modified_draft_or_unsafe_context_cannot_be_used(channel, monkeypatch, layer):
    app, c, profile, _, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    m = meta(c, layer)
    preview = draft(c, m, "使用当前配置")
    service = app.state.studio.assistant
    server = service.drafts[preview["draft_id"]].preview
    server["config"]["name"] = "tampered"
    server["config"]["fee_bps" if layer == "L5" else "seed"] = 27
    post(c, "start", confirm(m, preview), code="ASSISTANT_INVALID_DRAFT")
    p = request(m, prior=preview["draft_id"], model=profile["model"], confirm_calls=True)
    post(c, "generate", p, code="ASSISTANT_INVALID_DRAFT")
    rt = app.state.studio
    if layer == "L5":
        rt.plans[0]["symbols"].append("secret_key")
    else:
        rt.options["catalog"][layer][0]["choices"]["api_key"] = ["PRIVATE_SENTINEL"]
    unsafe = request(meta(c, layer), model=profile["model"], confirm_calls=True)
    post(c, "generate", unsafe, code="ASSISTANT_INPUT_INVALID")
    assert not calls.exists()
    assert not c.get("/api/studio/books").json() and not c.get("/api/studio/jobs").json()


def test_draft_removal_and_question_expiry_do_not_replay_an_agent(channel, monkeypatch):
    app, c, profile, _, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    count = []

    def question(*args):
        count.append(1)
        return '{"question":"哪一个值？"}'

    monkeypatch.setattr(channels, "invoke", question)
    rt = app.state.studio
    m = meta(c)
    p = request(m, model=profile["model"], confirm_calls=True)
    # Bind directly to one test actor to exercise the bounded in-memory cache.
    for i in range(33):
        assert rt.assistant.dispatch("generate", p, f"q{i}", "browser")["status"] == "clarify"
    with pytest.raises(ValueError, match="ASSISTANT_UNKNOWN"):
        rt.assistant.dispatch("generate", p, "q0", "browser")
    assert len(count) == 33


def test_unsupported_reply_or_provider_failure_is_never_an_implicit_fallback(channel, monkeypatch):
    _, c, profile, _, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    m = meta(c)
    p = request(m, model=profile["model"], confirm_calls=True)

    def fail(*args):
        raise RuntimeError("PRIVATE_SENTINEL")

    monkeypatch.setattr(channels, "invoke", fail)
    post(c, "generate", p, code="MODEL_UNAVAILABLE")
    assert not calls.exists()
    post(c, "generate", request(m, confirm_calls=True), code="INVALID_PROFILE")
    post(c, "cancel", {"run_id": m["run_id"], "target": "../local"}, code="INVALID_COMMAND")
    err = post(c, "generate", request(m, "unrecognized option"), code="ASSISTANT_UNSUPPORTED")
    assert "离线" in err["message"]
    assert not c.get("/api/studio/jobs").json()


def test_unsupported_no_event_interval_is_caught_before_launch(workspace):
    from datetime import date, timedelta

    with client(open_app(workspace)) as c:
        m = meta(c, "L5")
        begin = date.fromisoformat(m["initial"]["start"])
        saturday = begin + timedelta(days=(5 - begin.weekday()) % 7)
        msg = f"start={saturday}, end_excl={saturday + timedelta(days=2)}"
        post(c, "generate", request(m, msg), code="INVALID_PLAN")
        assert not c.get("/api/studio/books").json()


def test_definite_rejection_replays_its_code_and_allows_new_explicit_confirmation(
    workspace, monkeypatch
):
    app = open_app(workspace)
    rt = app.state.studio
    with client(app) as c:
        m = meta(c, "L5")
        draft1 = draft(c, m, "使用当前配置")
        p = confirm(m, draft1)
        tries = []

        def busy(*args):
            tries.append(args)
            return {"ok": False, "error": "STATE_LOCKED"}

        with monkeypatch.context() as stub:
            stub.setattr(rt.books, "command", busy)
            post(c, "start", p, "try", "STATE_LOCKED")
        post(c, "start", p, "try", "STATE_LOCKED")
        assert len(tries) == 1 and c.get("/api/studio/books").json() == []
        receipt = post(c, "start", p, "confirmed-again")
        assert post(c, "start", p, "confirmed-again") == receipt
        assert [book["account_id"] for book in c.get("/api/studio/books").json()] == [
            receipt["account_id"]
        ]


def test_bad_native_profile_is_rejected_before_channel_dispatch(channel, monkeypatch):
    _, c, profile, _, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    payload = request(meta(c), model=profile["model"] | {"provider": "lower"}, confirm_calls=True)
    post(c, "generate", payload, code="INVALID_PROFILE")
    assert not calls.exists()


def test_unresolved_dispatch_cannot_be_misclassified_as_an_explicit_rejection(workspace, monkeypatch):
    app = open_app(workspace)
    rt = app.state.studio
    with client(app) as c:
        m = meta(c)
        p = confirm(m, draft(c, m, "使用当前配置"))

        def interrupted(*args):
            raise ValueError("STATE_LOCKED")

        with monkeypatch.context() as stub:
            stub.setattr(rt.jobs, "command", interrupted)
            post(c, "start", p, "pending", "ASSISTANT_UNKNOWN")
        post(c, "start", p, "pending", "ASSISTANT_UNKNOWN")
        post(c, "start", p, "other", "ASSISTANT_INVALID_DRAFT")
        assert not c.get("/api/studio/jobs").json()


def test_unrecognized_rejection_is_sanitized_and_stable(workspace, monkeypatch):
    app = open_app(workspace)
    rt = app.state.studio
    with client(app) as c:
        m = meta(c)
        p = confirm(m, draft(c, m, "使用当前配置"))
        with monkeypatch.context() as stub:
            stub.setattr(rt.jobs, "command", lambda *args: {"ok": False, "error": "PRIVATE_SENTINEL"})
            post(c, "start", p, "denied", "COMMAND_REJECTED")
        post(c, "start", p, "denied", "COMMAND_REJECTED")
        assert not c.get("/api/studio/jobs").json()
