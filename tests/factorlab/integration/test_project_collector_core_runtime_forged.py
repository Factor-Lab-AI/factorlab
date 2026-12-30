

import json
from factorlab.production.collectors.schema import digest, canonical
from test_project_collector_core_runtime_history import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector, change, VARIABLE,
    get_collector, list_collectors, store, collection_rows, index,
)


def reseal(root, edit):
    pin = save_collector(root, SPEC, CODE)
    info = collect_source(root, pin)["latest"]
    manifest = root / info["files"][1]
    doc = json.loads(manifest.read_bytes())
    edit(doc)
    data = canonical(doc)
    manifest.write_bytes(data)
    manifest.parent.rename(manifest.parent.with_name(digest(data)))
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as fd:
        receipt, _ = ctx.load(fd, pin)
        receipt["releases"][0]["release_sha256"] = digest(data)
        ctx.commit(fd, receipt)
    return outcome(collection_rows, root, RUN, pin)


def test_forged(root):
    assert reseal(root, lambda doc: doc.update(script_sha256="f"*64)) == "ARTIFACT_INTEGRITY"


def test_rebind(root):
    assert reseal(root, lambda doc: doc.update(run_id="a"*64)) == "ARTIFACT_INTEGRITY"


def test_wrongtable(root):
    assert reseal(root, lambda doc: doc.update(table="other")) == "ARTIFACT_INTEGRITY"


def test_wrongcount(root):
    assert reseal(root, lambda doc: doc.update(row_count=5)) == "ARTIFACT_INTEGRITY"


def test_dates(root):
    assert reseal(root, lambda doc: doc.update(start="2000-01-01")) == "ARTIFACT_INTEGRITY"
