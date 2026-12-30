"""Limits of the physical database and manifest together."""
import json

from test_project_collector_core_runtime import SPEC, CODE, root, RUN, store, outcome
from factorlab.production.collectors import collect_source, collection_rows, save_collector


def test_physical(root):
    pin = save_collector(root, SPEC, CODE)
    db, meta = [root/file for file in collect_source(root, pin)["latest"]["files"]]
    with db.open("r+b") as stream:
        stream.truncate(100 << 20)
    doc = json.loads(meta.read_bytes())
    doc["file_sha256"] = store.digest(db.read_bytes())
    meta.write_bytes(store.canonical(doc))
    release = store.digest(meta.read_bytes())
    db.parent.rename(db.parent.with_name(release))
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as fd:
        receipt, _ = ctx.load(fd, pin)
        receipt["releases"][0]["release_sha256"] = release
        ctx.commit(fd, receipt)
    assert outcome(collection_rows, root, RUN, pin) == "ARTIFACT_INTEGRITY"
