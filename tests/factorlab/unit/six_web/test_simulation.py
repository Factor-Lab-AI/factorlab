"""Simulation status normalization, restricted idempotent commands and audit log."""
from __future__ import annotations

import re
import threading

from starlette.testclient import TestClient

from conftest import StandInController, json_body, start_session, valid_start_payload


def _post_command(client, session, body, **headers):
    merged = {"Content-Type": "application/json", "X-CSRF-Token": session["csrf"]}
    merged.update(headers)
    return client.post(
        "/api/simulation/commands",
        content=body if isinstance(body, str) else json_body(body),
        headers=merged,
    )


def _command(command_id: str, action: str = "start", payload=None):
    return {
        "command_id": command_id,
        "action": action,
        "payload": valid_start_payload() if payload is None else payload,
    }


def test_status_normalizes_controller_state_and_drops_unknown_fields(app_client, controller):
    start_session(app_client)
    controller.status_payload["secret_field"] = "do-not-return"
    controller.status_payload["positions"]["AAA"]["debug_private"] = "hidden"
    response = app_client.get("/api/simulation/status")
    assert response.status_code == 200, response.text
    status = response.json()
    assert status["active"] is True
    assert status["account_id"] == "acc-demo"
    assert status["state"] == "running"
    assert status["revision"] == 3
    assert status["seq"] == 12
    assert status["last_event_at"] == "2026-01-08T21:00:00.000000Z"
    assert status["initial_cash"] == 100000.0
    assert status["cash"] == 44998.0
    assert status["nav"] == 101234.5
    assert status["total_return"] == 0.012345
    assert status["positions"] == {
        "AAA": {"quantity": 100, "last_price": 101.0, "market_value": 10100.0}
    }
    assert status["fills"][0]["fill_id"] == "f-001"
    assert status["orders"][0]["order_id"] == "o-001"
    assert len(status["nav_history"]) == 4
    assert status["config"]["strategy"] == "strategy/top2/v1"
    assert "secret_field" not in status and "do-not-return" not in response.text
    assert "debug_private" not in status["positions"]["AAA"]
    assert controller.status_calls >= 1


def test_status_handles_no_active_account_and_bad_values(app_client, controller):
    start_session(app_client)
    controller.status_payload = {}
    response = app_client.get("/api/simulation/status")
    assert response.status_code == 200
    status = response.json()
    assert status["active"] is False
    assert status["account_id"] is None and status["state"] is None
    assert status["revision"] is None and status["seq"] is None
    assert status["initial_cash"] is None and status["cash"] is None and status["nav"] is None
    assert status["positions"] == {}
    assert status["fills"] == [] and status["orders"] == [] and status["nav_history"] == []
    assert status["config"] is None
    assert status["strategy_sha"] is None and status["refs"] is None
    assert status["decision"] is None and status["target_id"] is None
    assert status["tasks"] == []

    controller.status_payload = {
        "account_id": None,
        "state": None,
        "positions": {},
        "fills": [],
        "orders": [],
        "nav_history": [],
        "config": None,
    }
    assert app_client.get("/api/simulation/status").json()["active"] is False

    controller.status_payload = {
        "account_id": "acc-edge",
        "state": "paused",
        "revision": True,
        "seq": "9",
        "cash": float("nan"),
        "nav": float("inf"),
        "total_return": -0.25,
        "positions": {
            "BBB": {"quantity": 5, "last_price": None, "market_value": 12, "secret": "x"},
            "BAD": "not-a-mapping",
        },
        "fills": [{"fill_id": "f-9", "bad": float("-inf")}, "not-a-mapping"],
        "orders": [{"order_id": "o-9", "meta": {"nested": [1, 2]}}],
        "nav_history": [{"at": "2026-01-05", "nav": 100.0}],
        "config": {"strategy": "strategy/top2/v1", "nested": {"ok": True}},
    }
    response = app_client.get("/api/simulation/status")
    assert response.status_code == 200
    status = response.json()
    assert status["active"] is True
    assert status["revision"] is None and status["seq"] is None
    assert status["cash"] is None and status["nav"] is None
    assert status["total_return"] == -0.25
    assert status["positions"] == {"BBB": {"quantity": 5, "last_price": None, "market_value": 12}}
    assert status["fills"] == [{"fill_id": "f-9", "bad": None}]
    assert status["orders"] == [{"order_id": "o-9", "meta": {"nested": [1, 2]}}]
    assert status["config"] == {"strategy": "strategy/top2/v1", "nested": {"ok": True}}


