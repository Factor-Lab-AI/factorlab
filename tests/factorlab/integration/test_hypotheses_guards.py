"""Guards, cancellation, idempotency, rollback, recovery and run isolation."""

from __future__ import annotations


from test_hypotheses_flow import (
    L2_SPEC_1,
    L4_SPEC_1,
    channel_runtime,
    count_calls,
    expect_code,
    job_config,
    payload,
    reply,
    start_payload,
)
from test_project_studio import open_app
from test_project_studio import original as original
from test_project_studio import workspace as workspace

from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.six.hypotheses import Hypotheses
from factorlab.six.hypotheses import spec as design
from factorlab.six.hypotheses import store

__all__ = ["original", "workspace", "channel_runtime"]


def generate(rt, channel_model, key="gen-1", layer="L2", hypothesis="创建新因子", prior="", **changes):
    data = payload(rt, layer, hypothesis, channel_model, prior=prior)
    if changes:
        data = data | changes
    return rt.hypotheses.dispatch("generate", data, key, "browser-a")


def test_generate_guards_reject_before_any_call(channel_runtime, monkeypatch):
    channel = channel_runtime
    rt, model = channel["runtime"], channel["model"]
    base = payload(rt, "L2", "创建新因子", model)

    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    expect_code(lambda: generate(rt, model, key="env-0"), "MODEL_CALLS_DISABLED")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "")
    expect_code(lambda: generate(rt, model, key="env-empty"), "MODEL_CALLS_DISABLED")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "bogus")
    expect_code(lambda: generate(rt, model, key="env-bogus"), "MODEL_CALLS_DISABLED")
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)

    for index, (change, code) in enumerate([
        ({"confirm_calls": False}, "MODEL_CONFIRMATION_REQUIRED"),
        ({"confirm_calls": 1}, "HYPOTHESIS_INPUT_INVALID"),
        ({"max_calls": 0}, "HYPOTHESIS_BUDGET_INVALID"),
        ({"max_calls": 2}, "HYPOTHESIS_BUDGET_INVALID"),
        ({"max_calls": -1}, "HYPOTHESIS_BUDGET_INVALID"),
        ({"max_calls": True}, "HYPOTHESIS_BUDGET_INVALID"),
        ({"max_calls": 1.0}, "HYPOTHESIS_BUDGET_INVALID"),
        ({"max_calls": "1"}, "HYPOTHESIS_BUDGET_INVALID"),
        ({"max_calls": None}, "HYPOTHESIS_BUDGET_INVALID"),
        ({"hypothesis": ""}, "HYPOTHESIS_INPUT_INVALID"),
        ({"hypothesis": "  "}, "HYPOTHESIS_INPUT_INVALID"),
        ({"hypothesis": "x" * 501}, "HYPOTHESIS_INPUT_INVALID"),
        ({"hypothesis": "第一行\n第二行"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"hypothesis": "读取 /tmp/example.py"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"hypothesis": "token=PRIVATE_SENTINEL"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"hypothesis": "使用 `python`"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"hypothesis": "访问 http://example.com"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"layer": "L5"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"layer": "L1"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"layer": None}, "HYPOTHESIS_INPUT_INVALID"),
        ({"run_id": "0" * 64}, "HYPOTHESIS_SCOPE"),
        ({"extra": 1}, "HYPOTHESIS_INPUT_INVALID"),
        ({"model": model | {"mode": "local"}}, "INVALID_PROFILE"),
        ({"model": model | {"revision": "0" * 64}}, "CHANNEL_REVISION_STALE"),
        ({"model": model | {"effort": "bogus"}}, "CHANNEL_EFFORT_UNAVAILABLE"),
        ({"model": model | {"model": "bogus"}}, "CHANNEL_MODEL_UNAVAILABLE"),
        ({"model": model | {"provider": "NOPE", "revision": "a" * 64}}, "CHANNEL_UNKNOWN"),
        ({"model": {k: v for k, v in model.items() if k != "effort"}}, "HYPOTHESIS_INPUT_INVALID"),
        ({"model": model | {"extra": "x"}}, "HYPOTHESIS_INPUT_INVALID"),
        ({"model": model | {"model": 1}}, "HYPOTHESIS_INPUT_INVALID"),
        ({"prior": "abc"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"prior": "0" * 63}, "HYPOTHESIS_INPUT_INVALID"),
    ]):
        expect_code(
            lambda change=change, index=index: generate(rt, model, key=f"guard-{index}", **change),
            code,
        )
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "generate", base | {"read_id": "x"}, "guard-extra", "browser-a"
        ),
        "HYPOTHESIS_INPUT_INVALID",
    )
    for field in ("confirm_calls", "max_calls"):
        missing = {k: v for k, v in base.items() if k != field}
        expect_code(
            lambda missing=missing, field=field: rt.hypotheses.dispatch(
                "generate", missing, f"guard-missing-{field}", "browser-a"
            ),
            "HYPOTHESIS_INPUT_INVALID",
        )
    expect_code(
        lambda: rt.hypotheses.dispatch("unknown", base, "guard-action", "browser-a"),
        "HYPOTHESIS_INPUT_INVALID",
    )
    expect_code(lambda: rt.hypotheses.dispatch("generate", [], "guard-list", "browser-a"),
                "HYPOTHESIS_INPUT_INVALID")
    expect_code(
        lambda: generate(rt, model, key="guard-prior", prior="f" * 64),
        "HYPOTHESIS_INVALID_DRAFT",
    )
    assert count_calls(channel) == 0

    # Cancel before send prevents any call for that key.
    stop_payload = {"run_id": rt.options["run_id"], "target": "ahead-key"}
    assert rt.hypotheses.dispatch("cancel", stop_payload, "cancel-ahead", "browser-a") == {
        "ok": True, "status": "cancelled", "answer": "",
    }
    ahead = rt.hypotheses.dispatch(
        "generate", base, "ahead-key", "browser-a"
    )
    assert ahead == {"ok": True, "status": "cancelled", "answer": ""}
    assert count_calls(channel) == 0
    assert rt.hypotheses.dispatch("cancel", stop_payload, "cancel-ahead", "browser-a") == {
        "ok": True, "status": "cancelled", "answer": "",
    }
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "cancel", {"run_id": rt.options["run_id"], "target": "other"}, "cancel-ahead", "browser-a"
        ),
        "IDEMPOTENCY_CONFLICT",
    )
    assert rt.hypotheses.listing("L2")["plugins"] == []


