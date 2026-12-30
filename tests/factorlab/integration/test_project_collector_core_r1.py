"""Review regressions. All executed code is synthetic and local."""
import subprocess
import time
from pathlib import Path

import pytest

from factorlab.production import collectors as api
from test_project_collector_core import SPEC, CODE, VARIABLE, project, template


def outcome(root, pin):
    try:
        return api.collect_source(root, pin)["status"]
    except api.CollectorError as exc:
        return str(exc)


def swapped(project, monkeypatch):
    root, run = project
    code = VARIABLE.replace('print("SYNTHETIC_PRIVATE")', 'Path("visited").touch()')
    pin = api.save_collector(root, SPEC | dict(expected_rows=1), code)
    (root/"input").write_text("1")
    original = root.with_name("original")
    spawn = subprocess.Popen

    def barrier(*args, **kwargs):
        root.rename(original)
        root.mkdir()
        (root/"input").write_text("2")
        return spawn(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "Popen", barrier)
        result = outcome(root, pin)
    visited = (root/"visited").exists()
    root.rename(root.with_name("replacement"))
    original.rename(root)
    before = api.get_collector(root, run, pin)["latest"]
    api.collect_source(root, pin)
    return result, visited, before, api.collection_rows(root, run, pin)["rows"][0]["value"]


def test_swap(project, monkeypatch):
    assert swapped(project, monkeypatch) == ("SOURCE_INTEGRITY", False, None, 1)


def test_precision():
    rows = [{"day":"2026-01-01","value":2**53+1}]
    try:
        api.output.validate(SPEC | dict(expected_rows=1), rows)
    except api.CollectorError as exc:
        result = str(exc)
    else:
        result = rows[0]["value"]
    assert result == "INVALID_OUTPUT"


def test_keys(project):
    root, _ = project
    spec = SPEC | dict(expected_rows=1, time_column=None, keys=["null"],
                       columns=[dict(name="null", type="INTEGER")])
    pin = api.save_collector(root, spec, 'def collect(): return [{None: 0, "null": 1}]')
    assert outcome(root, pin) == "INVALID_OUTPUT"


def test_limit(project):
    root, _ = project
    code = """def collect():
    class PretendText(str):
        pass
    return [{"day": PretendText("2026-01-02"), "value":1}]
"""
    pin = api.save_collector(root, SPEC | dict(expected_rows=1), code)
    assert outcome(root, pin) == "INVALID_OUTPUT"


def test_bounded():
    import tracemalloc

    spec = SPEC | dict(time_column=None, expected_rows=None,
                       columns=[dict(name="day", type="INTEGER"), dict(name="value", type="TEXT")])
    rows = [dict(day=i, value="a"*4096) for i in range(9000)]
    tracemalloc.start()
    try:
        with pytest.raises(api.CollectorError, match="INVALID_OUTPUT"):
            api.output.validate(spec, rows)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 8 << 20


def test_process(project):
    root, _ = project
    code = """def collect():
    import subprocess, sys
    subprocess.Popen([sys.executable, "-I", "-c",
                      "import time; time.sleep(.3); open('late','w').close()"])
    return [{"day":"2026-01-01","value":1}]
"""
    spec = SPEC | dict(expected_rows=1)
    results = []
    for script in (code, code.replace("return [", "raise RuntimeError; return [")):
        results.append(outcome(root, api.save_collector(root, spec, script)))
    time.sleep(.6)
    assert (results, (root/"late").exists()) == (["collected", "COLLECTION_FAILED"], False)


def test_dependency(project):
    root, _ = project
    script = CODE.replace("    return", '    open("entered","w").close(); return')
    results = []
    for dep in ("factorlab-synthetic-absent", "pytest==0.0.0"):
        pin = api.save_collector(root, SPEC | dict(dependencies=[dep]), script)
        results.append(outcome(root, pin))
    assert (results, (root/"entered").exists()) == (["COLLECTION_FAILED"]*2, False)