def test_status_exposes_version_traceability_fields_and_fill_ids(app_client, controller):
    start_session(app_client)
    strategy_sha = "a" * 64
    controller.status_payload.update({
        "strategy_sha": strategy_sha,
        "refs": {"strategy": strategy_sha, "dataset": "b" * 64},
        "decision": {"decision_id": "d-001", "target_id": "target-001"},
        "target_id": "target-001",
        "tasks": [{"task_id": "task-1", "state": "running", "message": "运行中"}],
    })
    controller.status_payload["fills"][0].update({
        "decision": "d-001",
        "target_id": "target-001",
        "strategy_sha": strategy_sha,
    })
    response = app_client.get("/api/simulation/status")
    assert response.status_code == 200, response.text
    status = response.json()
    assert status["strategy_sha"] == strategy_sha
    assert status["refs"] == {"strategy": strategy_sha, "dataset": "b" * 64}
    assert status["decision"] == {"decision_id": "d-001", "target_id": "target-001"}
    assert status["target_id"] == "target-001"
    assert status["fills"][0]["decision"] == "d-001"
    assert status["fills"][0]["target_id"] == "target-001"
    assert status["fills"][0]["strategy_sha"] == strategy_sha
    assert status["tasks"] == [{"task_id": "task-1", "state": "running", "message": "运行中"}]


def test_symbols_have_no_business_count_cap(app_client, controller):
    session = start_session(app_client)
    symbols = [f"S{index:05d}" for index in range(12000)]
    payload = {**valid_start_payload(), "symbols": symbols}
    response = _post_command(app_client, session, _command("cmd-many-symbols", payload=payload))
    assert response.status_code == 200, response.text[:300]
    assert len(controller.command_calls) == 1
    assert controller.command_calls[0][1]["symbols"] == symbols


def test_status_controller_failures_are_generic_and_do_not_leak(app_client, controller):
    start_session(app_client)
    controller.status_error = RuntimeError("secret /tmp/very-private/path")
    response = app_client.get("/api/simulation/status")
    assert response.status_code == 502
    assert response.json()["code"] == "CONTROLLER_ERROR"
    assert "secret" not in response.text and "/tmp/very-private" not in response.text
    assert "暂时不可用" in response.json()["message"]

    controller.status_error = None
    controller.status_payload = ["not", "a", "dict"]
    response = app_client.get("/api/simulation/status")
    assert response.status_code == 502
    assert response.json()["code"] == "CONTROLLER_INVALID_RESPONSE"


def test_command_start_calls_controller_once_and_replays_idempotently(app_client, controller):
    session = start_session(app_client)
    body = _command("cmd-start-1")
    first = _post_command(app_client, session, body)
    assert first.status_code == 200, first.text
    payload = first.json()
    assert payload["command_id"] == "cmd-start-1"
    assert payload["action"] == "start"
    assert payload["replayed"] is False
    assert payload["receipt"] == {
        "ok": True,
        "command_id": "cmd-start-1",
        "action": "start",
        "state": "running",
        "revision": 4,
        "status": "accepted",
    }
    assert len(controller.command_calls) == 1
    action, sent_payload, command_id = controller.command_calls[0]
    assert action == "start" and command_id == "cmd-start-1"
    assert sent_payload == valid_start_payload()
    assert sent_payload is not body["payload"]

    replay = _post_command(app_client, session, body)
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["receipt"] == payload["receipt"]
    assert len(controller.command_calls) == 1

    audit = app_client.get("/api/simulation/commands")
    assert audit.status_code == 200
    data = audit.json()
    assert data["total"] == 1 and len(data["items"]) == 1
    entry = data["items"][0]
    assert entry["seq"] == 1
    assert entry["command_id"] == "cmd-start-1"
    assert entry["action"] == "start"
    assert entry["operator"] == "local"
    assert entry["status"] == "accepted"
    assert entry["task_id"] is None and entry["error_code"] is None
    assert re.fullmatch(r"[0-9a-f]{64}", entry["request_sha256"])
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z", entry["at"])
    assert "100000" not in audit.text and "strategy/top2" not in audit.text
    workspaces = app_client.get("/api/workspaces").json()
    trace = next(item for item in workspaces["workspaces"] if item["id"] == "trace")
    assert trace["count"] == 1


