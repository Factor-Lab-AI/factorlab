"""Local session, origin, CSRF and response hardening for the L6 admin app."""
from __future__ import annotations

from starlette.testclient import TestClient

from conftest import json_body, start_session, valid_start_payload


def _command_body(command_id: str = "cmd-security-1") -> str:
    return json_body({
        "command_id": command_id,
        "action": "start",
        "payload": valid_start_payload(),
    })


def test_home_and_static_require_no_session_and_send_security_headers(app_client):
    response = app_client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    headers = {key.lower(): value for key, value in response.headers.items()}
    assert headers["cache-control"] == "no-store"
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["x-frame-options"] == "DENY"
    csp = headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "'unsafe-inline'" not in csp
    assert headers.get("access-control-allow-origin") is None

    static = app_client.get("/static/style.css")
    assert static.status_code == 200
    assert "text/css" in static.headers["content-type"]
    script = app_client.get("/static/app.js")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert script.headers["cache-control"] == "no-store"


def test_docs_and_openapi_are_disabled(app_client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        response = app_client.get(path)
        assert response.status_code == 404
        assert response.json()["code"] == "NOT_FOUND"


def test_session_bootstrap_sets_local_http_only_cookie_and_csrf(app_client):
    response = app_client.get("/api/session")
    assert response.status_code == 200
    body = response.json()
    assert body["operator"] == "local"
    assert body["csrf_header"] == "X-CSRF-Token"
    assert isinstance(body["csrf_token"], str) and len(body["csrf_token"]) >= 32
    cookie_header = response.headers.get("set-cookie", "")
    assert "fl6_session=" in cookie_header
    lowered = cookie_header.lower()
    assert "httponly" in lowered
    assert "samesite=strict" in lowered
    assert "path=/" in lowered
    assert "secure" not in lowered

    again = app_client.get("/api/session")
    assert again.status_code == 200
    assert again.json()["csrf_token"] == body["csrf_token"]
    assert "fl6_session=" not in again.headers.get("set-cookie", "")


def test_api_requires_a_valid_local_session(release_set, controller):
    from factorlab.web.six import create_app

    app = create_app(release_set["root"], controller)
    with TestClient(app) as anonymous:
        denied = anonymous.get("/api/workspaces")
        assert denied.status_code == 401
        assert denied.json()["code"] == "SESSION_REQUIRED"
        denied = anonymous.get("/api/simulation/status")
        assert denied.status_code == 401
        assert denied.json()["code"] == "SESSION_REQUIRED"
        post = anonymous.post(
            "/api/simulation/commands",
            content=_command_body(),
            headers={
                "Content-Type": "application/json",
                "X-CSRF-Token": "not-a-session",
                "Origin": "http://testserver",
            },
        )
        assert post.status_code == 401
        assert post.json()["code"] == "SESSION_REQUIRED"
    with TestClient(app) as stale:
        stale.cookies.set("fl6_session", "forged-session-token")
        denied = stale.get("/api/workspaces")
        assert denied.status_code == 401
        assert denied.json()["code"] == "SESSION_REQUIRED"


def test_unsafe_requests_need_csrf_same_origin_and_json(app_client, controller):
    session = start_session(app_client)
    body = _command_body()

    missing = app_client.post(
        "/api/simulation/commands",
        content=body,
        headers={"Content-Type": "application/json"},
    )
    assert missing.status_code == 403
    assert missing.json()["code"] == "CSRF_REJECTED"
    assert controller.command_calls == []

    wrong = app_client.post(
        "/api/simulation/commands",
        content=body,
        headers={"Content-Type": "application/json", "X-CSRF-Token": "wrong"},
    )
    assert wrong.status_code == 403
    assert wrong.json()["code"] == "CSRF_REJECTED"

    cross_origin = app_client.post(
        "/api/simulation/commands",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-CSRF-Token": session["csrf"],
            "Origin": "http://evil.example",
        },
    )
    assert cross_origin.status_code == 403
    assert cross_origin.json()["code"] == "ORIGIN_REJECTED"

    cross_get = app_client.get("/api/workspaces", headers={"Origin": "http://evil.example"})
    assert cross_get.status_code == 403
    assert cross_get.json()["code"] == "ORIGIN_REJECTED"

    cross_fetch = app_client.get("/api/workspaces", headers={"Sec-Fetch-Site": "cross-site"})
    assert cross_fetch.status_code == 403
    assert cross_fetch.json()["code"] == "ORIGIN_REJECTED"

    cross_referer = app_client.get("/api/workspaces", headers={"Referer": "http://evil.example/x"})
    assert cross_referer.status_code == 403
    assert cross_referer.json()["code"] == "ORIGIN_REJECTED"

    wrong_type = app_client.post(
        "/api/simulation/commands",
        content=body,
        headers={
            "Content-Type": "text/plain",
            "X-CSRF-Token": session["csrf"],
            "Origin": "http://testserver",
        },
    )
    assert wrong_type.status_code == 415
    assert wrong_type.json()["code"] == "UNSUPPORTED_MEDIA_TYPE"
    assert controller.command_calls == []

    accepted = app_client.post(
        "/api/simulation/commands",
        content=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "X-CSRF-Token": session["csrf"],
            "Origin": "http://testserver",
        },
    )
    assert accepted.status_code == 200, accepted.text
    assert len(controller.command_calls) == 1

    # Without Origin/Referer, a valid CSRF token is still accepted.
    second = app_client.post(
        "/api/simulation/commands",
        content=_command_body("cmd-security-2"),
        headers={"Content-Type": "application/json", "X-CSRF-Token": session["csrf"]},
    )
    assert second.status_code == 200, second.text
    assert len(controller.command_calls) == 2


def test_host_header_must_be_local_or_test_server(release_set, controller):
    from factorlab.web.six import create_app

    app = create_app(release_set["root"], controller)
    with TestClient(app, base_url="http://evil.example") as remote:
        response = remote.get("/api/session")
        assert response.status_code == 403
        assert response.json()["code"] == "HOST_REJECTED"
    for base_url in ("http://127.0.0.1:8765", "http://localhost:8765"):
        with TestClient(app, base_url=base_url) as local:
            response = local.get("/api/session")
            assert response.status_code == 200, response.text
            assert response.headers.get("set-cookie", "")


def test_unknown_api_paths_and_sql_like_routes_are_rejected(app_client, controller):
    session = start_session(app_client)
    for path in ("/api/unknown", "/api/sql", "/api/query", "/api/files", "/api/exec"):
        response = app_client.get(path)
        assert response.status_code == 404
        assert response.json()["code"] == "NOT_FOUND"
    response = app_client.post(
        "/api/sql",
        content=json_body({"sql": "SELECT * FROM bars"}),
        headers={"Content-Type": "application/json", "X-CSRF-Token": session["csrf"]},
    )
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"
    assert controller.command_calls == []
