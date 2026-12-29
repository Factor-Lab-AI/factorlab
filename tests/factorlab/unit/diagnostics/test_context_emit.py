"""Binding, ContextVar propagation, emit validation, privacy and projection."""

from __future__ import annotations

import asyncio
import json
import stat
from datetime import datetime, timezone
from pathlib import Path

import pytest

from factorlab import diagnostics


def _segments(root: Path) -> list[Path]:
    logs = root / "artifacts" / "logs"
    if not logs.is_dir():
        return []
    return sorted(p for p in logs.iterdir() if p.name.startswith("app-") and p.name.endswith(".jsonl"))


def _events(path: Path) -> list[dict]:
    raw = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in raw[1:] if line]


def test_bind_generates_restores_and_validates(root):
    assert diagnostics.current_trace_id() == ""
    with diagnostics.bind(root, run_id="b" * 64) as outer:
        assert len(outer) == 32 and outer == outer.lower()
        int(outer, 16)
        assert diagnostics.current_trace_id() == outer
        with diagnostics.bind(root) as inner:
            assert len(inner) == 32 and inner != outer
            assert diagnostics.current_trace_id() == inner
        assert diagnostics.current_trace_id() == outer
    assert diagnostics.current_trace_id() == ""
    explicit = "a" * 32
    with diagnostics.bind(root, trace_id=explicit) as tid:
        assert tid == explicit
        assert diagnostics.current_trace_id() == explicit
        with diagnostics.bind(root, trace_id="c" * 32) as nested:
            assert nested == "c" * 32
        assert diagnostics.current_trace_id() == explicit
    assert diagnostics.current_trace_id() == ""
    for kwargs in (
        {"trace_id": "A" * 32},
        {"trace_id": "a" * 31},
        {"trace_id": 7},
        {"run_id": "b" * 63},
        {"run_id": "B" * 64},
        {"run_id": None},
    ):
        with pytest.raises(ValueError) as exc:
            with diagnostics.bind(root, **kwargs):
                pass
        assert str(exc.value) == "LOG_BIND_INVALID"
    with pytest.raises(ValueError) as exc:
        with diagnostics.bind(None):  # type: ignore[arg-type]
            pass
    assert str(exc.value) == "LOG_BIND_INVALID"


def test_contextvar_crosses_async_and_threadpool(root):
    async def scenario():
        with diagnostics.bind(root, trace_id="d" * 32) as tid:
            assert await asyncio.to_thread(diagnostics.current_trace_id) == tid

            async def child():
                await asyncio.sleep(0)
                return diagnostics.current_trace_id()

            assert await asyncio.gather(child(), child()) == [tid, tid]
            from starlette.concurrency import run_in_threadpool

            assert await run_in_threadpool(diagnostics.current_trace_id) == tid
            with diagnostics.bind(root, trace_id="e" * 32) as inner:
                assert await asyncio.to_thread(diagnostics.current_trace_id) == inner
            assert diagnostics.current_trace_id() == tid

    asyncio.run(scenario())


def test_emit_unbound_writes_nothing(root):
    assert diagnostics.emit("cli.start") is False
    assert not (root / "artifacts").exists()
    assert diagnostics.current_trace_id() == ""


