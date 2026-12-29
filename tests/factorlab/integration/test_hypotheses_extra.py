"""Additional channel, revision, concurrency and crash-recovery paths."""

from __future__ import annotations

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_hypotheses_flow import (
    L2_SPEC_1,
    L2_SPEC_2,
    channel_runtime,
    count_calls,
    expect_code,
    job_config,
    payload,
    reply,
    start_payload,
)
from test_project_studio import original as original
from test_project_studio import workspace as workspace

from factorlab.jobs import bridge, channels
from factorlab.six.hypotheses import Hypotheses
from factorlab.six.hypotheses import spec as design

__all__ = ["original", "workspace", "channel_runtime"]


def generate(rt, model, key="extra-1", layer="L2", hypothesis="创建新因子", prior="", **changes):
    data = payload(rt, layer, hypothesis, model, prior=prior)
    if changes:
        data = data | changes
    return rt.hypotheses.dispatch("generate", data, key, "browser-a")


def test_compatible_http_channel_records_cost_and_maps_errors(channel_runtime, monkeypatch):
    channel = channel_runtime
    rt = channel["runtime"]
    monkeypatch.setenv(
        "FACTORLAB_HTTP_MODELS", '{"LOCAL":[{"id":"lab","efforts":["high"]}]}'
    )
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:34212/v1")
    monkeypatch.setenv("FACTORLAB_LOCAL_API_KEY", "unit-secret")
    rows = rt.channels()
    row = next(item for item in rows if item["provider"] == "LOCAL")
    model = {
        "mode": "compatible",
        "provider": "LOCAL",
        "revision": row["revision"],
        "model": "lab",
        "effort": "high",
    }
    seen = []

    def trusted_stub(scheme, host, port, path, headers, body, timeout):
        seen.append((scheme, host, port, path, headers, json.loads(body)))
        return json.dumps(
            {
                "choices": [{"message": {"content": json.dumps({"spec": L2_SPEC_1})}}],
                "usage": {"cost_usd": 0.12},
            }
        ).encode()

    monkeypatch.setattr(bridge, "_post_json", trusted_stub)
    result = generate(rt, model, key="compat-1")
    assert result["status"] == "ready" and result["preview"]["spec"] == L2_SPEC_1
    scheme, host, port, path, headers, body = seen[0]
    assert (scheme, host, port, path) == ("http", "127.0.0.1", 34212, "/v1/chat/completions")
    assert headers["Content-Type"] == "application/json"
    assert headers["Authorization"] == "Bearer unit-secret"
    assert body["model"] == "lab" and body["stream"] is False
    assert body["response_format"] == {"type": "json_object"}
    assert body["reasoning_effort"] == "high"
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert body["messages"][0]["content"] == design.instructions("L2")
    prompt = json.loads(body["messages"][1]["content"])
    assert prompt["hypothesis"] == "创建新因子"
    assert prompt["skill"]["name"] == "factorlab-factors"
    with rt.registry._db() as db:
        row = db.execute(
            "SELECT state,cost_usd,prompt_sha,endpoint_sha FROM hypothesis_calls "
            "WHERE command_id='compat-1'"
        ).fetchone()
        assert row["state"] == "ready" and row["cost_usd"] == 0.12
        assert len(row["prompt_sha"]) == len(row["endpoint_sha"]) == 64
        dump = "\n".join(db.iterdump())
    assert "unit-secret" not in dump

    def failing_stub(*args):
        raise ValueError("bridge: model request failed")

    monkeypatch.setattr(bridge, "_post_json", failing_stub)
    expect_code(lambda: generate(rt, model, key="compat-2"), "MODEL_UNAVAILABLE")

    def bad_content(*args):
        return json.dumps(
            {"choices": [{"message": {"content": "not json"}}]}
        ).encode()

    monkeypatch.setattr(bridge, "_post_json", bad_content)
    expect_code(lambda: generate(rt, model, key="compat-3"), "HYPOTHESIS_REPLY_INVALID")
    assert rt.hypotheses.listing("L2")["plugins"] == []


