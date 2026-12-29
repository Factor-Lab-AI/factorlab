"""Trace one server exchange to a safe, bounded project log. No external providers."""

import json
import re
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_assistant_dialogue import post as assistant_post
from test_assistant_dialogue import request as assistant_request
from test_assistant_scope import meta
from test_l1_inference import channel
from test_project_studio import client, open_app, original, workspace

from factorlab import diagnostics
from factorlab.web.six import studio

__all__ = ["channel", "original", "workspace"]
ENDPOINT = "/api/studio/diagnostics"
BROWSER = ENDPOINT + "/events"
PRIVATE = "PRIVATE_SENTINEL"


@pytest.fixture
def capture(monkeypatch):
    events = []

    def record(event, **fields):
        events.append(dict(event=event, **fields))
        return True

    monkeypatch.setattr(diagnostics, "emit", record)
    return events


def trace(response, code=None):
    assert re.fullmatch("[a-f0-9]{32}", response.headers.get("x-trace-id", "")), response.text[:100]
    if code:
        assert response.headers["x-error-code"] == code
        if not response.is_success:
            assert response.json()["code"] == code
    return response.headers["x-trace-id"]


def test_stable_http_errors_and_worker_failures_never_return_untrusted_messages(
    workspace, capture, monkeypatch
):
    app = open_app(workspace)
    error = studio._public(ValueError(PRIVATE), app.state.studio.diagnostics)
    assert error.code == "INVALID_REQUEST"
    with TestClient(app, base_url="http://127.0.0.1") as tab:
        response = tab.get("/api/studio/options")
        assert response.status_code == 401
        trace(response, "SESSION_REQUIRED")
        trace(tab.get("/api/session"))
        trace(tab.put(BROWSER, json={}), "CSRF_REJECTED")
        trace(tab.get("/api/" + PRIVATE + "?token=" + PRIVATE), "NOT_FOUND")
    with client(app) as tab:
        bad = tab.post(
            "/api/studio/production", content=b"{bad", headers={"Content-Type": "application/json"}
        )
        trace(bad, "INVALID_JSON")
        log = tab.get("/api/studio/options")
        first = trace(log)
        assert first != trace(tab.get("/api/studio/options", headers={"x-trace-id": first}))
        assert "x-error-code" not in log.headers
        monkeypatch.setattr(app.state.studio, "channels", lambda: 1 / 0)
        failure = tab.get("/api/studio/channels")
        assert failure.status_code == 500
        trace(failure, "INTERNAL_ERROR")
        assert "division" not in failure.text and "Traceback" not in failure.text
    assert any(r["event"] == "api.request" and r.get("http_status") == 401 for r in capture)
    assert not any(
        x in json.dumps(capture) for x in (PRIVATE, "127.0.0.1", str(workspace[0]), "csrf_token")
    )


def test_browser_events_are_session_bound_allowlisted_and_rate_limited(workspace, capture):
    with client(open_app(workspace)) as tab:
        key = trace(tab.get("/api/studio/options"))
        body = dict(
            events=[
                dict(event="browser.page", page="research"),
                dict(event="browser.action", page="research", trace_id=key, duration_ms=84),
            ]
        )
        res = tab.put(BROWSER, json=body)
        assert res.status_code == 200 and res.json() == dict(ok=True, accepted=2)
        actual = [r for r in capture if r["event"].startswith("browser.")]
        assert [r["page"] for r in actual] == ["research"] * 2 and actual[-1]["duration_ms"] == 84
        entry = body["events"][0]
        for payload in (
            {"events": []},
            {},
            {"events": [entry] * 21},
            {"events": [None]},
            *(
                {"events": [entry, entry | extra]}
                for extra in (
                    {"event": "model.result"},
                    {"level": "ERROR"},
                    {"duration_ms": True},
                    {"duration_ms": -10},
                    {"page": "?key=" + PRIVATE},
                    {"trace_id": "bad"},
                    {"code": PRIVATE},
                    {"message": PRIVATE},
                    {"page": []},
                )
            ),
        ):
            trace(tab.put(BROWSER, json=payload), "LOG_EVENT_INVALID")
        trace(
            tab.put(
                BROWSER,
                content=b'{"events":[],"events":[]}',
                headers={"Content-Type": "application/json"},
            ),
            "LOG_EVENT_INVALID",
        )
        trace(tab.put(BROWSER, json={"events": ["x" * 17000]}), "TOO_LARGE")
        assert len([r for r in capture if r["event"].startswith("browser.")]) == 2
        assert PRIVATE not in str(capture)
        for _ in range(12):
            response = tab.put(BROWSER, json={"events": [entry] * 20})
            if response.status_code == 429:
                break
        assert response.status_code == 429
        trace(response, "LOG_RATE_LIMITED")
        assert tab.get("/api/studio/options").status_code == 200