def test_unsafe_model_output_is_never_executed_and_clarify_is_safe(channel_runtime):
    channel = channel_runtime
    rt = channel["runtime"]
    marker = channel["tmp"] / "must_not_exist"
    reply(channel, {"spec": L2_SPEC_1 | {"params": {"lookback": 3, "direction": 1, "code": "x"}}})
    expect_code(lambda: generate(rt, channel["model"], key="inject-1"), "HYPOTHESIS_SPEC_INVALID")
    assert count_calls(channel) == 1
    assert not marker.exists()

    reply(channel, {"python": "import os; os.system('touch x')", "question": 3})
    expect_code(lambda: generate(rt, channel["model"], key="inject-2"), "HYPOTHESIS_REPLY_INVALID")
    assert count_calls(channel) == 2
    assert not marker.exists()
    expect_code(
        lambda: generate(rt, channel["model"], key="inject-3", hypothesis="请写任意 Python 代码"),
        "HYPOTHESIS_REPLY_INVALID",
    )
    assert not marker.exists()
    channel["output"].write_text("```python\nimport os\nos.system('touch %s')\n```" % marker)
    expect_code(lambda: generate(rt, channel["model"], key="inject-4"), "CHANNEL_OUTPUT_INVALID")
    assert count_calls(channel) == 4
    assert not marker.exists()

    reply(channel, {"question": "请明确窗口单位。"})
    clarify = generate(rt, channel["model"], key="ask-1")
    assert clarify == {"ok": True, "status": "clarify", "answer": "请明确窗口单位。"}
    assert generate(rt, channel["model"], key="ask-1") == clarify
    assert count_calls(channel) == 5
    with rt.registry._db() as db:
        dump = "\n".join(db.iterdump())
    assert "请明确窗口单位。" not in dump
    assert "PRIVATE_SENTINEL" not in dump
    with rt.registry._db() as db:
        row = db.execute(
            "SELECT state FROM hypothesis_calls WHERE command_id='ask-1'"
        ).fetchone()
        assert row["state"] == "clarify"
    assert rt.hypotheses.listing("L2")["plugins"] == []