def test_same_command_id_with_different_content_conflicts(app_client, controller):
    session = start_session(app_client)
    first = _post_command(app_client, session, _command("cmd-conflict-1"))
    assert first.status_code == 200
    changed = valid_start_payload()
    changed["initial_cash"] = 200000
    conflict = _post_command(app_client, session, _command("cmd-conflict-1", payload=changed))
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "COMMAND_CONFLICT"
    other_action = _post_command(
        app_client, session, _command("cmd-conflict-1", action="pause", payload={"expected_revision": 3})
    )
    assert other_action.status_code == 409
    assert other_action.json()["code"] == "COMMAND_CONFLICT"
    assert len(controller.command_calls) == 1

    fresh = _post_command(app_client, session, _command("cmd-conflict-2"))
    assert fresh.status_code == 200
    assert len(controller.command_calls) == 2
    audit = app_client.get("/api/simulation/commands").json()
    assert audit["total"] == 2
    assert [item["seq"] for item in audit["items"]] == [2, 1]


def test_rejected_receipt_is_replayed_audited_and_task_ids_recorded(app_client, controller):
    session = start_session(app_client)
    controller.command_results = [{"ok": False, "error": "STALE_REVISION"}]
    body = _command("cmd-pause-reject", action="pause", payload={"account": "acc-demo", "expected_revision": 2})
    first = _post_command(app_client, session, body)
    assert first.status_code == 200
    assert first.json()["replayed"] is False
    assert first.json()["receipt"] == {"ok": False, "error": "STALE_REVISION"}
    replay = _post_command(app_client, session, body)
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["receipt"] == {"ok": False, "error": "STALE_REVISION"}
    assert len(controller.command_calls) == 1
    entry = app_client.get("/api/simulation/commands").json()["items"][0]
    assert entry["status"] == "rejected" and entry["error_code"] == "STALE_REVISION"

    controller.command_results = [
        {"ok": True, "command_id": "cmd-resume-r", "action": "resume", "state": "running",
         "revision": 5, "status": "accepted", "task_id": "task-42"}
    ]
    accepted = _post_command(
        app_client, session, _command("cmd-resume-r", action="resume", payload={})
    )
    assert accepted.status_code == 200
    entry = app_client.get("/api/simulation/commands").json()["items"][0]
    assert entry["status"] == "accepted" and entry["task_id"] == "task-42"
    assert entry["action"] == "resume"


