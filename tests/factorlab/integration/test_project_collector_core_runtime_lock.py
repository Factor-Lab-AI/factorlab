

from test_project_collector_core_runtime_history import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector, change, VARIABLE,
    get_collector, list_collectors, store, collection_rows, index,
)


def test_conflict(root):
    pin = save_collector(root, SPEC, CODE)
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True):
        result = outcome(collect_source, root, pin)
    assert result == "COLLECTION_BUSY" and index(root, pin) == []


def test_running(root, monkeypatch):
    from factorlab.production.collectors import runner
    pin = save_collector(root, SPEC, VARIABLE)
    old = change(root, pin, 2)
    original = runner.execute
    seen = []

    def observe(*args):
        info = get_collector(root, RUN, pin)
        page = collection_rows(root, RUN, pin)
        conflict = outcome(collect_source, root, pin)
        seen.append((info["status"], info["latest"], page["rows"], conflict))
        return original(*args)

    monkeypatch.setattr(runner, "execute", observe)
    change(root, pin, 3)
    assert seen == [("running", old, ROWS, "COLLECTION_BUSY")]
