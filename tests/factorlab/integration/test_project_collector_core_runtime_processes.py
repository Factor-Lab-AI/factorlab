

import json
import os
import signal
import subprocess
import sys
import time

from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, ROWS, outcome, runner, store, preview_collector,
)


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def probe(root, ending):
    worker = """import json, os, time
with open("identity", "w") as f:
    json.dump([os.getpid(), os.getppid(), os.getpgrp(), time.time_ns()], f)
time.sleep(0.6)
open("late", "w").close()
time.sleep(2)
"""
    script = f"""def collect():
    import os, subprocess, sys, time
    p = subprocess.Popen([sys.executable, '-I', '-c', {worker!r}])
    while not os.path.exists('identity'):
        time.sleep(0.01)
    {ending}
"""
    sentinel = subprocess.Popen([sys.executable, "-I", "-c", "import time;time.sleep(12)"],
                                start_new_session=True)
    start = time.time_ns()
    try:
        with store.context(root, RUN) as ctx:
            try:
                result = outcome(runner.execute, ctx, preview_collector(SPEC, script))
            except KeyboardInterrupt:
                result = "interrupt"
        pid, parent, group, stamp = json.loads((root / "identity").read_bytes())
        assert start <= stamp <= time.time_ns() and parent == group != sentinel.pid
        time.sleep(0.7)
        return (result, alive(pid), alive(parent), (root / "late").exists(), sentinel.poll())
    finally:
        sentinel.kill()
        sentinel.wait()


def test_group(root):
    assert probe(root, f"return {ROWS!r}") == (ROWS, False, False, False, None)


def test_exception(root):
    assert probe(root, "raise RuntimeError('private')") == ("COLLECTION_FAILED", False, False, False, None)


def test_interrupt(root):
    ending = "os.kill(os.getppid(), 2); time.sleep(0.9)"
    assert probe(root, ending) == ("interrupt", False, False, False, None)


def test_timeout(root, monkeypatch):
    monkeypatch.setattr(runner, "TIMEOUT", 0.45, raising=False)
    result = probe(root, f"time.sleep(1.1); return {ROWS!r}")
    assert result == ("COLLECTION_FAILED", False, False, False, None)