def test_controller_exceptions_and_bad_receipts_are_502_and_not_cached(app_client, controller):
    session = start_session(app_client)
    body = _command("cmd-error-1")
    controller.command_error = RuntimeError("secret /tmp/secret-controller")
    failed = _post_command(app_client, session, body)
    assert failed.status_code == 502
    assert failed.json()["code"] == "CONTROLLER_ERROR"
    assert "secret" not in failed.text and "/tmp/secret" not in failed.text
    assert len(controller.command_calls) == 1
    audit = app_client.get("/api/simulation/commands").json()
    assert audit["total"] == 1
    assert audit["items"][0]["status"] == "failed"
    assert audit["items"][0]["error_code"] == "CONTROLLER_ERROR"

    controller.command_error = None
    retried = _post_command(app_client, session, body)
    assert retried.status_code == 200, retried.text
    assert retried.json()["replayed"] is False
    assert len(controller.command_calls) == 2
    assert app_client.get("/api/simulation/commands").json()["total"] == 2

    controller.command_results = [["not", "a", "receipt"]]
    invalid = _post_command(app_client, session, _command("cmd-bad-receipt"))
    assert invalid.status_code == 502
    assert invalid.json()["code"] == "CONTROLLER_INVALID_RESPONSE"
    failure = app_client.get("/api/simulation/commands").json()["items"][0]
    assert failure["status"] == "failed" and failure["error_code"] == "CONTROLLER_INVALID_RESPONSE"

    controller.command_results = [{"ok": "yes"}]
    invalid_ok = _post_command(app_client, session, _command("cmd-bad-ok"))
    assert invalid_ok.status_code == 502
    assert invalid_ok.json()["code"] == "CONTROLLER_INVALID_RESPONSE"


def test_command_validation_rejects_unsafe_or_incomplete_requests(app_client, controller):
    session = start_session(app_client)
    base = valid_start_payload()
    bad_start_payloads = []
    for missing in list(base):
        payload = dict(base)
        del payload[missing]
        bad_start_payloads.append(payload)
    bad_start_payloads.extend([
        {**base, "sql": "SELECT * FROM bars"},
        {**base, "initial_cash": 0},
        {**base, "initial_cash": -5},
        {**base, "initial_cash": True},
        {**base, "initial_cash": "100000"},
        {**base, "symbols": "AAA"},
        {**base, "symbols": []},
        {**base, "symbols": [""]},
        {**base, "symbols": [123]},
        {**base, "symbols": ["AAA", "AAA"]},
        {**base, "symbols": ["A B"]},
        {**base, "start": "not-a-date"},
        {**base, "end_excl": "2026-02-30"},
        {**base, "start": "2026-01-10", "end_excl": "2026-01-10"},
        {**base, "start": "2026-01-11", "end_excl": "2026-01-10"},
        {**base, "start": "2026-01-05T00:00:00"},
        {**base, "frequency": ""},
        {**base, "frequency": "1 d"},
        {**base, "frequency": 1},
        {**base, "benchmark": ""},
        {**base, "benchmark": 123},
        {**base, "benchmark": "bad\nvalue"},
        {**base, "strategy": "/etc/passwd"},
        {**base, "strategy": "../escape"},
        {**base, "strategy": "strategy/../../x"},
        {**base, "strategy": "~/.ssh/key"},
        {**base, "strategy": "http://example/x"},
        {**base, "strategy": "strategy\\v1"},
        {**base, "strategy": "strategy//v1"},
        {**base, "strategy": "strategy/v1\n"},
        {**base, "strategy": "a" * 300},
        {**base, "strategy": 123},
        {**base, "fee_bps": -1},
        {**base, "fee_bps": "1"},
        {**base, "slippage_bps": -0.1},
        {**base, "currency": ""},
        {**base, "currency": "US D"},
        {**base, "expected_revision": -1},
        {**base, "expected_revision": True},
        {**base, "account": ""},
    ])
    for index, payload in enumerate(bad_start_payloads):
        response = _post_command(app_client, session, _command(f"cmd-bad-{index}", payload=payload))
        assert response.status_code == 422, (index, payload, response.text)
        assert response.json()["code"] == "INVALID_COMMAND", (index, payload, response.text)

    bad_bodies = [
        ["not-a-dict"],
        {"command_id": "cmd-x", "action": "start"},
        {"command_id": "cmd-x", "action": "start", "payload": base, "extra": 1},
        {"command_id": "", "action": "start", "payload": base},
        {"command_id": "has space", "action": "start", "payload": base},
        {"command_id": "x" * 200, "action": "start", "payload": base},
        {"command_id": 123, "action": "start", "payload": base},
        {"command_id": "cmd-x", "action": "buy", "payload": base},
        {"command_id": "cmd-x", "action": "sql", "payload": base},
        {"command_id": "cmd-x", "action": "", "payload": base},
        {"command_id": "cmd-x", "action": 1, "payload": base},
        {"command_id": "cmd-x", "action": "start", "payload": ["not-a-dict"]},
    ]
    for index, body in enumerate(bad_bodies):
        response = _post_command(app_client, session, body)
        assert response.status_code == 422, (index, body, response.text)
        assert response.json()["code"] == "INVALID_COMMAND", (index, body, response.text)

    for action in ("pause", "resume", "stop"):
        for payload in (
            {"sql": "DROP TABLE x"},
            {"expected_revision": -1},
            {"expected_revision": True},
            {"account": ""},
            {"account": "bad\naccount"},
            "not-a-dict",
        ):
            response = _post_command(
                app_client, session, _command(f"cmd-bad-{action}-{abs(hash(str(payload))) % 10000}", action=action, payload=payload)
            )
            assert response.status_code == 422, (action, payload, response.text)
            assert response.json()["code"] == "INVALID_COMMAND"

    malformed = _post_command(app_client, session, "{not-json")
    assert malformed.status_code == 400 and malformed.json()["code"] == "INVALID_JSON"
    nan_body = '{"command_id":"cmd-nan","action":"start","payload":{"x":NaN}}'
    nan_response = _post_command(app_client, session, nan_body)
    assert nan_response.status_code == 400 and nan_response.json()["code"] == "INVALID_JSON"
    assert controller.command_calls == []

    valid_special = {**base, "start": "2026-01-05T00:00:00Z", "end_excl": "2026-01-10T00:00:00+00:00",
                     "initial_cash": 50000.5, "symbols": ["600000.SH"], "fee_bps": 2.5, "currency": "CNY"}
    for index, action in enumerate(("start", "pause", "resume", "stop")):
        payload = valid_special if action == "start" else {"account": "acc-demo", "expected_revision": 1}
        response = _post_command(app_client, session, _command(f"cmd-good-{index}", action=action, payload=payload))
        assert response.status_code == 200, (action, response.text)
    assert [call[0] for call in controller.command_calls] == ["start", "pause", "resume", "stop"]
    assert controller.command_calls[0][1] == valid_special


