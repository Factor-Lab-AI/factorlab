"""Collector declarations that previously lost their intended meaning."""
from factorlab.production import collectors as api
from test_project_collector_core import SPEC, CODE


def rejected(spec, code):
    try:
        api.preview_collector(spec, code)
    except api.CollectorError as exc:
        return str(exc)
    return "accepted"


def test_names():
    deps = ["Demo_pkg==1", "demo.-Pkg==2"]
    assert rejected(SPEC | dict(dependencies=deps), CODE) == "INVALID_SPEC"


def test_calls():
    patterns = ["a = set()", "def f(x=set()): pass", "def f(*, x=set()): pass",
                "def f(x: print('x')): pass", "@print('x')", "def f() -> (lambda: set())(): pass"]
    assert [rejected(SPEC, p+"\n"+CODE) for p in patterns] == ["INVALID_SCRIPT"]*len(patterns)


def test_rebind():
    changes = ["collect = 1", "import os as collect", "from math import sqrt as collect",
               "from math import *", "collect = other = 0"]
    assert [rejected(SPEC, CODE+p) for p in changes] == ["INVALID_SCRIPT"]*len(changes)


def test_secrets():
    hidden = ['{"api_key":"fixture"}', 'dict(Authorization="fixture")', 'f(access_token="fixture")',
              '{"X-API-KEY":"fixture"}', 'dict(password="fixture")', '{"secret_key":b"fixture"}']
    assert [rejected(SPEC, "def collect(): return "+p) for p in hidden] == ["INVALID_SCRIPT"]*len(hidden)


def test_dynamic_secret():
    source = 'import os\ndef collect(): return {"token":os.environ["TOKEN"]}'
    assert rejected(SPEC, source) == "accepted"


def test_atomic(tmp_path, monkeypatch):
    import os
    import pytest

    fd = os.open(tmp_path, os.O_DIRECTORY)
    unlink = os.unlink

    def interrupt(path, **kwargs):
        if (tmp_path/"collect.py").exists():
            raise KeyboardInterrupt
        return unlink(path, **kwargs)

    try:
        with monkeypatch.context() as m:
            m.setattr(os, "unlink", interrupt)
            try:
                api.store.write(fd, "collect.py", b"original")
            except KeyboardInterrupt:
                pass
        with pytest.raises(FileExistsError):
            api.store.write(fd, "collect.py", b"other")
        assert ((tmp_path/"collect.py").stat().st_nlink, (tmp_path/"collect.py").read_bytes()) == (1, b"original")
    finally:
        os.close(fd)


def test_invalid():
    try:
        api.output.validate(SPEC, [{"day":"2026-01-01","value":float("nan")}])
    except api.CollectorError as exc:
        result = str(exc)
    else:
        result = "accepted"
    assert result == "INVALID_OUTPUT"