def test_readonly_analysis_never_queries_other_runs_or_writes_its_own_log(
    workspace, capture, monkeypatch
):
    app = open_app(workspace)
    called = []

    def read(root, **args):
        called.append((root, args))
        return {"v": 1}

    monkeypatch.setattr(diagnostics, "query", read)
    with client(app) as tab:
        capture.clear()
        r = tab.get(ENDPOINT + "?level=ERROR&limit=15&status=failed&layer=L2")
        assert r.status_code == 200 and r.json() == {"v": 1}
        assert called == [
            (
                workspace[0],
                dict(
                    level="ERROR",
                    limit="15",
                    status="failed",
                    layer="L2",
                    run_id=app.state.studio.run.summary["run_id"],
                ),
            )
        ]
        assert not capture
        for text in ("run_id=" + "f" * 64, "code=A&code=B", "path=" + PRIVATE):
            trace(tab.get(ENDPOINT + "?" + text), "INVALID_QUERY")
        assert len(called) == 1
        for code, expected in (
            ("LOG_FILTER_INVALID", 422),
            ("LOG_PATH_UNSAFE", 409),
            ("LOG_UNAVAILABLE", 503),
        ):

            def fail(*args, **kwargs):
                raise ValueError(code)

            monkeypatch.setattr(diagnostics, "query", fail)
            denied = tab.get(ENDPOINT)
            assert denied.status_code == expected
            trace(denied, code)


def test_requests_link_browser_command_and_model_without_leaking_payload_or_double_counting(
    channel, capture
):
    app, tab, p, output, calls = channel
    output.write_text(json.dumps({"question": "请补充具体时间范围"}))
    body = dict(
        action="generate",
        command_id="request-" + PRIVATE,
        payload=p | {"message": "本轮用户机密描述"},
    )
    reply = tab.post("/api/studio/production", json=body)
    assert reply.json()["status"] == "clarify"
    key = trace(reply)
    assert key != trace(tab.post("/api/studio/production", json=body))
    assert len(calls.read_text().splitlines()) == 1
    results = [r for r in capture if r["event"] == "model.result"]
    assert len(results) == 1 and results[0]["result_type"] == "question"
    assert results[0]["operation"] == "production" and results[0]["skill"] == "factorlab-data"
    commands = [r for r in capture if r["event"] == "api.command"]
    assert len(commands) == 2 and commands[0]["command_ref"] == commands[1]["command_ref"]
    assert re.fullmatch("[a-f0-9]{64}", commands[0]["command_ref"])
    output.write_text('{"recipe":{"days":false}}')
    result = tab.post("/api/studio/production", json=body | {"command_id": "other"})
    trace(result, "CHANNEL_OUTPUT_SCHEMA_INVALID")
    output.write_text('{"patch":{"keep":true}}')
    active = meta(tab, "L3")
    data = assistant_request(active, "不修改配置", model=p["model"], confirm_calls=True)
    assistant_post(tab, "generate", data)
    result = [r for r in capture if r["event"] == "model.result"][-1]
    assert result["result_type"] == "patch" and result["skill"] == "factorlab-models"
    assert result["result_fields"] == ["keep"]
    text = json.dumps(capture, ensure_ascii=False)
    for secret in (
        PRIVATE,
        "本轮用户机密描述",
        "请补充具体时间范围",
        "不修改配置",
        str(app.state.studio.project.root),
    ):
        assert secret not in text


def test_business_failure_on_successful_transport_is_still_searchable(
    workspace, capture, monkeypatch
):
    app = open_app(workspace)
    monkeypatch.setattr(
        app.state.studio.registry,
        "dispatch",
        lambda *a, **k: dict(ok=True, ready=False, reason="TEST_FAILED"),
    )
    with client(app) as c:
        r = c.post("/api/studio/team", json=dict(action="test", command_id="probe", payload={}))
        assert r.status_code == 200 and not r.json()["ready"]
        trace(r, "TEST_FAILED")
        assert any(
            e["event"] == "api.request" and e.get("code") == "TEST_FAILED" and e["level"] == "ERROR"
            for e in capture
        )


def test_new_endpoints_do_not_bypass_run_guards_or_forward_arbitrary_payloads(
    workspace, monkeypatch
):
    runtime_app = open_app(workspace)
    runtime = runtime_app.state.studio
    sent = []
    monkeypatch.setattr(runtime.registry, "preferences", lambda: dict(schema=1), raising=False)

    def hook(*args, **kwargs):
        sent.append((args, kwargs))
        return dict(ok=True)

    monkeypatch.setattr(runtime.registry, "dispatch", hook)
    monkeypatch.setattr(
        runtime,
        "hypotheses",
        SimpleNamespace(listing=lambda layer: {"layer": layer}, dispatch=hook),
        raising=False,
    )
    with client(runtime_app) as tab:
        assert tab.get("/api/studio/preferences").json() == {"schema": 1}
        assert tab.get("/api/studio/hypotheses?layer=L2").json() == {"layer": "L2"}
        trace(tab.get("/api/studio/hypotheses?layer=L2&layer=L3"), "INVALID_QUERY")
        body = dict(action="chat", command_id=uuid.uuid4().hex, payload={"layer": "L2"})
        res = tab.put("/api/studio/preferences", json=body)
        assert res.ok if hasattr(res, "ok") else res.is_success
        assert sent[-1][0][1] == "preferences"
        assert tab.post("/api/studio/preferences", json=body).status_code == 405
        assert tab.post("/api/studio/hypotheses", json=body | {"action": "generate"}).json()["ok"]
        assert len(sent) == 2
        for bad in (body | {"unknown": PRIVATE}, body | {"command_id": False}):
            trace(tab.put("/api/studio/preferences", json=bad), "INVALID_COMMAND")
        assert len(sent) == 2
