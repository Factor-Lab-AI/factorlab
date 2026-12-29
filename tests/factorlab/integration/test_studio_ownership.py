"""A second process must never reconcile a live command in the first Studio."""
import json
import socket
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest
import uvicorn

from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.scaffold import ProjectError, create
from factorlab.six import studio


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    create(root)
    execute(load_project(root))
    monkeypatch.setattr(studio, "_dist", lambda: tmp_path)
    return root


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def intents(rt):
    with closing(sqlite3.connect(rt.registry.path)) as db:
        return db.execute("SELECT resource,command_id FROM intents").fetchall()


def test_worker_owner_rejects_reinitialization_before_private_access(project, monkeypatch):
    runtime = studio.project_app(project).state.studio
    touched = []
    bind = studio._bind

    def observe(*args, **kwargs):
        if kwargs.get("initialize"):
            touched.append("binding")
        return bind(*args, **kwargs)

    monkeypatch.setattr(studio, "_bind", observe)
    with runtime.workers(60):
        with pytest.raises(ProjectError, match="STUDIO_BUSY"):
            studio.project_app(project)
        assert not touched
    assert studio.project_app(project).state.studio.state == runtime.state


def test_lock_precedes_recovery_and_protects_an_interrupted_receipt(project, monkeypatch):
    class StopAfterCommit(Exception):
        pass

    config = dict(name="study", layer="L2", dataset="project", generations=1, iterations=1,
                  candidates=1, patience=0, min_delta=0.0, budget=1, seed=3,
                  profile_id="", params={"plugin": "drift"})
    result = {}
    observed = []
    monkeypatch.setattr(studio.Runtime, "advance", lambda self: None)

    def run(server, sockets):
        runtime = server.config.app.state.studio
        original = runtime.jobs.command

        def interrupted(*args):
            assert intents(runtime) == [("jobs", "started")]
            # Use the real CLI startup in a second process and a different TCP port.
            child = subprocess.run([sys.executable, "-B", "-c",
                "from pathlib import Path; import sys; from factorlab.six import studio; "
                "from factorlab.__main__ import main; studio._dist = lambda: Path(sys.argv[1]); "
                "sys.exit(main(['studio','--project',sys.argv[1],'--port',sys.argv[2]]))",
                str(project), str(free_port())], text=True, capture_output=True, timeout=15)
            assert child.returncode == 1 and not child.stdout
            assert json.loads(child.stderr) == {"error": "STUDIO_BUSY"}
            observed.extend(intents(runtime))
            result.update(original(*args))
            raise StopAfterCommit

        monkeypatch.setattr(runtime.jobs, "command", interrupted)
        with pytest.raises(StopAfterCommit):
            runtime.registry.dispatch(runtime, "jobs", "start", config, "started")
        assert runtime.jobs.receipt("started") == result and result["ok"]
        assert runtime.registry.list("records") == []

    monkeypatch.setattr(uvicorn.Server, "run", run)
    studio.serve(project, free_port(), 60)
    restarted = studio.project_app(project).state.studio
    assert observed == [("jobs", "started")]
    assert not intents(restarted)
    assert [r["command_id"] for r in restarted.registry.list("records")] == ["started"]
    assert restarted.registry.changes(0) == [{"seq": 1, "resource": "jobs"}]
    again = studio.project_app(project).state.studio
    assert again.registry.dispatch(again, "jobs", "start", config, "started") == result
    assert len(again.jobs.list()) == len(again.registry.list("records")) == 1
    assert again.registry.changes(0) == [{"seq": 1, "resource": "jobs"}]
