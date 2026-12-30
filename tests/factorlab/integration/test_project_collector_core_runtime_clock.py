

from types import SimpleNamespace
from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, outcome, runner, store, preview_collector,
)


class Socket:
    def __init__(self):
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def fileno(self):
        return -1

    def close(self):
        pass

    def sendall(self, data):
        self.sent.append(data)


def expired(root, monkeypatch, cleanup):
    channel = Socket()
    events = []
    proc = SimpleNamespace(pid=None, poll=lambda: None, wait=lambda: events.append("wait"))
    with store.context(root, RUN) as ctx, monkeypatch.context() as m:
        m.setattr(runner, "socket", SimpleNamespace(socketpair=lambda: (channel, channel)))
        m.setattr(runner, "subprocess", SimpleNamespace(Popen=lambda *a, **kw: proc, DEVNULL=-1))
        m.setattr(runner, "os", SimpleNamespace(killpg=cleanup))
        m.setattr(runner, "monotonic", iter([0, 121]).__next__)
        result = outcome(runner.execute, ctx, preview_collector(SPEC, CODE))
    return result, channel.sent, events


def test_expired(root, monkeypatch):
    result = expired(root, monkeypatch, lambda *a: None)
    assert result == ("COLLECTION_FAILED", [], ["wait"])


def test_cleanup(root, monkeypatch):
    def denied(*args):
        raise PermissionError("private")

    try:
        result = expired(root, monkeypatch, denied)
    except PermissionError:
        result = "unsanitized cleanup error"
    assert result == ("COLLECTION_FAILED", [], ["wait"])
