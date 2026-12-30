

from test_project_collector_core_runtime_atomic import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector,
    get_collector, store, collection_rows, index,
)


def test_drift(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    original = store.write

    def change_run(fd, name, data, **kwargs):
        original(fd, name, data, **kwargs)
        if name == "manifest.json":
            (root / "artifacts/current.json").write_text("{}")

    monkeypatch.setattr(store, "write", change_run)
    result = outcome(collect_source, root, pin)
    assert result == "SOURCE_INTEGRITY" and not index(root, pin) and not [
        f for f in folder(root, pin).iterdir() if f.is_dir()
    ]


def test_postmove(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    original = store.move_new

    def partial(fd, temp, name):
        original(fd, temp, name)
        if temp.startswith(".stage-"):
            (folder(root, pin) / name / "manifest.json").write_bytes(b"{}")

    monkeypatch.setattr(store, "move_new", partial)
    result = outcome(collect_source, root, pin)
    assert result == "ARTIFACT_INTEGRITY" and not index(root, pin)


def test_scriptchange(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    original = store.move_new

    def modified(fd, temp, name):
        original(fd, temp, name)
        if temp.startswith(".stage-"):
            (root / "production/collectors" / pin / "collect.py").write_text(CODE + "# changed\n")

    monkeypatch.setattr(store, "move_new", modified)
    result = outcome(collect_source, root, pin)
    assert result == "SOURCE_INTEGRITY" and not index(root, pin)
