import os

import pytest
import test_project_collector_core_independent_store as fixtures
from test_project_collector_core_independent_store import (
    CODE,
    PIN,
    PRE,
    SPEC,
    observe,
    store,
)

project = fixtures.project
template = fixtures.template


def test_saving_busy(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    with store.context(p, run) as ctx, store.source(ctx, PIN, writer=True):
        got = observe(store.save_collector, p, SPEC, CODE)
    assert got == "COLLECTION_BUSY"


def test_swap_dir(project):
    p, run = project
    orig = store.write

    def switch(fd, name, data, **kw):
        orig(fd, name, data, **kw)
        if name == "collect.py":
            folder = (p / PRE["script_path"]).parent
            folder.rename(p / "gone")
            folder.mkdir()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "write", switch)
        result = observe(store.save_collector, p, SPEC, CODE)
    assert result == "SOURCE_INTEGRITY" and not list((p / "artifacts/state").rglob("receipt.json"))


def test_registration_swap(project):
    p, run = project
    orig = store.write

    def switch(fd, name, data, **kw):
        orig(fd, name, data, **kw)
        if name == "collect.py":
            folder = p / "artifacts/state" / run / "production/collectors" / PIN
            folder.rename(p / "gone")
            folder.mkdir()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "write", switch)
        result = observe(store.save_collector, p, SPEC, CODE)
    assert result == "SOURCE_INTEGRITY" and not (p / "gone/receipt.json").exists()


def test_missing_script(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    script = p / PRE["script_path"]
    script.unlink()
    assert (observe(store.save_collector, p, SPEC, CODE), script.exists()) == (
        "SOURCE_INTEGRITY",
        False,
    )


def test_project_change(project):
    p, run = project

    def change():
        with store.context(p, run) as ctx:
            f = p / "factorlab.toml"
            f.write_text(f.read_text().replace(ctx.owner, "f" * 32))
            ctx.check()

    assert observe(change) == "SOURCE_INTEGRITY"


def test_orphan_retry(project):
    p, run = project
    orig = store.write

    def interrupt(fd, name, data, **kw):
        if name == "receipt.json":
            raise OSError("synthetic")
        orig(fd, name, data, **kw)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "write", interrupt)
        result = observe(store.save_collector, p, SPEC, CODE)
    script = p / PRE["script_path"]
    prior = script.stat()
    assert (
        result == "SOURCE_INTEGRITY"
        and store.list_collectors(p, run) == []
        and store.save_collector(p, SPEC, CODE) == PIN
        and script.stat().st_ino == prior.st_ino
    )


def test_no_import(project):
    import subprocess
    import sys

    p, run = project
    dependency = "collector_synthetic_uninstalled"
    text = f'import {dependency}\ndef collect():\n    raise AssertionError("unexpected entry")\n'
    events = []

    class Watch:
        def find_spec(self, fullname, path, target=None):
            if fullname == dependency:
                events.append(fullname)

    def deny(*args, **kwargs):
        events.append("child")
        raise RuntimeError()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "meta_path", [Watch(), *sys.meta_path])
        patch.setattr(subprocess, "Popen", deny)
        result = observe(
            store.save_collector, p, dict(SPEC, dependencies=[dependency]), text, run_id=run
        )
    assert (
        len(result) == 64 and not events and store.get_collector(p, run, result)["script"] == text
    )


def test_atomic_reader(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    f = p / "artifacts/state" / run / "production/collectors" / PIN / "receipt.json"
    with store.context(p, run) as ctx, store.source(ctx, PIN, writer=True) as fd:
        receipt, _ = ctx.load(fd, PIN)
        attempt = dict(status="running", at="2026-01-01T00:00:00+00:00", error_code=None)
        ready = f.with_name(".next")
        ready.write_bytes(ctx.envelope(dict(receipt, last_attempt=attempt)))
        original = os.open

        def update(name, *args, **kwargs):
            handle = original(name, *args, **kwargs)
            if name == "receipt.json" and ready.exists():
                os.replace(ready, f)
            return handle

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(os, "open", update)
            observed = observe(store.get_collector, p, run, PIN)
    assert (
        not ready.exists()
        and isinstance(observed, dict)
        and observed["status"] in ("saved", "running")
    )


def test_registered_script(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    script = p / PRE["script_path"]
    script.write_bytes(b"pass")
    assert (
        observe(store.save_collector, p, SPEC, CODE) == "SOURCE_CONFLICT"
        and script.read_bytes() == b"pass"
    )


def test_project_type():
    try:
        value = store.list_collectors(None, "1" * 64)
    except (ValueError, AttributeError, TypeError) as exc:
        value = str(exc)
    assert value == "SOURCE_INTEGRITY"