def test_commands_audit_pagination_validation(app_client, controller):
    session = start_session(app_client)
    for index in range(3):
        response = _post_command(app_client, session, _command(f"cmd-page-{index}"))
        assert response.status_code == 200
    page1 = app_client.get("/api/simulation/commands", params={"page": 1, "page_size": 2}).json()
    assert page1["total"] == 3 and page1["page"] == 1 and page1["page_size"] == 2
    assert [item["seq"] for item in page1["items"]] == [3, 2]
    page2 = app_client.get("/api/simulation/commands", params={"page": 2, "page_size": 2}).json()
    assert [item["seq"] for item in page2["items"]] == [1]
    for params in ({"page": 0}, {"page_size": 101}, {"sql": "SELECT 1"}):
        bad = app_client.get("/api/simulation/commands", params=params)
        assert bad.status_code == 422 and bad.json()["code"] == "INVALID_QUERY"


def test_concurrent_duplicate_commands_execute_controller_once(release_set):
    from factorlab.web.six import create_app

    controller = StandInController()
    controller.command_delay = 0.15
    app = create_app(release_set["root"], controller)
    clients = [TestClient(app), TestClient(app)]
    sessions = [start_session(client) for client in clients]
    body = json_body(_command("cmd-concurrent-1"))
    barrier = threading.Barrier(2)
    results = []

    def send(index: int) -> None:
        barrier.wait()
        results.append(_post_command(clients[index], sessions[index], body))

    threads = [threading.Thread(target=send, args=(index,)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for client in clients:
        client.close()
    assert all(response.status_code == 200 for response in results), [r.text for r in results]
    assert len(controller.command_calls) == 1
    receipts = [response.json()["receipt"] for response in results]
    assert receipts[0] == receipts[1]
    assert sorted(response.json()["replayed"] for response in results) == [False, True]