def test_sequential_revisions_clarify_reuse_and_prior_scope(channel_runtime):
    channel = channel_runtime
    rt = channel["runtime"]
    reply(channel, {"spec": L2_SPEC_1})
    first = generate(rt, channel["model"], key="r1")
    p1 = first["preview"]
    reply(channel, {"spec": L2_SPEC_2})
    p2 = generate(rt, channel["model"], key="r2", hypothesis="改成 5", prior=p1["draft_id"])["preview"]
    reply(channel, {"spec": L2_SPEC_1})
    p3 = generate(rt, channel["model"], key="r3", hypothesis="回到 3", prior=p2["draft_id"])["preview"]
    assert len({p1["plugin"]["id"], p2["plugin"]["id"], p3["plugin"]["id"]}) == 3
    assert count_calls(channel) == 3
    expect_code(
        lambda: generate(rt, channel["model"], key="r4", prior=p1["draft_id"]),
        "HYPOTHESIS_INVALID_DRAFT",
    )
    expect_code(
        lambda: generate(rt, channel["model"], key="r5", layer="L3", hypothesis="跨层",
                         prior=p3["draft_id"]),
        "HYPOTHESIS_INVALID_DRAFT",
    )
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "generate",
            payload(rt, "L2", "他人", channel["model"], prior=p3["draft_id"]),
            "r6",
            "browser-b",
        ),
        "HYPOTHESIS_INVALID_DRAFT",
    )
    assert count_calls(channel) == 3

    reply(channel, {"question": "请确认是否回到旧版本。"})
    clarify = generate(rt, channel["model"], key="r7", hypothesis="怎么改？", prior=p3["draft_id"])
    assert clarify["status"] == "clarify" and clarify["answer"] == "请确认是否回到旧版本。"
    assert count_calls(channel) == 4
    reply(channel, {"spec": L2_SPEC_2})
    final = generate(rt, channel["model"], key="r8", hypothesis="还是改成 5", prior=p3["draft_id"])
    assert final["status"] == "ready" and final["preview"]["spec"] == L2_SPEC_2
    assert count_calls(channel) == 5
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start",
            start_payload(rt, p2, job_config(p2, candidates=1, budget=1)),
            "old-p2",
            "browser-a",
        ),
        "HYPOTHESIS_INVALID_DRAFT",
    )
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start",
            start_payload(rt, p3, job_config(p3, candidates=1, budget=1)),
            "old-p3",
            "browser-a",
        ),
        "HYPOTHESIS_INVALID_DRAFT",
    )
    started = rt.hypotheses.dispatch(
        "start",
        start_payload(rt, final["preview"], job_config(final["preview"], candidates=1, budget=1)),
        "final-start",
        "browser-a",
    )
    assert started["ok"] is True
    assert [item["plugin"]["id"] for item in rt.hypotheses.listing("L2")["plugins"]] == [
        final["preview"]["plugin"]["id"]
    ]


def test_inflight_cancel_and_duplicate_command_never_reinvoke(channel_runtime, monkeypatch):
    channel = channel_runtime
    rt = channel["runtime"]
    started = threading.Event()
    proceed = threading.Event()
    invocations = {"count": 0}

    def blocked_invoke(profile, prompt):
        invocations["count"] += 1
        started.set()
        assert proceed.wait(10)
        return json.dumps({"spec": L2_SPEC_1})

    monkeypatch.setattr(channels, "invoke", blocked_invoke)
    body = payload(rt, "L2", "创建新因子", channel["model"])
    with ThreadPoolExecutor(2) as pool:
        future = pool.submit(rt.hypotheses.dispatch, "generate", body, "slow-gen", "browser-a")
        assert started.wait(10)
        expected = {"ok": True, "status": "cancelled", "answer": ""}
        assert rt.hypotheses.dispatch(
            "cancel",
            {"run_id": rt.options["run_id"], "target": "slow-gen"},
            "slow-cancel",
            "browser-a",
        ) == expected
        proceed.set()
        assert future.result() == expected
    assert invocations["count"] == 1
    assert rt.hypotheses.dispatch("generate", body, "slow-gen", "browser-a") == expected
    assert invocations["count"] == 1
    with rt.registry._db() as db:
        row = db.execute(
            "SELECT state FROM hypothesis_calls WHERE command_id='slow-gen'"
        ).fetchone()
        assert row["state"] == "cancelled"
        assert db.execute(
            "SELECT response FROM journal WHERE resource='hypotheses' AND command_id='slow-gen'"
        ).fetchone()["response"] == json.dumps(expected)
    assert rt.hypotheses.listing("L2")["plugins"] == []

    second_started = threading.Event()
    second_proceed = threading.Event()
    invocations["count"] = 0

    def second_invoke(profile, prompt):
        invocations["count"] += 1
        second_started.set()
        assert second_proceed.wait(10)
        return json.dumps({"spec": L2_SPEC_1})

    monkeypatch.setattr(channels, "invoke", second_invoke)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(rt.hypotheses.dispatch, "generate", body, "dup-gen", "browser-a")
        assert second_started.wait(10)
        dup = pool.submit(
            rt.hypotheses.dispatch, "generate", body, "dup-gen", "browser-a"
        )
        with pytest.raises(ValueError) as caught:
            dup.result(timeout=10)
        assert str(caught.value) == "HYPOTHESIS_UNKNOWN"
        second_proceed.set()
        result = first.result(timeout=10)
    assert result["status"] == "ready"
    assert invocations["count"] == 1


