

import pytest
from test_project_collector_core_runtime_history import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector, change, VARIABLE,
    get_collector, list_collectors, store, collection_rows, index,
)


def test_stage(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    original = store.write

    def interrupt(fd, name, data, **kwargs):
        original(fd, name, data, **kwargs)
        if name == "artifact.sqlite":
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(store, "write", interrupt)
        with pytest.raises(KeyboardInterrupt):
            collect_source(root, pin)
    info = get_collector(root, RUN, pin)
    assert info["status"] == "failed" and info["latest"] is None
    assert index(root, pin) == [] and outcome(collection_rows, root, RUN, pin) == "SOURCE_NOT_FOUND"
    assert not [p for p in folder(root, pin).iterdir() if p.is_dir()]


def test_staged(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    original = store.write

    def corrupt(fd, name, data, **kwargs):
        if name == "artifact.sqlite":
            data = data + b"garbage"
        original(fd, name, data, **kwargs)

    monkeypatch.setattr(store, "write", corrupt)
    result = outcome(collect_source, root, pin)
    assert result == "ARTIFACT_INTEGRITY" and index(root, pin) == [] and not [
        p for p in folder(root, pin).iterdir() if p.is_dir()
    ]


def test_stagedmanifest(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    original = store.write

    def partial(fd, name, data, **kwargs):
        original(fd, name, data[:8] if name == "manifest.json" else data, **kwargs)

    monkeypatch.setattr(store, "write", partial)
    result = outcome(collect_source, root, pin)
    assert result == "ARTIFACT_INTEGRITY" and index(root, pin) == []