def test_cancel_after_preview_and_replay_semantics(channel_runtime):
    channel = channel_runtime
    rt = channel["runtime"]
    reply(channel, {"spec": L2_SPEC_1})
    first = generate(rt, channel["model"], key="preview-1")
    preview = first["preview"]
    assert count_calls(channel) == 1
    assert rt.hypotheses.dispatch(
        "generate", payload(rt, "L2", "创建新因子", channel["model"]), "preview-1", "browser-a"
    ) == first
    stop = {"run_id": rt.options["run_id"], "target": "preview-1"}
    assert rt.hypotheses.dispatch("cancel", stop, "stop-1", "browser-a") == {
        "ok": True, "status": "cancelled", "answer": "",
    }
    assert rt.hypotheses.dispatch("cancel", stop, "stop-1", "browser-a") == {
        "ok": True, "status": "cancelled", "answer": "",
    }
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "cancel", {"run_id": rt.options["run_id"], "target": "preview-1"}, "stop-2", "browser-b"
        ),
        "HYPOTHESIS_SCOPE",
    )
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "cancel", {"run_id": rt.options["run_id"], "target": "stop-1"}, "stop-3", "browser-a"
        ),
        "HYPOTHESIS_SCOPE",
    )
    for bad in (
        {"run_id": rt.options["run_id"]},
        {"run_id": rt.options["run_id"], "target": ""},
        {"run_id": rt.options["run_id"], "target": "../x"},
        {"run_id": rt.options["run_id"], "target": "bad-cancel"},
        {"run_id": rt.options["run_id"], "target": "preview-1", "extra": 1},
    ):
        expect_code(
            lambda bad=bad: rt.hypotheses.dispatch("cancel", bad, "bad-cancel", "browser-a"),
            "HYPOTHESIS_INPUT_INVALID",
        )
    expect_code(
        lambda: rt.hypotheses.dispatch("start", start_payload(rt, preview, job_config(preview)),
                                       "start-cancelled", "browser-a"),
        "HYPOTHESIS_INVALID_DRAFT",
    )
    assert rt.hypotheses.dispatch(
        "generate", payload(rt, "L2", "创建新因子", channel["model"]), "preview-1", "browser-a"
    ) == {"ok": True, "status": "cancelled", "answer": ""}
    assert count_calls(channel) == 1
    assert rt.hypotheses.listing("L2")["plugins"] == []

    second = generate(rt, channel["model"], key="preview-2")
    assert second["status"] == "ready" and count_calls(channel) == 2


def test_start_validation_and_dispatch_failure_rolls_back(channel_runtime):
    channel = channel_runtime
    rt = channel["runtime"]
    reply(channel, {"spec": L2_SPEC_1})
    preview = generate(rt, channel["model"], key="prep")["preview"]
    cfg = job_config(preview)
    start = start_payload(rt, preview, cfg)

    for index, (change, code) in enumerate([
        ({"confirm": False}, "HYPOTHESIS_INPUT_INVALID"),
        ({"confirm": 1}, "HYPOTHESIS_INPUT_INVALID"),
        ({"digest": "bad"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"draft_id": "bad"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"draft_id": "0" * 64}, "HYPOTHESIS_INVALID_DRAFT"),
        ({"digest": "0" * 64}, "HYPOTHESIS_INVALID_DRAFT"),
        ({"config": "bad"}, "HYPOTHESIS_INPUT_INVALID"),
        ({"extra": 1}, "HYPOTHESIS_INPUT_INVALID"),
        ({"config": cfg | {"layer": "L3"}}, "INVALID_CONFIG"),
        ({"config": cfg | {"params": {"plugin": "other"}}}, "INVALID_PLUGIN"),
        ({"config": cfg | {"params": {}}}, "INVALID_PLUGIN"),
        ({"config": cfg | {"params": []}}, "INVALID_PLUGIN"),
        ({"config": cfg | {"params": {"plugin": preview["plugin"]["id"], "evil": 1}}}, "INVALID_PARAMS"),
        ({"config": cfg | {"budget": 0}}, "INVALID_CONFIG"),
        ({"config": cfg | {"generations": 0}}, "INVALID_CONFIG"),
        ({"config": cfg | {"candidates": 3, "budget": 3}}, "SEARCH_SPACE_EXHAUSTED"),
        ({"config": cfg | {"budget": 10001}}, "BUDGET_LIMIT"),
        ({"config": cfg | {"dataset": "demo"}}, "INVALID_DATASET"),
        ({"config": cfg | {"unknown": 1}}, "INVALID_CONFIG"),
        ({"config": cfg | {"design": {
            "version": 2, "mode": "batch", "hypothesis": "h", "formula": "",
            "roles": {r: "" for r in ("lead", "researcher", "engineer", "reviewer", "analyst")},
            "max_calls": 0, "role_limits": {},
        }}}, "INVALID_DESIGN"),
    ]):
        expect_code(
            lambda change=change, index=index: rt.hypotheses.dispatch(
                "start", start | change, f"bad-start-{index}", "browser-a"
            ),
            code,
        )
        assert rt.hypotheses.listing("L2")["plugins"] == []

    saved = rt.registry.dispatch(
        rt,
        "profiles",
        "save",
        {
            "name": "Synthetic", "mode": "command", "provider": "LAB", "model": "unit",
            "effort": "high", "revision": channel["model"]["revision"],
        },
        "profile-1",
        "browser-a",
    )
    assert saved["ok"] is True
    profile_id = saved["id"]
    design_cfg = cfg | {
        "design": {
            "version": 2,
            "mode": "explore",
            "hypothesis": "创建新因子",
            "formula": "",
            "roles": {
                "lead": "", "researcher": profile_id, "engineer": "", "reviewer": "", "analyst": "",
            },
            "max_calls": 1,
            "role_limits": {},
        }
    }
    # Probe validation passes, the jobs authorization fails; registration rolls back.
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start", start_payload(rt, preview, design_cfg), "auto-1", "browser-a"
        ),
        "MODEL_CONFIRMATION_REQUIRED",
    )
    assert rt.hypotheses.listing("L2")["plugins"] == []
    plugin_id = preview["plugin"]["id"]
    assert plugin_id not in [item["id"] for item in rt.options["catalog"]["L2"]]
    with rt.registry._db() as db:
        assert db.execute(
            "SELECT 1 FROM hypothesis_plugins WHERE id=?", (plugin_id,)
        ).fetchone() is None
    # The failed confirmation did not consume the draft; explicit consent now starts it.
    started = rt.hypotheses.dispatch(
        "start",
        start_payload(rt, preview, design_cfg | {"confirm_calls": True}),
        "auto-2",
        "browser-a",
    )
    assert started["ok"] is True and started["run_id"]
    assert rt.hypotheses.listing("L2")["plugins"]
    with rt.registry._db() as db:
        dump = "\n".join(db.iterdump())
    assert "创建新因子" not in dump
    assert "PRIVATE_SENTINEL" not in dump


