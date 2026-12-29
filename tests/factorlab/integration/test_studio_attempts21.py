"""Synthetic handoffs, including recovery while a provider response is outstanding."""

import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from factorlab.jobs import bridge
from test_project_studio import client as project_client, open_app, original, workspace


@pytest.fixture
def scenario(workspace, monkeypatch):
    import factorlab.jobs as jobs

    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    history = []

    def begin(state, run, profile, **kw):
        assert not history or kw.get("previous_id") == history[-1]["id"]
        row = dict(
            id=str(len(history) + 1),
            role="researcher",
            run_id=run["run_id"],
            state="running",
            handoff_id=run["handoff"]["handoff_id"],
            profile_id=profile["id"],
        )
        history.append(row)
        return row

    def finish(state, call_id, *, error="", cost_usd=None):
        history[int(call_id) - 1].update(
            state="failed" if error else "success", error=error, cost_usd=cost_usd
        )

    def recover(state, *, committed):
        for row in history:
            if row["state"] == "running":
                row["state"] = "success" if committed(row["id"]) else "interrupted"

    log = SimpleNamespace(
        begin=begin,
        finish=finish,
        list_calls=lambda state, rid: history,
        recover=recover,
    )
    monkeypatch.setitem(sys.modules, "factorlab.jobs.call_log", log)
    monkeypatch.setattr(jobs, "call_log", log, raising=False)
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://localhost:65530/v1")
    app = open_app(workspace)
    rt = app.state.studio
    dispatch = lambda kind, act, data, key: rt.registry.dispatch(
        rt, kind, act, data, key
    )
    pids = [
        dispatch(
            "profiles",
            "save",
            dict(name=name, mode="compatible", provider="LOCAL", model=name),
            name,
        )["id"]
        for name in ("one", "two")
    ]
    data = dict(
        name="demo",
        dataset="project", confirm_calls=True,
        layer="L2",
        params={"plugin":"drift"},
        profile_id="",
        generations=1,
        iterations=1,
        candidates=1,
        budget=1,
        patience=0,
        min_delta=0,
        seed=7,
        design=dict(
            version=2,
            mode="explore",
            hypothesis="test",
            formula="",
            max_calls=2,
            role_limits={"researcher": 2},
            roles=dict(
                lead="", researcher=pids[0], engineer="", analyst="", reviewer=""
            ),
        ),
    )
    rid = dispatch("jobs", "start", data, "start")["run_id"]
    rt.advance()
    calls = []

    def respond(profile, hand, cfg):
        calls.append(profile["id"])
        if len(calls) == 1:
            raise ValueError("private /tmp/path")
        return {"lookback": 8}

    monkeypatch.setattr(bridge, "request_proposal", respond)
    with project_client(app) as client:
        client.get("/api/session")
        detail = lambda: client.get("/api/studio/jobs/" + rid).json()
        job = detail()
        retry = dict(
            run_id=rid,
            handoff_id=job["handoff"]["handoff_id"],
            profile_id=pids[1],
            expected_revision=job["revision"],
            previous_id="1",
        )
        yield SimpleNamespace(
            rt=rt,
            rid=rid,
            retry=retry,
            history=history,
            pids=pids,
            detail=detail,
            dispatch=dispatch,
            calls=calls,
            reset=lambda: open_app(workspace).state.studio,
            log=log,
        )


def test_retry_once(scenario):
    x = scenario
    x.rt.bridge()
    x.rt.bridge()
    info = x.detail()
    assert len(info.get("model_calls", [])) == 1 and x.calls == x.pids[:1]
    assert info["bridge_status"] == "manual_required" and "private" not in str(
        info["model_calls"]
    )
    assert info["model_profiles"][0]["model"] == "one"

    def submit(k):
        try:
            return x.dispatch("models", "retry", x.retry, k)
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = list(pool.map(submit, ["a", "b"]))
    assert bool(a) != bool(b) and x.calls == x.pids[:1]
    key = "a" if a else "b"
    assert x.detail()["bridge_status"] == "requested"
    with pytest.raises(ValueError, match="CONFLICT"):
        x.dispatch("models", "retry", dict(x.retry, profile_id=x.pids[0]), key)
    fresh = x.reset()
    fresh.bridge()
    assert x.calls == x.pids and [row["state"] for row in x.history] == [
        "failed",
        "success",
    ]
    assert submit(key) == (a or b)
    fresh.bridge()
    fresh.advance()
    assert (
        x.detail()["state"] == "completed"
        and x.detail()["config"]["design"]["roles"]["researcher"] == x.pids[0]
    )


