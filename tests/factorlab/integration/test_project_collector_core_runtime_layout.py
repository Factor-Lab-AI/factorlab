

import json
from test_project_collector_core_runtime_history import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector,
    get_collector, list_collectors, store, collection_rows, index,
)
from factorlab.production.collectors import snapshot


def test_contract(root):
    pin = save_collector(root, SPEC, CODE)
    info = collect_source(root, pin)["latest"]
    with store.context(root, RUN) as ctx, store.source(ctx, pin) as fd:
        receipt, _ = ctx.load(fd, pin)
        releases = snapshot.publish(ctx, fd, receipt, ROWS, info["collected_at"])
        expected = [dict(owner=ctx.owner, source_id=pin, release_sha256=info['release_sha256'],
                         collected_at=info['collected_at'])]
    assert releases == expected


def test_manifest(root):
    pin = save_collector(root, SPEC, CODE)
    info = collect_source(root, pin)["latest"]
    doc = json.loads((root / info["files"][1]).read_bytes())
    assert (doc.get("source_id"), doc.get("spec")) == (pin, SPEC)


def test_inspect(root):
    pin = save_collector(root, SPEC, CODE)
    info = collect_source(root, pin)["latest"]
    doc = json.loads((root / info["files"][1]).read_bytes())
    with store.context(root, RUN) as ctx, store.source(ctx, pin) as fd:
        try:
            result = snapshot.inspect(fd, index(root, pin)[0], SPEC)
        except TypeError as error:
            result = str(error)
    assert result == doc
