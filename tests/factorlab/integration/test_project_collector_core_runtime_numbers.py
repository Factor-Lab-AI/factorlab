

from copy import deepcopy
from factorlab.production.collectors import snapshot
from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, outcome, collect_source, save_collector, store, collection_rows,
)


def test_binary64(root, monkeypatch):
    # A conforming validator may leave its input untouched.
    validate = snapshot.validate
    monkeypatch.setattr(snapshot, "validate", lambda s, rows: validate(s, deepcopy(rows)))
    pin = save_collector(root, SPEC, CODE)
    rows = [dict(day="2026-01-02", v=2**63), dict(day="2026-01-03", v=None)]
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as fd:
        receipt, _ = ctx.load(fd, pin)
        try:
            entry = snapshot.publish(ctx, fd, receipt, rows, "2026-01-04T00:00:00Z")[-1]
            _, restored = snapshot.inspect(fd, entry, SPEC, 1, 2)
        except OverflowError:
            restored = "INTEGER binding overflow"
    assert restored == rows and type(restored[0]["v"]) is float
