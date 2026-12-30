

from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, outcome, collect_source, save_collector, store, collection_rows,
)


def test_beforestart(root, monkeypatch):
    script = CODE.replace("return", "open('entered', 'w').close()\n    return")
    pin = save_collector(root, SPEC, script)
    original = store.write

    def changed(fd, name, data, **kw):
        original(fd, name, data, **kw)
        if name == "receipt.json":
            (root / "production/collectors" / pin / "collect.py").write_text(CODE)

    monkeypatch.setattr(store, "write", changed)
    result = outcome(collect_source, root, pin)
    assert result == "SOURCE_INTEGRITY" and not (root / "entered").exists()


def test_detach(root, monkeypatch):
    from test_project_collector_core_runtime import folder
    pin = save_collector(root, SPEC, CODE)
    original = store.move_new
    moved = root / "previous"

    def detached(fd, temp, name):
        original(fd, temp, name)
        if temp.startswith(".stage-"):
            folder(root, pin).rename(moved)
            folder(root, pin).mkdir()

    monkeypatch.setattr(store, "move_new", detached)
    result = outcome(collect_source, root, pin)
    import json
    receipt = json.loads((moved / "receipt.json").read_bytes())["receipt"]
    assert result == "SOURCE_INTEGRITY" and not receipt["releases"]


def test_predetach(root, monkeypatch):
    from test_project_collector_core_runtime import folder
    script = CODE.replace("return", "open('entered', 'w').close()\n    return")
    pin = save_collector(root, SPEC, script)
    original = store.write
    moved = root / "previous"

    def detached(fd, name, data, **kw):
        original(fd, name, data, **kw)
        if name == "receipt.json" and not moved.exists():
            folder(root, pin).rename(moved)
            folder(root, pin).mkdir()

    monkeypatch.setattr(store, "write", detached)
    result = outcome(collect_source, root, pin)
    assert result == "SOURCE_INTEGRITY" and not (root / "entered").exists()