def test_emit_writes_independent_jsonl_with_schema_and_modes(root, clock):
    run_id = "b" * 64
    tid = "1" * 32
    with diagnostics.bind(root, run_id=run_id, trace_id=tid):
        assert diagnostics.emit("api.request", route="/api/studio/jobs", method="GET",
                                http_status=200, layer="L2", status="success") is True
        clock.advance(milliseconds=250)
        assert diagnostics.emit("model.result", level="WARN", code="MODEL_FAILED",
                                provider="CODEBUDDY", model="GPT-5.6", effort="default",
                                mode="command", result_kind="failure",
                                result_type="recipe", result_fields=["lookback", "window"],
                                duration_ms=120, cost_usd=0.25, input_tokens=10,
                                output_tokens=4, reply_sha256="f" * 64, item_count=2) is True
    logs = root / "artifacts" / "logs"
    assert stat.S_IMODE(logs.stat().st_mode) == 0o700
    segments = _segments(root)
    assert len(segments) == 1
    assert stat.S_IMODE(segments[0].stat().st_mode) == 0o600
    raw_lines = segments[0].read_text(encoding="utf-8").splitlines()
    header = json.loads(raw_lines[0])
    assert header["format"] == "factorlab-log/1"
    assert len(header["id"]) == 16 and header["created_at"] == "2026-12-28T12:00:00Z"
    assert segments[0].name == f"app-20261228T120000Z-{header['id']}.jsonl"
    first, second = (json.loads(line) for line in raw_lines[1:])
    assert first == {
        "v": 1, "ts": "2026-12-28T12:00:00.000Z", "trace_id": tid, "run_id": run_id,
        "component": "api", "event": "api.request", "level": "INFO", "code": "",
        "route": "/api/studio/jobs", "method": "GET", "http_status": 200,
        "layer": "L2", "status": "success",
    }
    assert second == {
        "v": 1, "ts": "2026-12-28T12:00:00.250Z", "trace_id": tid, "run_id": run_id,
        "component": "model", "event": "model.result", "level": "WARN",
        "code": "MODEL_FAILED", "duration_ms": 120, "provider": "CODEBUDDY",
        "model": "GPT-5.6", "effort": "default", "mode": "command",
        "result_kind": "failure", "result_type": "recipe",
        "result_fields": ["lookback", "window"], "reply_sha256": "f" * 64,
        "cost_usd": 0.25, "input_tokens": 10, "output_tokens": 4, "item_count": 2,
    }
    listed = diagnostics.query(root, run_id=run_id)
    assert listed["result"]["total"] == 2
    assert listed["result"]["items"][0]["event"] == "model.result"
    # Every persisted line is standalone JSONL (one JSON object per line).
    for line in raw_lines:
        assert isinstance(json.loads(line), dict)


def test_emit_drops_unknown_reserved_and_invalid_fields(root, clock):
    tid = "2" * 32
    with diagnostics.bind(root, trace_id=tid):
        ok = diagnostics.emit(
            "model.result", level="ERROR", code="bad code/path",
            duration_ms=-1, route="/api/studio/jobs/12345?token=x", method="get",
            http_status=99, resource="Jobs", action="start stop", status="Bad Status",
            command_ref="alice", object_ref="cmd-" + "a" * 60, reply_sha256="abc",
            page="home", worker="Worker One", layer="L9", operation="Gen!",
            provider="sk-secret-123", model="../etc/passwd", effort="HIGH", mode="Cli",
            skill="FactorLab", role="Researcher", result_kind="weird",
            result_type="unknown-type", reply_format="JSON", reply_bytes=True,
            cost_usd=float("nan"), input_tokens=-2, output_tokens=1.5,
            result_fields=["ok", "Bad Key"], item_count=True,
            unknown_secret="TOP_SECRET_VALUE", ts="1999-01-01T00:00:00.000Z",
            v=99, trace_id="f" * 32, run_id="x" * 64, component="evil",
            level_extra="x",
        )
        assert ok is True
    (segment,) = _segments(root)
    event = _events(segment)[0]
    assert event == {
        "v": 1, "ts": "2026-12-28T12:00:00.000Z", "trace_id": tid, "run_id": "",
        "component": "model", "event": "model.result", "level": "ERROR", "code": "",
    }
    raw = segment.read_text(encoding="utf-8")
    assert "TOP_SECRET_VALUE" not in raw and "sk-secret" not in raw


def test_emit_accepts_controlled_identifiers_and_sensitive_guard(root, clock):
    with diagnostics.bind(root, trace_id="3" * 32):
        diagnostics.emit(
            "model.result", provider="LOCAL", model="Claude-Sonnet-5", effort="default",
            mode="cli", status="ready", command_ref="c" * 64, object_ref="d" * 64,
            skill="factorlab-logs", role="researcher", result_kind="refused",
            result_type="unavailable", reply_format="json", reply_bytes=0,
            cost_usd=0, input_tokens=0, output_tokens=0, item_count=0,
            result_fields=["lookback"], duration_ms=0, route="/",
            layer="L1", operation="generate",
        )
        # Sensitive-looking values are dropped even when the shape matches.
        diagnostics.emit("api.request", provider="bearer-token", model="sk-live-abcdef",
                         route="/api/studio/jobs?x=1", command_ref="e" * 64,
                         object_ref="f" * 64, status="success")
    items = diagnostics.query(root)["result"]["items"]
    second, first = items[0], items[1]
    assert first["provider"] == "LOCAL" and first["model"] == "Claude-Sonnet-5"
    assert first["status"] == "ready" and first["route"] == "/"
    assert first["result_type"] == "unavailable" and first["result_fields"] == ["lookback"]
    assert "provider" not in second and "model" not in second and "route" not in second


