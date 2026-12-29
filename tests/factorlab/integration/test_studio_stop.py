"""Shutdown before signal replay, with the outer clock stack kept for startup failures."""

from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager

import pytest
import uvicorn
from test_studio_ownership import free_port, project as project

from factorlab import diagnostics
from factorlab.six import studio


def _server_events(root):
    return diagnostics.query(root, component="server")["result"]["items"]


def _idle():
    assert not any(t.name.startswith("studio-") for t in threading.enumerate())


@pytest.mark.parametrize("phase", ["normal", "server", "startup", "request", "teardown", "partial"])
def test_owned_workers_stop_on_every_exit_and_preserve_application_context(
    project, monkeypatch, phase
):
    context = []
    collected = []
    compose = studio._compose

    class Fault(Exception):
        pass

    def build(*args):
        app = compose(*args)
        prior = app.router.lifespan_context

        @asynccontextmanager
        async def lifetime(instance):
            async with prior(instance):
                context.append("open")
                if phase == "startup":
                    raise Fault("startup")
                try:
                    yield {"active": True}
                finally:
                    context.append("close")
                    if phase == "teardown":
                        raise Fault("teardown")

        app.router.lifespan_context = lifetime
        return app

    def run(server, sockets):
        if phase == "server":
            raise Fault("server")
        app = server.config.app

        async def enter():
            async with app.router.lifespan_context(app) as state:
                assert state == {"active": True}
                assert len(collected) == 4 and all(t.is_alive() for t in collected)
                if phase == "request":
                    raise Fault("request")

        try:
            asyncio.run(enter())
        finally:
            # Before Uvicorn hands SIGTERM back to the OS, workers must already be gone.
            assert not any(t.is_alive() for t in collected)
            assert [r["event"] for r in _server_events(project)] == ["server.stop", "server.start"]

    launch = threading.Thread.start

    def start(thread):
        if thread.name.startswith("studio-"):
            if phase == "partial" and len(collected) == 2:
                raise Fault("partial")
            collected.append(thread)
        return launch(thread)

    monkeypatch.setattr(studio, "_compose", build)
    monkeypatch.setattr(uvicorn.Server, "run", run)
    monkeypatch.setattr(threading.Thread, "start", start)
    port = free_port()
    if phase == "normal":
        studio.serve(project, port, 60)
    else:
        with pytest.raises(Fault, match=phase):
            studio.serve(project, port, 60)
    if phase in ("startup", "server", "partial"):
        assert context == (["open"] if phase == "startup" else [])
    else:
        assert context == ["open", "close"]
    _idle()
    rows = _server_events(project)
    assert len(rows) == 2
    assert rows[0]["trace_id"] == rows[1]["trace_id"]
    assert rows[0]["duration_ms"] >= 0
    assert len(collected) == (2 if phase == "partial" else 4)
    assert studio.project_app(project).state.studio.run.summary["run_id"] == rows[0]["run_id"]


def test_logging_io_failure_during_stop_is_reported_once_without_masking_shutdown(
    project, monkeypatch
):
    write = diagnostics.storage.append_line

    def partial(root, line):
        if b'"server.stop"' in line:
            raise OSError("PRIVATE_SENTINEL")
        return write(root, line)

    def run(server, sockets):
        app = server.config.app

        async def leave():
            async with app.router.lifespan_context(app):
                raise KeyboardInterrupt

        asyncio.run(leave())

    monkeypatch.setattr(diagnostics.storage, "append_line", partial)
    monkeypatch.setattr(uvicorn.Server, "run", run)
    with pytest.raises(KeyboardInterrupt):
        studio.serve(project, free_port(), 60)
    _idle()
    data = diagnostics.query(project)
    assert data["health"]["write_failures"] == 1
    assert data["health"]["last_write_error"] == "LOG_WRITE_FAILED"
    assert "PRIVATE_SENTINEL" not in str(data)
    assert [r["event"] for r in _server_events(project)] == ["server.start"]
