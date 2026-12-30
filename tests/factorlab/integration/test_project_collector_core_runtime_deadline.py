

from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, outcome, runner, store, preview_collector,
)


def test_deadline(root, monkeypatch):
    clock = [0]
    parse = runner.json.loads
    preview = preview_collector(SPEC, CODE)

    def slow_parse(data, *a, **kw):
        result = parse(data, *a, **kw)
        if isinstance(result, list):
            clock[0] += 121
        return result

    with store.context(root, RUN) as ctx:
        monkeypatch.setattr(runner.json, "loads", slow_parse)
        monkeypatch.setattr(runner, "monotonic", lambda: clock[0])
        result = outcome(runner.execute, ctx, preview)
    assert result == "COLLECTION_FAILED" and runner.TIMEOUT == 120


def test_missingready(root, monkeypatch):
    real = runner.subprocess.Popen

    def early(cmd, **kwargs):
        cmd[4] = "pass"
        proc = real(cmd, **kwargs)
        # Let the synthetic worker finish before the start handshake.
        import time
        time.sleep(0.15)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", early)
    with store.context(root, RUN) as ctx:
        try:
            result = outcome(runner.execute, ctx, preview_collector(SPEC, CODE))
        except OSError as error:
            result = type(error).__name__
    assert result == "COLLECTION_FAILED"
