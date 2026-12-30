

import pytest
from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector,
    get_collector, list_collectors, preview_collector, store, collection_rows,
)


@pytest.fixture
def source(root):
    pin = save_collector(root, SPEC, CODE)
    return pin, collect_source(root, pin)["latest"]["release_sha256"]


def test_read(root, source):
    pin, digest = source
    assert collection_rows(root, RUN, pin) == dict(
        release_sha256=digest, table="quotes", columns=SPEC["columns"], rows=ROWS,
        page=1, page_size=50, total=2
    )


def test_offset(root, source):
    pin, _ = source
    pages = [collection_rows(root, RUN, pin, page=i, page_size=1) for i in [1, 2, 3]]
    assert [p["rows"] for p in pages] == [ROWS[:1], ROWS[1:], []]


def test_huge(root, source):
    result = outcome(collection_rows, root, RUN, source[0], page=2**64, page_size=100)
    assert isinstance(result, dict) and result["rows"] == [] and result["total"] == 2
