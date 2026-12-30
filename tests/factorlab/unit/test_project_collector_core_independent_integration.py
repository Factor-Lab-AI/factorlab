import json

import test_project_collector_core_independent_store as fixtures
from test_project_collector_core_independent_store import (
    SPEC,
    observe,
    store,
)

from factorlab.production.collectors import collect_source

project = fixtures.project
template = fixtures.template


def test_recovery(project):
    p, run = project
    script = 'from pathlib import Path\ndef collect():\n    if Path("fail").exists(): raise RuntimeError(Path("fail").read_text())\n    return [{"day":"2026-01-02"}]\n'
    pin = store.save_collector(p, SPEC, script)
    first = collect_source(p, pin)
    (p / "fail").write_text("synthetic private detail")
    error = observe(collect_source, p, pin)
    failed = store.get_collector(p, run, pin)
    (p / "fail").unlink()
    recovered = collect_source(p, pin)
    with store.context(p, run) as ctx, store.source(ctx, pin) as fd:
        receipt, _ = ctx.load(fd, pin)
    assert (
        failed["latest"] == first["latest"] == recovered["latest"]
        and failed["status"] == "failed"
        and failed["last_attempt"]["error_code"] == error == "COLLECTION_FAILED"
        and len(receipt["releases"]) == 1
        and "private detail" not in json.dumps(failed)
    )
