

import json
from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector,
    get_collector, list_collectors, preview_collector, store, collection_rows,
)


def index(root, pin):
    return json.loads((folder(root, pin) / "receipt.json").read_bytes())["receipt"]["releases"]


def files(root, pin):
    return {f: (f.stat().st_ino, f.stat().st_mtime_ns, f.read_bytes())
            for f in folder(root, pin).glob("*/*")}


def test_repeat(root):
    pin = save_collector(root, SPEC, CODE)
    a = collect_source(root, pin)["latest"]
    original = files(root, pin)
    assert len(original) == 2
    b = collect_source(root, pin)["latest"]
    assert len(index(root, pin)) == 1 and a == b and original == files(root, pin)


VARIABLE = """def collect():
    from pathlib import Path
    n = int(Path("value").read_text())
    return [{"day":"2026-01-05", "v":n}, {"day":"2026-01-02", "v":1.5}]
"""


def change(root, pin, n):
    (root / "value").write_text(str(n))
    return collect_source(root, pin)["latest"]


def test_promote(root):
    pin = save_collector(root, SPEC, VARIABLE)
    a = change(root, pin, 2)
    old = files(root, pin)
    b = change(root, pin, 3)
    both = files(root, pin)
    assert len(both) == 4 and old.items() <= both.items() and a["release_sha256"] != b["release_sha256"]
    assert change(root, pin, 2) == a and files(root, pin) == both and len(index(root, pin)) == 2
