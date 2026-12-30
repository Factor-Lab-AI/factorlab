

import pytest
from test_project_collector_core_runtime_atomic import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector,
    get_collector, store, collection_rows, index,
)
from test_project_collector_core_runtime_repeat import files


def test_orphan(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    original = store.move_new

    def interrupted(fd, temp, name):
        original(fd, temp, name)
        if temp.startswith(".stage-"):
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(store, "move_new", interrupted)
        with pytest.raises(KeyboardInterrupt):
            collect_source(root, pin)
    old = files(root, pin)
    assert len(old) == 2 and not index(root, pin)
    assert outcome(collection_rows, root, RUN, pin) == "SOURCE_NOT_FOUND"
    result = outcome(collect_source, root, pin)
    assert isinstance(result, dict) and result["collected"] and files(root, pin) == old


def test_damaged(root):
    pin = save_collector(root, SPEC, CODE)
    info = collect_source(root, pin)["latest"]
    db = root / info["files"][0]
    db.write_bytes(b"partial")
    old = files(root, pin)
    result = outcome(collect_source, root, pin)
    assert result == "ARTIFACT_INTEGRITY" and files(root, pin) == old and len(index(root, pin)) == 1
