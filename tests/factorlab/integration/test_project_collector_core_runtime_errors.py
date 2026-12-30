

import subprocess
from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, outcome, runner, store, preview_collector,
)


def test_private(root, capfd):
    script = "def collect(): print('PRIVATE'); raise RuntimeError('PRIVATE')"
    with store.context(root, RUN) as ctx:
        try:
            result = outcome(runner.execute, ctx, preview_collector(SPEC, script))
        except subprocess.CalledProcessError as exc:
            result = str(exc)
    assert (result, capfd.readouterr()) == ("COLLECTION_FAILED", ("", ""))


def test_oversize(root, monkeypatch):
    real = subprocess.Popen

    def oversized(cmd, **options):
        # Synthetic producer bypasses child to isolate the consumer byte limit.
        cmd[4] = """import os, sys
result, ready = map(int, sys.argv[-2:])
os.read(ready, 1)
os.write(result, b'[{}]' + b' ' * (32 << 20))
os.write(ready, b'1')
"""
        return real(cmd, **options)

    monkeypatch.setattr(subprocess, "Popen", oversized)
    with store.context(root, RUN) as ctx:
        result = outcome(runner.execute, ctx, preview_collector(SPEC, CODE))
    assert result == "INVALID_OUTPUT"


def test_cap(root, monkeypatch):
    real = subprocess.Popen

    def boundary(cmd, **options):
        cmd[4] = """import os, sys
result, ready = map(int, sys.argv[-2:])
os.read(ready, 1)
os.write(result, b'[]' + b' ' * ((32 << 20) - 1))
os.write(ready, b'1')
"""
        return real(cmd, **options)

    monkeypatch.setattr(subprocess, "Popen", boundary)
    with store.context(root, RUN) as ctx:
        result = outcome(runner.execute, ctx, preview_collector(SPEC, CODE))
    assert result == "INVALID_OUTPUT"
