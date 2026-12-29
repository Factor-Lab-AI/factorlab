"""Talk, revise, inspect, then create exactly one independent research job or book."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_assistant_scope import LAYERS, URL, meta
from test_project_studio import client, open_app, original, workspace

from factorlab.jobs import call_log

# Pytest discovers these shared synthetic fixtures from each test module.
__all__ = ["original", "workspace"]


def request(data, message="使用当前配置", prior="", **changes):
    local = data["local"]
    model = {
        "mode": "local",
        "provider": local["provider"],
        "revision": local["revision"],
        "model": "local-rules",
        "effort": "",
    }
    fields = {k: data[k] for k in ("run_id", "layer", "source", "target", "binding")}
    return (
        fields | {"message": message, "model": model, "confirm_calls": False, "prior": prior} | changes
    )


def post(c, action, payload, key=None, code=None):
    r = c.post(URL, json={"command_id": key or uuid.uuid4().hex, "action": action, "payload": payload})
    assert "PRIVATE_SENTINEL" not in r.text
    if code:
        assert r.status_code in (409, 422) and r.json()["code"] == code, r.text
    else:
        assert r.status_code == 200 and r.json()["ok"] is True, r.text
    return r.json()


def confirm(data, draft, **changes):
    return {
        "run_id": data["run_id"],
        "draft_id": draft["draft_id"],
        "digest": draft["digest"],
        "name": draft["config"]["name"],
        "confirm": True,
    } | changes


def draft(c, data, message, prior="", **kw):
    result = post(c, "generate", request(data, message, prior), **kw)
    assert result["status"] == "ready" and result["answer"] == "ASSISTANT_READY"
    return result["preview"]


@pytest.mark.parametrize(
    "layer,param,value,other",
    [("L2", "lookback", 3, 8), ("L3", "ridge", 0.1, 1.0), ("L4", "count", 1, 3)],
)
def test_study_from_chat_and_immutable_edit(workspace, layer, param, value, other):
    app = open_app(workspace)
    root, _ = workspace
    marker = root / "artifacts/current.json"
    before = marker.read_bytes()
    with client(app) as c:
        m = meta(c, layer)
        first = draft(c, m, f"{param}={value}", key="turn1")
        assert draft(c, m, f"{param}={value}", key="turn1") == first
        assert first["config"]["params"] == {"plugin": m["target"], param: value}
        second = draft(c, m, "预算设为 2", first["draft_id"])
        assert second["config"] == first["config"] | {"budget": 2}
        assert second["trials"] == 1
        post(c, "start", confirm(m, first), code="ASSISTANT_INVALID_DRAFT")
        post(c, "start", confirm(m, second, confirm=False), code="INVALID_COMMAND")
        assert c.get("/api/studio/jobs").json() == []
        launch = confirm(m, second, name="Study one")
        receipt = post(c, "start", launch, "confirmed")
        assert post(c, "start", launch, "confirmed") == receipt
        post(c, "start", launch | {"name": "Other"}, "confirmed", "IDEMPOTENCY_CONFLICT")
        post(c, "start", launch, "again", "ASSISTANT_INVALID_DRAFT")
        rid = receipt["run_id"]
        app.state.studio.advance()
        url = "/api/studio/jobs/" + rid
        job = c.get(url).json()
        assert job["config"] == second["config"] | {"name": "Study one"}
        assert job["state"] == "completed" and job["completed"] == 1
        assert job["trials"][0]["metrics"]["params"] == {param: value}
        assert job["trials"][0]["metrics"]["inputs"] == app.state.studio.options["releases"]
        assert not job.get("model_calls") and not app.state.studio.registry.granted(job)
        assert call_log.list_calls(app.state.studio.state, rid) == []
        baseline = meta(c, layer, source=rid)
        changed = draft(c, baseline, f"{param}={other}")
        renamed = draft(c, baseline, "命名为 复测", changed["draft_id"])
        assert renamed["config"] == changed["config"] | {"name": "复测"}
        assert renamed["config"]["params"][param] == other
        result = post(c, "start", confirm(baseline, renamed))
        assert result["run_id"] != rid and c.get(url).json() == job
        assert len(c.get("/api/studio/jobs").json()) == 2
        assert marker.read_bytes() == before


def test_simulation_uses_a_separate_ledger_and_pinned_starting_config(workspace):
    app = open_app(workspace)
    with client(app) as c:
        m = meta(c, "L5")
        first = draft(c, m, "初始资金 1000，费率 10 bp，滑点 0 bp")
        second = draft(c, m, "name=Paper", first["draft_id"])
        expected = m["initial"] | {
            "name": "Paper",
            "initial_cash": 1000,
            "fee_bps": 10,
            "slippage_bps": 0,
        }
        assert second["config"] == expected and second["trials"] is None
        assert c.get("/api/studio/books").json() == []
        account = post(c, "start", confirm(m, second))["account_id"]
        url = "/api/studio/books/" + account
        for _ in range(3):
            app.state.studio.tick()
        source = c.get(url).json()
        assert source["initial_cash"] == 1000 and source["name"] == "Paper"
        assert source["config"]["strategy_sha"] == expected["strategy_sha"]
        assert source["config"]["fee_bps"] == 10 and source["config"]["slippage_bps"] == 0
        assert source["fills"] and source["seq"] == 3
        edit = meta(c, "L5", source=account)
        change = draft(c, edit, "symbols=A,B")
        change = draft(c, edit, "fee_bps=5, initial_cash=2000", change["draft_id"])
        assert change["config"] == edit["initial"] | {
            "symbols": ["A", "B"],
            "fee_bps": 5,
            "initial_cash": 2000,
        }
        new_id = post(c, "start", confirm(edit, change))["account_id"]
        assert new_id != account and c.get(url).json() == source
        copy = c.get("/api/studio/books/" + new_id).json()
        assert copy["cash"] == copy["initial_cash"] == 2000 and copy["seq"] == 0
        assert copy["config"]["fee_bps"] == 5 and copy["fills"] == []
        assert copy["config"]["symbols"] == ["A", "B"]


@pytest.mark.parametrize("layer", LAYERS)
def test_consent_is_bound_to_scope_session_and_latest_draft(workspace, layer):
    app = open_app(workspace)
    with client(app) as c, client(app) as stranger:
        m = meta(c, layer)
        payload = request(m)
        p = draft(c, m, "Use current settings", key="origin")
        start = confirm(m, p)
        post(stranger, "start", start, code="ASSISTANT_INVALID_DRAFT")
        post(stranger, "generate", payload | {"prior": p["draft_id"]}, code="ASSISTANT_INVALID_DRAFT")
        post(stranger, "generate", request(m, "Use current settings"), "origin", "ASSISTANT_SCOPE")
        post(stranger, "cancel", {"run_id": m["run_id"], "target": "origin"}, code="ASSISTANT_SCOPE")
        post(c, "generate", payload, "origin", "IDEMPOTENCY_CONFLICT")
        post(c, "generate", payload | {"binding": "0" * 64}, code="ASSISTANT_SCOPE")
        post(c, "generate", payload | {"run_id": "0" * 64}, code="ASSISTANT_SCOPE")
        post(c, "generate", payload | {"target": "bad"}, code="ASSISTANT_SCOPE")
        post(c, "start", start | {"digest": "9" * 64}, code="ASSISTANT_INVALID_DRAFT")
        for change in ({"name": ""}, {"name": "x" * 81}, {"confirm": 1}, {"config": m["initial"]}):
            post(c, "start", start | change, code="INVALID_COMMAND")
        for change in (
            {"message": ""},
            {"message": "x" * 2401},
            {"confirm_calls": 1},
            {"prior": []},
            {"extra": "bad"},
            {"model": {}},
        ):
            post(c, "generate", payload | change, code="INVALID_COMMAND")
        stop = {"run_id": m["run_id"], "target": "origin"}
        assert post(c, "cancel", stop)["status"] == "cancelled"
        post(c, "start", start, code="ASSISTANT_INVALID_DRAFT")
        assert (
            post(c, "generate", request(m, "Use current settings"), "origin")["status"] == "cancelled"
        )
        assert not c.get("/api/studio/jobs").json() and not c.get("/api/studio/books").json()


@pytest.mark.parametrize("layer", LAYERS)
def test_request_and_draft_are_one_shot_under_racing_commands(workspace, layer):
    app = open_app(workspace)
    with client(app) as c:
        m = meta(c, layer)
        p = draft(c, m, "使用当前配置")
        start = confirm(m, p)
        with ThreadPoolExecutor(2) as pool:

            def attempt(key):
                return c.post(URL, json={"command_id": key, "action": "start", "payload": start})

            results = list(pool.map(attempt, ("a", "b")))
        assert sorted(r.status_code for r in results) == [200, 422]
        assert (
            next(r for r in results if r.status_code == 422).json()["code"] == "ASSISTANT_INVALID_DRAFT"
        )
        assert sum(len(c.get("/api/studio/" + k).json()) for k in ("jobs", "books")) == 1


def test_offline_search_unlock_restore_and_invalid_input(workspace):
    app = open_app(workspace)
    with client(app) as c:
        m = meta(c)
        fixed = draft(c, m, "lookback=3")
        a = draft(c, m, "lookback=auto, seed=42", fixed["draft_id"])
        assert a["config"]["params"] == {"plugin": "drift"} and a["config"]["seed"] == 42
        b = draft(c, m, "搜索 2 组", a["draft_id"])
        assert b["trials"] == 2 and b["config"]["candidates"] == 2
        d = draft(c, m, "恢复原配置", b["draft_id"])
        assert d["config"] == m["initial"]
        assert draft(c, m, "Search 3 trials")["trials"] == 3
        for msg, code in [
            ("lookback=4", "INVALID_PARAMS"),
            ("搜索 4 组", "SEARCH_SPACE_EXHAUSTED"),
            ("budget=0", "INVALID_CONFIG"),
            ("budget=10001", "BUDGET_LIMIT"),
            ("lookback=3, 执行脚本", "ASSISTANT_UNSUPPORTED"),
            ("lookback=3, lookback=5", "ASSISTANT_UNSUPPORTED"),
            ("?", "ASSISTANT_UNSUPPORTED"),
            ("count=3", "ASSISTANT_UNSUPPORTED"),
        ]:
            post(c, "generate", request(m, msg), code=code)
        assert not c.get("/api/studio/jobs").json()


def test_book_window_limits_mode_and_frozen_benchmark(workspace):
    app = open_app(workspace)
    with client(app) as c:
        m = meta(c, "L5")
        base = m["initial"]
        for msg, mode in (("每日模拟", "daily"), ("历史回放", "replay"), ("mode=daily", "daily")):
            assert draft(c, m, msg)["config"] == base | {"mode": mode}
        period = f"start={base['start']}, end_excl={base['end_excl']}"
        assert draft(c, m, period)["config"] == base
        for msg in (
            "start=2020-01-01",
            "end_excl=2099-01-01",
            "start=2025-02-30",
            "initial_cash=0",
            "fee_bps=-1",
            "slippage_bps=10000",
            "fee_bps=10000",
            "symbols=A,Z",
            "symbols=A,A",
            "mode=live",
            f"start={base['end_excl']}",
        ):
            post(c, "generate", request(m, msg), code="INVALID_PLAN")
        post(c, "generate", request(m, "benchmark=B"), code="ASSISTANT_UNSUPPORTED")
        assert not c.get("/api/studio/books").json()