def test_late_reply_and_failure(scenario, monkeypatch):
    x = scenario
    x.rt.bridge()
    assert x.history
    for diff in [
        dict(expected_revision=888),
        dict(previous_id="bad"),
        dict(extra=""),
        dict(handoff_id="bad"),
    ]:
        with pytest.raises(ValueError):
            x.dispatch("models", "retry", x.retry | diff, "bad")

    def reply(*args):
        x.dispatch(
            "jobs",
            "stop",
            dict(run_id=x.rid, expected_revision=x.retry["expected_revision"]),
            "stop",
        )
        return {"lookback": 8}

    monkeypatch.setattr(bridge, "request_proposal", reply)
    x.dispatch("models", "retry", x.retry, "retry")
    x.rt.bridge()
    assert x.detail()["state"] == "stopped" and x.history[-1]["state"] == "failed"


def test_retries_consume_budget(scenario, monkeypatch):
    x = scenario

    def fail(*args):
        raise RuntimeError("private")

    monkeypatch.setattr(bridge, "request_proposal", fail)
    assert hasattr(x.rt, "model_detail")
    x.rt.bridge()
    x.dispatch("models", "retry", x.retry, "retry")
    x.rt.bridge()
    assert len(x.history) == 2 and x.history[-1]["state"] == "failed"
    for prev, code in [("1", "STALE"), ("2", "LIMIT")]:
        with pytest.raises(ValueError, match=code):
            x.dispatch("models", "retry", dict(x.retry, previous_id=prev), "too-many")
    x.dispatch(
        "jobs",
        "reply",
        dict(run_id=x.rid, handoff_id=x.retry["handoff_id"], proposal={"lookback": 3}),
        "manual",
    )
    x.rt.advance()
    assert len(x.history) == 2 and x.detail()["state"] == "completed"


def test_reply_crash_recovery(scenario, monkeypatch):
    x = scenario
    x.rt.bridge()
    assert x.history
    x.dispatch("models", "retry", x.retry, "retry")

    def die(*a, **kw):
        raise SystemExit

    monkeypatch.setattr(x.log, "finish", die)
    with pytest.raises(SystemExit):
        x.rt.bridge()
    fresh = x.reset()
    fresh.bridge()
    assert x.history[-1]["state"] == "success" and x.calls == x.pids


def test_network_crash(scenario, monkeypatch):
    x = scenario

    def die(*a):
        raise SystemExit

    monkeypatch.setattr(bridge, "request_proposal", die)
    with pytest.raises(SystemExit):
        x.rt.bridge()
    fresh = x.reset()
    fresh.bridge()
    assert x.history and x.history[0]["state"] == "interrupted"
    assert x.detail()["bridge_status"] == "manual_required"


def test_http_retry_as_local(scenario, monkeypatch):
    import factorlab.jobs as jobs

    x = scenario
    adapter = SimpleNamespace(
        validate=lambda p: None, check=lambda p, **kw: {"ready": True}, _load_commands=lambda: []
    )
    monkeypatch.setitem(sys.modules, "factorlab.jobs.channels", adapter)
    monkeypatch.setattr(jobs, "channels", adapter, raising=False)
    other = dict(name="替补", provider="LOCALCMD", mode="command", model="fast",
                 revision="c" * 64, effort="")
    pid = x.dispatch("profiles", "save", other, "local")["id"]
    x.rt.bridge()
    x.dispatch("models", "retry", dict(x.retry, profile_id=pid), "switch")
    x.rt.bridge()
    assert x.calls == [x.pids[0], pid]
    assert x.history[-1]["state"] == "success"
