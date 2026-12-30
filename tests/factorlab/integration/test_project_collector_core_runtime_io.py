

from test_project_collector_core_runtime_atomic import (
    root, RUN, SPEC, CODE, outcome, folder, collect_source, save_collector,
    get_collector, store, collection_rows, index,
)


def test_iofailure(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    original = store.write

    def full(fd, name, data, **kwargs):
        if name == "manifest.json":
            raise OSError("sensitive")
        original(fd, name, data, **kwargs)

    monkeypatch.setattr(store, "write", full)
    result = outcome(collect_source, root, pin)
    info = get_collector(root, RUN, pin)
    assert result == "COLLECTION_FAILED" and info["status"] == "failed" and not index(root, pin)


def test_registerfail(root, monkeypatch):
    import json
    pin = save_collector(root, SPEC, CODE)
    original = store.write

    def failed(fd, name, data, **kwargs):
        if name == "receipt.json" and json.loads(data)["receipt"]["releases"]:
            raise OSError("sensitive")
        original(fd, name, data, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(store, "write", failed)
        result = outcome(collect_source, root, pin)
    assert not index(root, pin) and outcome(collection_rows, root, RUN, pin) == "SOURCE_NOT_FOUND"
    restored = collect_source(root, pin)
    assert result == "COLLECTION_FAILED" and restored["collected"] and len(index(root, pin)) == 1
