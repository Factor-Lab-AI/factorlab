

from test_project_collector_core_runtime_repeat import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector, change, VARIABLE,
    get_collector, list_collectors, preview_collector, store, collection_rows, index,
)


def test_history(root):
    pin = save_collector(root, SPEC, VARIABLE)
    a = change(root, pin, 2)
    change(root, pin, 3)
    page = collection_rows(root, RUN, pin, release_sha256=a["release_sha256"])
    assert (page["release_sha256"], page["rows"]) == (a["release_sha256"], ROWS)


def test_absent(root):
    pin = save_collector(root, SPEC, CODE)
    missing = outcome(collection_rows, root, RUN, pin)
    collect_source(root, pin)
    unknown = outcome(collection_rows, root, RUN, pin, release_sha256="a"*64)
    assert missing == unknown == "SOURCE_NOT_FOUND"
