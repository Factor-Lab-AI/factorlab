

from test_project_collector_core_runtime_clock import expired, root, outcome


def test_cleanupcode(root, monkeypatch):
    def denied(*args):
        raise PermissionError("private")

    result = outcome(expired, root, monkeypatch, denied)
    assert result == ("COLLECTION_FAILED", [], ["wait"])
