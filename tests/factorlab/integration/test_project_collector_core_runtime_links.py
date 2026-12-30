

from test_project_collector_core_runtime_history import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector, change, VARIABLE,
    get_collector, list_collectors, store, collection_rows, index,
)


def test_links(root):
    pin = save_collector(root, SPEC, CODE)
    db, manifest = [root / f for f in collect_source(root, pin)["latest"]["files"]]
    alias = root / "alias"
    alias.hardlink_to(db)
    hard = outcome(collection_rows, root, RUN, pin)
    alias.unlink()
    manifest.rename(alias)
    manifest.symlink_to(alias)
    soft = outcome(get_collector, root, RUN, pin)
    manifest.unlink()
    alias.rename(manifest)
    db.parent.rename(alias)
    db.parent.symlink_to(alias)
    parent = outcome(collection_rows, root, RUN, pin)
    assert hard == parent == "ARTIFACT_INTEGRITY" and isinstance(soft, dict) and soft["status"] == "integrity_error"


def test_foreign(root):
    pin = save_collector(root, SPEC, CODE)
    collect_source(root, pin)
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as fd:
        receipt, _ = ctx.load(fd, pin)
        receipt["releases"][0]["owner"] = "9"*64
        ctx.commit(fd, receipt)
    assert outcome(collection_rows, root, RUN, pin) == "SOURCE_INTEGRITY"


def test_cross(root):
    import shutil

    pin = save_collector(root, SPEC, CODE)
    collect_source(root, pin)
    other = save_collector(root, SPEC, CODE + "# distinct\n")
    entry = collect_source(root, other)["latest"]
    sha = entry["release_sha256"]
    shutil.copytree(folder(root, other) / sha, folder(root, pin) / sha)
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as fd:
        receipt, _ = ctx.load(fd, pin)
        receipt["releases"] = index(root, other)
        ctx.commit(fd, receipt)
    assert outcome(get_collector, root, RUN, pin) == "SOURCE_INTEGRITY"
    assert outcome(collection_rows, root, RUN, pin) == "SOURCE_INTEGRITY"