def test_start_unknown_paths_and_same_plugin_reuse(channel_runtime, monkeypatch):
    channel = channel_runtime
    rt = channel["runtime"]
    reply(channel, {"spec": L2_SPEC_1})
    preview = generate(rt, channel["model"], key="u-gen")["preview"]
    cfg = job_config(preview, candidates=1, budget=1)
    start = start_payload(rt, preview, cfg)
    original_dispatch = rt.registry.dispatch
    calls = {"count": 0}

    def broken_dispatch(runtime, resource, action, payload, command_id, actor="local-script"):
        if resource == "jobs":
            calls["count"] += 1
            raise sqlite3.OperationalError("disk busy")
        return original_dispatch(runtime, resource, action, payload, command_id, actor)

    with monkeypatch.context() as patch:
        patch.setattr(rt.registry, "dispatch", broken_dispatch)
        expect_code(
            lambda: rt.hypotheses.dispatch("start", start, "u-start", "browser-a"),
            "HYPOTHESIS_UNKNOWN",
        )
    assert calls["count"] == 1
    assert rt.hypotheses.listing("L2")["plugins"] == []
    plugin_id = preview["plugin"]["id"]
    assert plugin_id not in [item["id"] for item in rt.options["catalog"]["L2"]]
    with rt.registry._db() as db:
        assert db.execute(
            "SELECT 1 FROM hypothesis_plugins WHERE id=?", (plugin_id,)
        ).fetchone() is None
        response = db.execute(
            "SELECT response FROM journal WHERE resource='hypotheses' AND command_id='u-start'"
        ).fetchone()["response"]
        assert json.loads(response) == {"error": "HYPOTHESIS_UNKNOWN"}
    expect_code(
        lambda: rt.hypotheses.dispatch("start", start, "u-start", "browser-a"),
        "HYPOTHESIS_UNKNOWN",
    )
    assert calls["count"] == 1
    expect_code(
        lambda: rt.hypotheses.dispatch("start", start, "u-start-other", "browser-a"),
        "HYPOTHESIS_INVALID_DRAFT",
    )

    reply(channel, {"spec": L2_SPEC_2})
    preview2 = generate(rt, channel["model"], key="u-gen-2", hypothesis="第二次")["preview"]

    def after_commit_failure(runtime, resource, action, payload, command_id, actor="local-script"):
        result = original_dispatch(runtime, resource, action, payload, command_id, actor)
        if resource == "jobs":
            raise sqlite3.OperationalError("disk busy after commit")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(rt.registry, "dispatch", after_commit_failure)
        receipt = rt.hypotheses.dispatch(
            "start",
            start_payload(rt, preview2, job_config(preview2, candidates=1, budget=1)),
            "u-start-2",
            "browser-a",
        )
    assert receipt["ok"] is True and receipt["run_id"]
    plugin2 = preview2["plugin"]["id"]
    assert plugin2 in [item["id"] for item in rt.options["catalog"]["L2"]]
    assert [item["plugin"]["id"] for item in rt.hypotheses.listing("L2")["plugins"]] == [plugin2]
    assert rt.jobs.detail(receipt["run_id"])["state"] in ("queued", "running", "waiting")
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start",
            start_payload(rt, preview2, job_config(preview2, candidates=1, budget=1)),
            "u-start-3",
            "browser-a",
        ),
        "HYPOTHESIS_INVALID_DRAFT",
    )

    # Same design identity reused by a second draft does not duplicate registration.
    reply(channel, {"spec": L2_SPEC_1})
    first = generate(rt, channel["model"], key="reuse-1", hypothesis="同一设计")["preview"]
    second = generate(rt, channel["model"], key="reuse-2", hypothesis="同一设计")["preview"]
    assert first["plugin"]["id"] == second["plugin"]["id"]
    assert first["draft_id"] != second["draft_id"]
    cfg1 = job_config(first, candidates=1, budget=1)
    cfg2 = job_config(second, candidates=1, budget=1)
    one = rt.hypotheses.dispatch("start", start_payload(rt, first, cfg1), "reuse-start-1", "browser-a")
    two = rt.hypotheses.dispatch("start", start_payload(rt, second, cfg2), "reuse-start-2", "browser-a")
    assert one["ok"] is True and two["ok"] is True and one["run_id"] != two["run_id"]
    with rt.registry._db() as db:
        rows = db.execute(
            "SELECT id,state FROM hypothesis_plugins WHERE id=?", (first["plugin"]["id"],)
        ).fetchall()
        assert len(rows) == 1 and rows[0]["state"] == "registered"
    catalog_ids = [item["id"] for item in rt.options["catalog"]["L2"]]
    assert catalog_ids.count(first["plugin"]["id"]) == 1
    assert [item["plugin"]["id"] for item in rt.hypotheses.listing("L2")["plugins"]].count(
        first["plugin"]["id"]
    ) == 1


