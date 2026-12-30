"""Boundary between the independent registry and runtime."""
from test_project_collector_core_runtime import root, RUN, SPEC, CODE, outcome, folder
from factorlab.production.collectors import (
    save_collector, collect_source, get_collector, collection_rows, output, runner, store,
)


def test_empty():
    assert [outcome(output.validate, dict(SPEC, expected_rows=n), []) for n in (None, 2)] == [
        "INVALID_OUTPUT", "INCOMPLETE_OUTPUT"]


def test_memory():
    import tracemalloc
    spec = dict(SPEC, expected_rows=None, time_column=None,
                columns=[dict(name="day", type="INTEGER"), dict(name="v", type="TEXT")])
    rows = [dict(day=i, v="x"*4096) for i in range(9000)]
    tracemalloc.start()
    try:
        result = outcome(output.validate, spec, rows)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert result == "INVALID_OUTPUT" and peak < 8 << 20


def test_corrupt(root):
    from test_project_collector_core_runtime_repeat import VARIABLE, change
    pin = save_collector(root, SPEC, VARIABLE)
    previous = change(root, pin, 1)
    current = change(root, pin, 2)
    (root/current["files"][0]).write_bytes(b"broken")
    info = get_collector(root, RUN, pin)
    assert (info["status"], info["collected"], info["latest"], outcome(collection_rows, root, RUN, pin)) == (
        "integrity_error", False, previous, "ARTIFACT_INTEGRITY")


def test_clone(root):
    import shutil
    pin = save_collector(root, SPEC, CODE)
    copy = shutil.copytree(root, root.with_name("copy"))
    assert outcome(get_collector, copy, RUN, pin) == "SOURCE_INTEGRITY"


def test_detached(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    original = store.write
    path = folder(root, pin)

    def switch(fd, name, data, **kwargs):
        original(fd, name, data, **kwargs)
        if name == "receipt.json":
            path.rename(root/"old")
            path.mkdir()

    monkeypatch.setattr(store, "write", switch)
    assert outcome(collect_source, root, pin) == "SOURCE_INTEGRITY"


def test_imports():
    import subprocess
    import sys
    names = subprocess.check_output([sys.executable, "-B", "-c",
        'import sys, factorlab.production; print("numpy" in sys.modules, "factorlab.runs" in sys.modules)'])
    assert names.strip() == b"False False"


def test_exact_wide_real(root):
    script = 'def collect(): return [{"day":"2026-01-01","v":2**63}]'
    pin = save_collector(root, dict(SPEC, expected_rows=1), script)
    collect_source(root, pin)
    value = collection_rows(root, RUN, pin)["rows"][0]["v"]
    assert type(value) is float and value == 2**63
