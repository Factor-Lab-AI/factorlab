"""A running demo can only move to a newly verified release."""
import signal
import subprocess
from types import SimpleNamespace

from scripts import demo


class Child:
    def __init__(self, stubborn=False):
        self.stubborn = stubborn
        self.events = []
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.events.append("terminate")

    def send_signal(self, sig):
        self.events.append(sig)

    def wait(self, timeout):
        assert 0 < timeout <= 30
        if self.stubborn and len(self.events) == 1:
            raise subprocess.TimeoutExpired("studio", timeout)
        self.returncode = -15
        return -15


def test_verified_build_changes_reload_only_the_owned_child(tmp_path, monkeypatch):
    marker = tmp_path / "var/demo/current.json"
    marker.parent.mkdir(parents=True)
    marker.write_bytes(demo._encode({"release":"old"}))
    versions = [(tmp_path / k, {"release": k}) for k in ("old", "next")]
    calls, children, checks = [], [], []
    def spawn(argv, cwd, env, **_):
        assert argv[0] == cwd / ".venv/bin/python" and argv[-2:] == ["--port", "8131"]
        assert env["FACTORLAB_ENABLE_MODEL_CALLS"] == "0"
        calls.append(cwd)
        children.append(Child(stubborn=len(calls) == 1))
        return children[-1]
    def select(_):
        checks.append(marker.read_bytes())
        if len(checks) == 1:
            raise SystemExit("DEMO_BUSY")
        if marker.read_bytes() == b"broken":
            raise ValueError("invalid")
        return versions[1]
    states = iter((marker.read_bytes(), b"broken", b"broken", b"broken", b"next", None))
    def wait(_):
        value = next(states)
        if value:
            marker.write_bytes(value)
            if value != b"next": assert not children[0].events
        return not value
    monkeypatch.setattr(demo, "select", select)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    run = getattr(demo, "serve", None)
    if run:
        assert run(tmp_path, versions[0], 8131, True, SimpleNamespace(wait=wait)) == 0
    assert calls == [versions[0][0], versions[1][0]]
    assert checks == [b"broken", b"broken", b"next"]
    assert children[0].events == ["terminate", signal.SIGINT]
    assert children[1].events == ["terminate"]


def test_explicit_history_is_pinned_and_failed_bind_does_not_stop_another_server(tmp_path, monkeypatch):
    process = Child()
    def wait(_):
        process.returncode = 1
        return False
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)
    run = getattr(demo, "serve", None)
    assert callable(run)
    assert run(tmp_path, (tmp_path, {"release": "old"}), 1234, False, SimpleNamespace(wait=wait)) == 1
    assert not process.events
