

from contextlib import closing
import json
import sqlite3

from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, outcome, collect_source, save_collector, store, collection_rows,
)


def inconsistent(root, sql):
    pin = save_collector(root, SPEC, CODE)
    db, manifest = [root / x for x in collect_source(root, pin)["latest"]["files"]]
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(sql)
        conn.commit()
    data = json.loads(manifest.read_bytes())
    data["file_sha256"] = store.digest(db.read_bytes())
    manifest.write_bytes(store.canonical(data))
    release = store.digest(manifest.read_bytes())
    db.parent.rename(db.parent.with_name(release))
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as fd:
        receipt, _ = ctx.load(fd, pin)
        receipt["releases"][0]["release_sha256"] = release
        ctx.commit(fd, receipt)
    return outcome(collection_rows, root, RUN, pin)


def test_shape(root):
    result = inconsistent(root, "alter table quotes add column extra TEXT")
    assert result == "ARTIFACT_INTEGRITY"


def test_wrongtype(root):
    result = inconsistent(root, "update quotes set v='text'")
    assert result == "ARTIFACT_INTEGRITY"