def test_pending_recovery_corrupt_rows_and_cancel_start_scope(channel_runtime):
    channel = channel_runtime
    rt = channel["runtime"]
    reply(channel, {"spec": L2_SPEC_1})
    preview = generate(rt, channel["model"], key="gen-a")["preview"]
    started = rt.hypotheses.dispatch(
        "start", start_payload(rt, preview, job_config(preview, candidates=1, budget=1)),
        "start-a", "browser-a",
    )
    assert started["ok"] is True
    with rt.registry._db() as db:
        row = db.execute(
            "SELECT command_id,response FROM journal WHERE resource='jobs' AND action='start' "
            "AND command_id LIKE 'hyp-%'"
        ).fetchone()
        assert row is not None and row["command_id"].startswith("hyp-")
        reference_key = row["command_id"]
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "cancel", {"run_id": rt.options["run_id"], "target": "start-a"}, "cancel-start", "browser-a"
        ),
        "HYPOTHESIS_SCOPE",
    )

    # A second spec becomes a preview only (never started).
    spec2 = L2_SPEC_1 | {"params": {"lookback": 5, "direction": 1},
                         "choices": {"lookback": [3, 5]}}
    reply(channel, {"spec": spec2})
    preview2 = generate(rt, channel["model"], key="gen-b", hypothesis="修订假设")["preview"]
    identity = design.plugin_identity(
        project_id=rt.options["project_id"], layer="L2", hypothesis="修订假设",
        spec=preview2["spec"], input_sha256=preview2["input_sha256"],
        skill_sha256=preview2["skill_sha256"],
    )
    import hashlib

    record2 = store.plugin_record(
        plugin_id=identity[0], layer="L2", version=identity[1], spec=preview2["spec"],
        summary=preview2["summary"], metric=preview2["metric"],
        input_sha256=preview2["input_sha256"], skill_sha256=preview2["skill_sha256"],
        hypothesis_sha256=hashlib.sha256("修订假设".encode()).hexdigest(),
        design_sha256=identity[2], command_id=reference_key,
        created_at=store.now_iso(), state="pending",
    )
    spec3 = L2_SPEC_1 | {"operator": "intraday_return", "params": {"direction": 1},
                         "choices": {"direction": [1, -1]}}
    normalized3 = design.validate_spec("L2", spec3)
    identity3 = design.plugin_identity(
        project_id=rt.options["project_id"], layer="L2", hypothesis="new",
        spec=normalized3, input_sha256=preview2["input_sha256"],
        skill_sha256=preview2["skill_sha256"],
    )
    record3 = store.plugin_record(
        plugin_id=identity3[0], layer="L2", version=identity3[1], spec=normalized3,
        summary=design.summary("L2", normalized3), metric="mean_rank_ic",
        input_sha256=preview2["input_sha256"], skill_sha256=preview2["skill_sha256"],
        hypothesis_sha256=hashlib.sha256(b"new").hexdigest(), design_sha256=identity3[2],
        command_id="missing-receipt", created_at=store.now_iso(), state="pending",
    )
    tampered = dict(record2)
    tampered["id"] = "hyp_deadbeefdeadbeef"
    tampered["design_sha256"] = "0" * 64
    tampered["summary"] = "tampered"
    tampered["state"] = "registered"
    with rt.registry._db() as db:
        for rec in (record2, record3, tampered):
            db.execute(
                "INSERT INTO hypothesis_plugins(id,layer,version,spec,summary,metric,"
                "input_sha256,skill_sha256,hypothesis_sha256,design_sha256,command_id,"
                "created_at,seal,state) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rec["id"], rec["layer"], rec["version"], rec["spec"], rec["summary"],
                    rec["metric"], rec["input_sha256"], rec["skill_sha256"],
                    rec["hypothesis_sha256"], rec["design_sha256"], rec["command_id"],
                    rec["created_at"], rec["seal"], rec["state"],
                ),
            )
        db.commit()
    reopened = Hypotheses(rt)
    rt.hypotheses = reopened
    with rt.registry._db() as db:
        states = {
            row["id"]: row["state"]
            for row in db.execute("SELECT id,state FROM hypothesis_plugins").fetchall()
        }
    # A successful receipt for the first plugin cannot publish the second preview.
    assert record2["id"] not in states
    assert record3["id"] not in states
    assert "hyp_deadbeefdeadbeef" in states
    listing = rt.hypotheses.listing("L2")["plugins"]
    ids = [item["plugin"]["id"] for item in listing]
    assert preview["plugin"]["id"] in ids
    assert record2["id"] not in ids
    assert record3["id"] not in ids
    catalog_ids = [item["id"] for item in rt.options["catalog"]["L2"]]
    assert record2["id"] not in catalog_ids and record3["id"] not in catalog_ids
    assert store.resolve_plugin(rt.state, "L2", record2["id"]) is None
    assert store.resolve_plugin(rt.state, "L2", record3["id"]) is None
    assert store.resolve_plugin(rt.state, "L2", "hyp_deadbeefdeadbeef") is None
    assert store.resolve_plugin(rt.state, "L3", record2["id"]) is None


