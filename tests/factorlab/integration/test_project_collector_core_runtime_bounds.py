

from test_project_collector_core_runtime_pages import root, source, RUN, outcome, collection_rows


def test_pagezero(root, source):
    pin, _ = source
    assert outcome(collection_rows, root, RUN, pin, page=0) == "INVALID_PAGE"


def test_pagebool(root, source):
    pin, _ = source
    assert outcome(collection_rows, root, RUN, pin, page=True) == "INVALID_PAGE"


def test_sizezero(root, source):
    pin, _ = source
    assert outcome(collection_rows, root, RUN, pin, page_size=0) == "INVALID_PAGE"


def test_sizemax(root, source):
    pin, _ = source
    assert outcome(collection_rows, root, RUN, pin, page_size=101) == "INVALID_PAGE"


def test_sizebool(root, source):
    pin, _ = source
    assert outcome(collection_rows, root, RUN, pin, page_size=True) == "INVALID_PAGE"