def test_emit_event_level_code_and_encoding_validation(root, clock):
    with diagnostics.bind(root, trace_id="4" * 32):
        assert diagnostics.emit("evil.event") is False
        assert diagnostics.emit("api.request", level="DEBUG") is False
        assert diagnostics.emit("api.request", level="error") is False
        assert diagnostics.emit(123) is False  # type: ignore[arg-type]
        assert diagnostics.emit("api.request", level=7) is False  # type: ignore[arg-type]
        assert diagnostics.emit("api.request", code="lowercase") is True
        assert diagnostics.emit("api.request", code="X") is True
        assert diagnostics.emit("api.request", route="/\ud800") is True
        assert diagnostics.emit("api.request", model=object()) is True
    events = [e for s in _segments(root) for e in _events(s)]
    assert [e["code"] for e in events] == ["", "", "", ""]
    assert all("route" not in e and "model" not in e for e in events)
    health = diagnostics.query(root)["health"]
    assert health["write_failures"] == 5
    assert health["last_write_error"] == "LOG_INVALID_EVENT"
    assert health["status"] == "degraded"
    health_file = root / "artifacts" / "logs" / ".health.json"
    data = json.loads(health_file.read_text(encoding="utf-8"))
    assert data["write_failures"] == 5 and data["last_write_error"] == "LOG_INVALID_EVENT"
    assert str(root) not in json.dumps(data)


def test_two_projects_are_isolated_and_logs_survive_reopen(root, tmp_path, clock):
    other = tmp_path / "other"
    other.mkdir()
    with diagnostics.bind(root, trace_id="a" * 32):
        diagnostics.emit("cli.start", operation="generate")
    with diagnostics.bind(other, trace_id="a" * 32):
        diagnostics.emit("cli.finish", operation="generate")
    # Clear bindings and read both roots again; no shared state leaks across projects.
    assert diagnostics.current_trace_id() == ""
    own = diagnostics.query(root)
    peer = diagnostics.query(other)
    assert [i["event"] for i in own["result"]["items"]] == ["cli.start"]
    assert [i["event"] for i in peer["result"]["items"]] == ["cli.finish"]
    assert own["result"]["total"] == 1 and peer["result"]["total"] == 1
    assert len(_segments(root)) == 1 and len(_segments(other)) == 1
    with diagnostics.bind(root, trace_id="b" * 32):
        diagnostics.emit("cli.finish", operation="generate")
    assert diagnostics.query(root)["result"]["total"] == 2
    assert diagnostics.query(other)["result"]["total"] == 1


def test_query_does_not_mutate_and_blocks_network(root, monkeypatch):
    import socket

    with diagnostics.bind(root, trace_id="5" * 32):
        diagnostics.emit("cli.start", operation="generate")

    def forbidden(*args, **kwargs):
        raise AssertionError("network is forbidden for diagnostics")

    monkeypatch.setattr(socket, "socket", forbidden)
    logs = root / "artifacts" / "logs"
    before = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in logs.iterdir())
    result = diagnostics.query(root)
    after = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in logs.iterdir())
    assert before == after
    assert ".health.json" not in {p.name for p in logs.iterdir()}
    with pytest.raises(ValueError):
        diagnostics.query(root, level="BAD")
    assert before == sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in logs.iterdir())
    assert result["v"] == 1


def test_bind_requires_valid_root_type(root):
    # A string path is accepted like a Path; a bad type raises LOG_BIND_INVALID.
    with diagnostics.bind(str(root), trace_id="6" * 32) as tid:
        assert tid == "6" * 32
        assert diagnostics.emit("cli.start") is True


def test_event_timestamps_use_injected_utc_clock(root, clock):
    clock.current = datetime(2026, 1, 2, 3, 4, 5, 678000, tzinfo=timezone.utc)
    with diagnostics.bind(root, trace_id="7" * 32):
        diagnostics.emit("cli.start")
    item = diagnostics.query(root)["result"]["items"][0]
    assert item["ts"] == "2026-01-02T03:04:05.678Z"
