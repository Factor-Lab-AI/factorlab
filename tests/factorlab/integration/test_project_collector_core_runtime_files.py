

import pytest
import hashlib
import json
import sqlite3
from contextlib import closing

from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector,
    get_collector, list_collectors, preview_collector, store,
)


def pair(root, pin):
    return sorted(f for f in folder(root, pin).glob("*/*") if f.is_file())


def test_physical(root):
    pin = save_collector(root, SPEC, CODE)
    collect_source(root, pin)
    files = pair(root, pin)
    assert len(files) == 2 and [p.name for p in files] == ["artifact.sqlite", "manifest.json"]
    db, manifest = files
    data = json.loads(manifest.read_bytes())
    with closing(sqlite3.connect(db)) as con:
        values = con.execute('SELECT day,v FROM quotes').fetchall()
    if (values != [("2026-01-05", 2.0), ("2026-01-02", 1.5)] or data["table"] != "quotes"
            or data["file_sha256"] != hashlib.sha256(db.read_bytes()).hexdigest()):
        pytest.fail("persisted data or manifest mismatch")


def test_binding(root):
    pin = save_collector(root, SPEC, CODE)
    collect_source(root, pin)
    _, path = pair(root, pin)
    doc = json.loads(path.read_bytes())
    with store.context(root, RUN) as ctx:
        expected = dict(owner=ctx.owner, run_id=RUN, pin=pin, table="quotes",
                        script_sha256=hashlib.sha256(CODE.encode()).hexdigest(),
                        columns=SPEC["columns"], row_count=2)
    assert {key: doc.get(key) for key in expected} == expected


def test_paths(root):
    pin = save_collector(root, SPEC, CODE)
    old = {p: (p.stat().st_ino, p.read_bytes()) for p in (root / "artifacts").rglob("*")
           if p.is_file() and "state" not in p.parts}
    assert len(old) >= 5
    result = collect_source(root, pin)
    assert old == {p: (p.stat().st_ino, p.read_bytes()) for p in old}
    actual = pair(root, pin)
    assert len(actual) == 2 and result["latest"].get("files") == [
        str(p.relative_to(root)) for p in actual
    ]
