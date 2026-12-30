

import sqlite3
import json
from contextlib import closing
from test_project_collector_core_runtime_history import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector, change, VARIABLE,
    get_collector, list_collectors, store, collection_rows, index,
)


def test_db(root):
    pin = save_collector(root, SPEC, VARIABLE)
    old = change(root, pin, 2)
    bad = change(root, pin, 3)
    with closing(sqlite3.connect(root / bad["files"][0])) as db:
        db.execute("update quotes set v=888")
        db.commit()
    result = outcome(collection_rows, root, RUN, pin)
    state = get_collector(root, RUN, pin)
    assert result == "ARTIFACT_INTEGRITY" and state["status"] == "integrity_error" and state["latest"] == old


def test_tamper(root):
    pin = save_collector(root, SPEC, CODE)
    path = root / collect_source(root, pin)["latest"]["files"][1]
    doc = json.loads(path.read_bytes())
    doc["row_count"] += 1
    path.write_bytes(store.canonical(doc))
    state = list_collectors(root, RUN)[0]
    assert (state["latest"], state["collected"], state["status"], outcome(collection_rows, root, RUN, pin)) == (
        None, False, "integrity_error", "ARTIFACT_INTEGRITY"
    )
