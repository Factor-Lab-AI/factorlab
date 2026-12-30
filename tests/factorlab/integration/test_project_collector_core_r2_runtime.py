"""Synthetic cross-process and physical snapshot contracts."""
from pathlib import Path

from test_project_collector_core_runtime import SPEC, RUN, outcome, root, store
from factorlab.production.collectors import (
    save_collector, collect_source, collection_rows, output,
)


def test_tuples(root):
    rows = ({"day":"2026-01-02","v":2**63}, {"day":"2026-01-03","v":None})
    pin = save_collector(root, SPEC, f"def collect(): return {rows!r}")
    result = outcome(collect_source, root, pin)
    page = outcome(collection_rows, root, RUN, pin)
    assert (outcome(output.validate, SPEC, rows) == ("2026-01-02", "2026-01-03")
            and isinstance(result, dict) and page["rows"] == list(rows))


def test_filename(root):
    code = """def collect():
    from pathlib import Path
    script = Path(__file__)
    number = int(script.with_name("fixture").read_text())
    return [{"day":"2026-01-02","v":number if script.is_absolute() else -1}]
"""
    pin = save_collector(root, dict(SPEC, expected_rows=1), code)
    (root/"production"/"collectors"/pin/"fixture").write_text("42")
    result = outcome(collect_source, root, pin)
    assert isinstance(result, dict) and collection_rows(root, RUN, pin)["rows"][0]["v"] == 42


def test_annotations():
    from typing import get_type_hints
    assert [get_type_hints(f) for f in (collect_source, collection_rows)] == [
        {"project": Path, "pin": str, "run_id": str | None, "return": dict},
        {"project": Path, "pin": str, "run_id": str, "page": int, "page_size": int,
         "release_sha256": str | None, "return": dict},
    ]


def test_expansion(root):
    from factorlab.production.collectors.schema import canonical
    spec = dict(SPEC, columns=[dict(name="i", type="INTEGER"), dict(name="v", type="REAL"),
                               dict(name="s", type="TEXT")], keys=["i"], time_column=None, expected_rows=8192)
    width = 4094 - len(canonical(dict(i=10000, v=1, s="")))
    code = f'def collect(): return [dict(i=i, v=1, s="x"*{width}) for i in range(10000, 18192)]'
    pin = save_collector(root, spec, code)
    result = outcome(collect_source, root, pin)
    page = outcome(collection_rows, root, RUN, pin, page=8192, page_size=1)
    assert (isinstance(result, dict) and page["total"] == 8192 and
            page["rows"] == [dict(i=18191, v=1.0, s="x"*width)] and type(page["rows"][0]["v"]) is float)