def test_switching_runs_does_not_rebind_registered_plugins(channel_runtime):
    channel = channel_runtime
    rt = channel["runtime"]
    root, _dist = channel["workspace"]
    old_run = rt.options["run_id"]
    reply(channel, {"spec": L4_SPEC_1})
    generated = rt.hypotheses.dispatch(
        "generate",
        payload(rt, "L4", "创建独立策略", channel["model"]),
        "switch-gen",
        "browser-a",
    )
    preview = generated["preview"]
    started = rt.hypotheses.dispatch(
        "start",
        start_payload(rt, preview, job_config(preview, candidates=2, budget=2)),
        "switch-start",
        "browser-a",
    )
    assert started["ok"] is True
    plugin_id = preview["plugin"]["id"]
    assert plugin_id in [item["id"] for item in rt.options["catalog"]["L4"]]
    prices = root / "production" / "prices.py"
    original_prices = prices.read_bytes()
    prices.write_text(prices.read_text().replace("+ .2 * sin", "+ .25 * sin"))
    execute(load_project(root))
    app2 = open_app(channel["workspace"])
    rt2 = app2.state.studio
    if not hasattr(rt2, "hypotheses"):
        rt2.hypotheses = Hypotheses(rt2)
    assert rt2.options["run_id"] != old_run
    assert rt2.hypotheses.listing("L4")["plugins"] == []
    assert plugin_id not in [item["id"] for item in rt2.options["catalog"]["L4"]]
    cfg = job_config(preview, candidates=1, budget=1)
    expect_code(
        lambda: rt2.registry.dispatch(
            rt2, "jobs", "start", cfg, "old-plugin-on-new-run", "browser-a"
        ),
        "INVALID_PLUGIN",
    )
    prices.write_bytes(original_prices)
    execute(load_project(root))
    app3 = open_app(channel["workspace"])
    rt3 = app3.state.studio
    if not hasattr(rt3, "hypotheses"):
        rt3.hypotheses = Hypotheses(rt3)
    assert rt3.options["run_id"] == old_run
    assert plugin_id in [item["id"] for item in rt3.options["catalog"]["L4"]]
    assert [item["plugin"]["id"] for item in rt3.hypotheses.listing("L4")["plugins"]] == [plugin_id]
