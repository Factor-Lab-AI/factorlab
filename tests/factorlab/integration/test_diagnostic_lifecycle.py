"""Exercise normal installed interfaces against the same project's append-only segments."""

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from factorlab import diagnostics
from factorlab.six import studio
from test_l1_inference import channel
from test_project_studio import client, open_app, original, workspace

__all__ = ["channel", "original", "workspace"]


def command(root: Path, *args: str):
    return subprocess.run(
        [sys.executable, "-B", "-m", "factorlab", "logs", "--project", root, *args],
        capture_output=True,
        text=True,
        timeout=8,
    )


def test_readonly_logs_can_be_used_even_if_plugins_are_broken(workspace):
    root = workspace[0]
    with diagnostics.bind(root):
        diagnostics.emit("cli.finish", code="NO_SCORE", level="ERROR", status="failed")
    (root / "factors/drift.py").write_text("raise AssertionError('must not import plugins')")
    snapshot = {p: p.read_bytes() for p in (root / "artifacts/logs").glob("*") if p.is_file()}
    result = command(root, "--level", "ERROR", "--code", "NO_SCORE")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["result"]["items"][0]["code"] == "NO_SCORE"
    invalid = command(root, "--trace-id", "/private/synthetic")
    assert invalid.returncode == 1 and json.loads(invalid.stderr) == {"error": "LOG_FILTER_INVALID"}
    assert snapshot and snapshot == {
        p: p.read_bytes() for p in (root / "artifacts/logs").glob("*") if p.is_file()
    }


def test_start_and_idle_maintenance_end_with_the_service(workspace, monkeypatch):
    runtime = open_app(workspace).state.studio
    seen = []
    swept = threading.Event()

    def observe(root):
        assert root == workspace[0]
        seen.append(threading.current_thread().name)
        if len(seen) >= 2:
            swept.set()
        return {"ok": True, "removed": 0}

    monkeypatch.setattr(diagnostics, "sweep", observe)
    monkeypatch.setattr(studio, "_CLEANUP_INTERVAL", 0.03, raising=False)
    with runtime._clocks(10):
        assert swept.wait(2)
    assert len(seen) >= 2 and seen[0] != seen[1]
    done = len(seen)
    threading.Event().wait(0.09)
    assert len(seen) == done
    items = diagnostics.query(workspace[0], component="server")["result"]["items"]
    assert [v["event"] for v in items] == ["server.stop", "server.start"]


def test_bad_background_task_yields_bounded_code_not_traceback(workspace, monkeypatch):
    rt = open_app(workspace).state.studio
    ran = threading.Event()

    def failure():
        ran.set()
        raise RuntimeError("PRIVATE_SENTINEL")

    monkeypatch.setattr(rt, "tick", failure)
    with rt._clocks(0.1):
        assert ran.wait(2)
    items = diagnostics.query(workspace[0], level="ERROR")["result"]["items"]
    assert items and items[0]["code"] == "WORKER_FAILED" and items[0]["worker"] == "tick"
    assert "PRIVATE_SENTINEL" not in json.dumps(items)


def test_failed_log_maintenance_is_visible_once_until_recovery(workspace, monkeypatch):
    runtime = open_app(workspace).state.studio
    recovered = threading.Event()
    n = 0

    def sweep(root):
        nonlocal n
        n += 1
        if n <= 2:
            return {"ok": False, "errors": ["LOG_CLEANUP_FAILED", "PRIVATE_SENTINEL"]}
        recovered.set()
        return {"ok": True}

    monkeypatch.setattr(diagnostics, "sweep", sweep)
    monkeypatch.setattr(studio, "_CLEANUP_INTERVAL", 0.03)
    with runtime._clocks(10):
        assert recovered.wait(2)
    items = diagnostics.query(workspace[0], component="worker")["result"]["items"]
    assert [(item["worker"], item["event"], item["code"]) for item in items] == [
        ("maintenance", "worker.recover", ""),
        ("maintenance", "worker.error", "LOG_CLEANUP_FAILED"),
    ]
    assert "PRIVATE_SENTINEL" not in json.dumps(items)


def test_queue_failure_without_a_job_never_masks_original_error(workspace, monkeypatch):
    runtime = open_app(workspace).state.studio
    monkeypatch.setattr(
        runtime.jobs,
        "step",
        lambda: {
            "action": "advance",
            "ok": False,
            "error": "INVALID_PLUGIN",
            "run_id": None,
        },
    )
    with diagnostics.bind(workspace[0]):
        runtime.advance()
    result = diagnostics.query(workspace[0], component="worker")["result"]["items"]
    assert len(result) == 1 and result[0]["code"] == "INVALID_PLUGIN"
    assert "object_ref" not in result[0]


def test_same_trace_browser_api_model_disk_reopen_and_command(channel, workspace):
    app, c, p, output, calls = channel
    root = workspace[0]
    text = '{"question":"数据行不离开业务仓"}'
    output.write_text(text)
    message = dict(action="generate", command_id="only-one", payload=p)
    result = c.post("/api/studio/production", json=message)
    assert result.status_code == 200
    tid = result.headers["X-Trace-Id"]
    item = dict(event="browser.action", trace_id=tid, page="produce", duration_ms=254)
    assert c.put("/api/studio/diagnostics/events", json={"events": [item]}).json()["accepted"] == 1
    endpoint = "/api/studio/diagnostics?trace_id=" + tid
    report = c.get(endpoint).json()
    timeline = report["trace"]["events"]
    assert {e["event"] for e in timeline} == {
        "browser.action",
        "api.request",
        "api.command",
        "model.start",
        "model.result",
    }
    assert report["models"]["total"] == 1 and report["models"]["by_result"]["success"] == 1
    assert all(e["trace_id"] == tid for e in timeline)
    assert report["models"]["cost_usd"]["known_total"] is None
    assert command(root, "--trace-id", tid).returncode == 0
    assert len(calls.read_text().splitlines()) == 1
    with client(open_app(workspace)) as other:
        assert other.get(endpoint).json()["trace"] == report["trace"]
    logs = b"".join(f.read_bytes() for f in (root / "artifacts/logs").glob("*.jsonl"))
    for raw in [
        text,
        p["message"],
        "数据行不离开业务仓",
        str(root),
        "only-one",
        c.headers["X-CSRF-Token"],
    ]:
        assert raw.encode() not in logs


def test_project_preferences_and_hypotheses_are_mounted_on_installed_runtime(workspace):
    app = open_app(workspace)
    with client(app) as tab:
        expected = app.state.studio.run.summary["project_id"]
        data = tab.get("/api/studio/preferences")
        assert data.status_code == 200 and data.json()["project_id"] == expected
        for layer in ("L2", "L3", "L4"):
            listing = tab.get("/api/studio/hypotheses?layer=" + layer)
            assert listing.ok if hasattr(listing, "ok") else listing.is_success
            assert listing.json()["plugins"] == [] and listing.json()["layer"] == layer
        assert not diagnostics.query(workspace[0], component="model")["result"]["items"]


@pytest.mark.parametrize("setting,enabled", [(None, True), ("0", False), ("invalid", False)])
def test_studio_advertises_hypothesis_support_without_calling_a_model(
    workspace, monkeypatch, setting, enabled
):
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS", raising=False)
    if setting is None:
        monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)
    else:
        monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", setting)
    with client(open_app(workspace)) as tab:
        assert tab.get("/api/studio/options").json().get("hypothesis_generation") is enabled
        assert tab.get("/api/studio/hypotheses?layer=L3").json()["calls_enabled"] is enabled
        assert diagnostics.query(workspace[0], component="model")["result"]["items"] == []
