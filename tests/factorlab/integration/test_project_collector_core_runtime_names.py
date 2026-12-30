

from test_project_collector_core_runtime_atomic import (
    root, RUN, SPEC, CODE, outcome, collect_source, save_collector, store, collection_rows,
)


def test_dirname(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    collect_source(root, pin)
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as fd:
        receipt, _ = ctx.load(fd, pin)
        receipt["releases"][0]["release_sha256"] = "pending"
        ctx.commit(fd, receipt)
    opened = []
    original = store.directory

    def watch(fd, *names, **kwargs):
        opened.extend(names)
        return original(fd, *names, **kwargs)

    monkeypatch.setattr(store, "directory", watch)
    result = outcome(collection_rows, root, RUN, pin)
    assert result == "SOURCE_INTEGRITY" and "pending" not in opened