def test_pending_calls_become_interrupted_on_new_instance(channel_runtime):
    channel = channel_runtime
    rt = channel["runtime"]
    with rt.registry._db() as db:
        db.execute(
            "INSERT INTO hypothesis_calls(command_id,layer,model,skill,input_sha,state) "
            "VALUES('crashed-call','L2','{}','skill','input','pending')"
        )
        db.commit()
    reopened = Hypotheses(rt)
    rt.hypotheses = reopened
    with rt.registry._db() as db:
        row = db.execute(
            "SELECT state FROM hypothesis_calls WHERE command_id='crashed-call'"
        ).fetchone()
        assert row["state"] == "interrupted"


def test_start_replay_reference_and_unknown_paths(channel_runtime):
    channel = channel_runtime
    rt = channel["runtime"]
    reply(channel, {"spec": L2_SPEC_1})
    preview = generate(rt, channel["model"], key="ref-gen")["preview"]
    cfg = job_config(preview, candidates=1, budget=1)
    body = start_payload(rt, preview, cfg)
    started = rt.hypotheses.dispatch("start", body, "ref-start", "browser-a")
    assert started["ok"] is True
    with rt.registry._db() as db:
        jobs_row = db.execute(
            "SELECT command_id,response FROM journal WHERE resource='jobs' AND action='start' "
            "AND command_id LIKE 'hyp-%' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        reference_key = jobs_row["command_id"]
        db.execute(
            "UPDATE journal SET response=? WHERE resource='hypotheses' AND command_id='ref-start'",
            (json.dumps({"resource": "jobs", "key": reference_key}),),
        )
        db.commit()
    assert rt.hypotheses.dispatch("start", body, "ref-start", "browser-a") == started

    from factorlab.project import digest

    checksum = digest(["start", body])
    for key, response, expected in (
        ("ref-missing", {"resource": "jobs", "key": "hyp-missing"}, "HYPOTHESIS_UNKNOWN"),
        ("ref-bad", {"resource": 1, "key": "x"}, "HYPOTHESIS_UNKNOWN"),
        ("ref-extra", {"resource": "jobs", "key": reference_key}, "HYPOTHESIS_UNKNOWN"),
    ):
        if key == "ref-extra":
            with rt.registry._db() as db:
                db.execute(
                    "INSERT INTO journal(at,resource,action,object_id,command_id,request_sha,response,actor) "
                    "VALUES('now','hypotheses','start','','ref-extra',?,?, 'browser-a')",
                    (checksum, json.dumps({"error": "HYPOTHESIS_UNKNOWN"})),
                )
                db.commit()
            expect_code(
                lambda: rt.hypotheses.dispatch("start", body, "ref-extra", "browser-a"),
                "HYPOTHESIS_UNKNOWN",
            )
            continue
        with rt.registry._db() as db:
            db.execute(
                "INSERT INTO journal(at,resource,action,object_id,command_id,request_sha,response,actor) "
                "VALUES('now','hypotheses','start','',?,?,?, 'browser-a')",
                (key, checksum, json.dumps(response)),
            )
            db.commit()
        expect_code(
            lambda key=key: rt.hypotheses.dispatch("start", body, key, "browser-a"), expected
        )


def test_start_rejected_and_unknown_dispatch_outcomes(channel_runtime, monkeypatch):
    channel = channel_runtime
    rt = channel["runtime"]
    reply(channel, {"spec": L2_SPEC_1})
    preview = generate(rt, channel["model"], key="rej-gen")["preview"]
    cfg = job_config(preview, candidates=1, budget=1)
    original_dispatch = rt.registry.dispatch

    def bogus(runtime, resource, action, payload, command_id, actor="local-script"):
        if resource == "jobs":
            raise ValueError("BOGUS_CODE")
        return original_dispatch(runtime, resource, action, payload, command_id, actor)

    with monkeypatch.context() as patch:
        patch.setattr(rt.registry, "dispatch", bogus)
        expect_code(
            lambda: rt.hypotheses.dispatch(
                "start", start_payload(rt, preview, cfg), "rej-start", "browser-a"
            ),
            "COMMAND_REJECTED",
        )
    assert rt.hypotheses.listing("L2")["plugins"] == []
    with rt.registry._db() as db:
        response = db.execute(
            "SELECT response FROM journal WHERE resource='hypotheses' AND command_id='rej-start'"
        ).fetchone()["response"]
        assert json.loads(response) == {"error": "COMMAND_REJECTED"}
    # Definite rejection restored the draft for an explicit retry.
    good = rt.hypotheses.dispatch(
        "start", start_payload(rt, preview, cfg), "rej-start-2", "browser-a"
    )
    assert good["ok"] is True
    assert rt.hypotheses.listing("L2")["plugins"]

    reply(channel, {"spec": L2_SPEC_2})
    preview2 = generate(rt, channel["model"], key="left-gen", hypothesis="残留意图")["preview"]
    cfg2 = job_config(preview2, candidates=1, budget=1)

    def leftover(runtime, resource, action, payload, command_id, actor="local-script"):
        if resource == "jobs":
            with rt.registry._db() as db:
                db.execute(
                    "INSERT INTO intents VALUES('jobs',?,'now','start','sha','browser-a')",
                    (command_id,),
                )
                db.commit()
            raise ValueError("MODEL_CALLS_DISABLED")
        return original_dispatch(runtime, resource, action, payload, command_id, actor)

    with monkeypatch.context() as patch:
        patch.setattr(rt.registry, "dispatch", leftover)
        expect_code(
            lambda: rt.hypotheses.dispatch(
                "start", start_payload(rt, preview2, cfg2), "left-start", "browser-a"
            ),
            "HYPOTHESIS_UNKNOWN",
        )
    assert preview2["plugin"]["id"] not in [i["id"] for i in rt.options["catalog"]["L2"]]

    reply(channel, {"spec": L2_SPEC_1})
    preview3 = generate(rt, channel["model"], key="no-run-gen", hypothesis="无回执")["preview"]
    cfg3 = job_config(preview3, candidates=1, budget=1)

    def no_run_id(runtime, resource, action, payload, command_id, actor="local-script"):
        if resource == "jobs":
            return {"ok": True}
        return original_dispatch(runtime, resource, action, payload, command_id, actor)

    with monkeypatch.context() as patch:
        patch.setattr(rt.registry, "dispatch", no_run_id)
        expect_code(
            lambda: rt.hypotheses.dispatch(
                "start", start_payload(rt, preview3, cfg3), "norun-start", "browser-a"
            ),
            "HYPOTHESIS_UNKNOWN",
        )
    with rt.registry._db() as db:
        assert db.execute(
            "SELECT 1 FROM hypothesis_plugins WHERE id=?", (preview3["plugin"]["id"],)
        ).fetchone() is None


def test_http_routes_listing_generate_start_and_session_isolation(channel_runtime):
    from test_project_studio import client

    channel = channel_runtime
    app = channel["app"]
    reply(channel, {"spec": L2_SPEC_1})
    with client(app) as first, client(app) as stranger:
        listing = first.get("/api/studio/hypotheses", params={"layer": "L2"})
        assert listing.status_code == 200 and listing.json()["plugins"] == []
        assert first.get("/api/studio/hypotheses", params={"layer": "L5"}).status_code == 422
        assert first.get("/api/studio/hypotheses").status_code == 422
        body = payload(app.state.studio, "L2", "创建新因子", channel["model"])
        made = first.post(
            "/api/studio/hypotheses",
            json={"command_id": "http-gen", "action": "generate", "payload": body},
        )
        assert made.status_code == 200, made.text
        preview = made.json()["preview"]
        start_body = {
            "run_id": app.state.studio.options["run_id"],
            "draft_id": preview["draft_id"],
            "digest": preview["digest"],
            "confirm": True,
            "config": job_config(preview, candidates=1, budget=1),
        }
        stolen = stranger.post(
            "/api/studio/hypotheses",
            json={"command_id": "http-steal", "action": "start", "payload": start_body},
        )
        assert stolen.status_code == 422 and stolen.json()["code"] == "HYPOTHESIS_INVALID_DRAFT"
        started = first.post(
            "/api/studio/hypotheses",
            json={"command_id": "http-start", "action": "start", "payload": start_body},
        )
        assert started.status_code == 200, started.text
        assert set(started.json()) == {"ok", "run_id"}
        options = first.get("/api/studio/options").json()
        assert preview["plugin"]["id"] in [i["id"] for i in options["catalog"]["L2"]]
        assistant = first.get("/api/studio/assistant", params={"layer": "L2"}).json()
        assert assistant["target"] == "drift"
        listing = first.get("/api/studio/hypotheses", params={"layer": "L2"}).json()
        assert [item["plugin"]["id"] for item in listing["plugins"]] == [
            preview["plugin"]["id"]
        ]


def test_revision_after_started_plugin_keeps_previous_registered_version(channel_runtime):
    channel = channel_runtime
    rt = channel["runtime"]
    reply(channel, {"spec": L2_SPEC_1})
    first = generate(rt, channel["model"], key="after-gen-1", hypothesis="初始窗口")["preview"]
    started = rt.hypotheses.dispatch(
        "start",
        start_payload(rt, first, job_config(first, candidates=1, budget=1)),
        "after-start-1",
        "browser-a",
    )
    assert started["ok"] is True
    first_id = first["plugin"]["id"]
    reply(channel, {"spec": L2_SPEC_2})
    revised = generate(
        rt,
        channel["model"],
        key="after-gen-2",
        hypothesis="默认改为 5",
        prior=first["draft_id"],
    )
    assert revised["status"] == "ready"
    second = revised["preview"]
    assert second["plugin"]["id"] != first_id
    second_started = rt.hypotheses.dispatch(
        "start",
        start_payload(rt, second, job_config(second, candidates=1, budget=1)),
        "after-start-2",
        "browser-a",
    )
    assert second_started["ok"] is True
    ids = [item["plugin"]["id"] for item in rt.hypotheses.listing("L2")["plugins"]]
    assert ids == [first_id, second["plugin"]["id"]]
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start",
            start_payload(rt, first, job_config(first, candidates=1, budget=1)),
            "after-start-1-again",
            "browser-a",
        ),
        "HYPOTHESIS_INVALID_DRAFT",
    )
