import test_project_collector_core_independent_store as fixtures
from test_project_collector_core_independent_store import (
    CODE,
    PIN,
    SPEC,
    observe,
    store,
)

from factorlab.production.collectors import collect_source, collection_rows

project = fixtures.project
template = fixtures.template


def test_transition(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    with store.context(p, run) as ctx, store.source(ctx, PIN, writer=True) as fd:
        receipt, _ = ctx.load(fd, PIN)
        attempt = dict(status="running", at="2026-01-01T00:00:00+00:00", error_code=None)
        observe(ctx.commit, fd, dict(receipt, last_attempt=attempt))
        actual = ctx.load(fd, PIN)[0]["last_attempt"]
    assert actual == attempt


def test_exclusive(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)

    def second(ctx):
        with store.source(ctx, PIN, writer=True):
            return "concurrent"

    with store.context(p, run) as ctx, store.source(ctx, PIN, writer=True):
        got = observe(second, ctx)
    assert got == "COLLECTION_BUSY"


def test_resume(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    with store.context(p, run) as ctx, store.source(ctx, PIN, writer=True) as fd:
        receipt, _ = ctx.load(fd, PIN)
        attempt = dict(status="running", at="2026-01-01T00:00:00+00:00", error_code=None)
        ctx.commit(fd, dict(receipt, last_attempt=attempt))
        live = store.get_collector(p, run, PIN)
    assert live["status"] == "running"


def test_interrupted(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    with store.context(p, run) as ctx, store.source(ctx, PIN, writer=True) as fd:
        receipt, _ = ctx.load(fd, PIN)
        ctx.commit(
            fd,
            dict(
                receipt,
                last_attempt=dict(
                    status="running", at="2026-01-01T00:00:00+00:00", error_code=None
                ),
            ),
        )
    after = store.get_collector(p, run, PIN)
    assert (after["status"], after["last_attempt"]["error_code"]) == ("failed", "COLLECTION_FAILED")


def test_successful(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    before = (p / "artifacts/current.json").read_bytes()
    result = collect_source(p, PIN)
    assert (result["status"], result["collected"], (p / "artifacts/current.json").read_bytes()) == (
        "collected",
        True,
        before,
    )


def test_latest(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    result = collect_source(p, PIN)
    latest = result["latest"]
    assert (
        latest
        and latest["start"] == latest["end"] == "2026-01-02"
        and latest["row_count"] == 1
        and len(latest["files"]) == 2
        and all((p / f).is_file() for f in latest["files"])
        and result == store.get_collector(p, run, PIN)
        and store.list_collectors(p, run) == [{k: v for k, v in result.items() if k != "script"}]
    )


def test_retained(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    prior = collect_source(p, PIN)
    with store.context(p, run) as ctx, store.source(ctx, PIN, writer=True) as fd:
        receipt, _ = ctx.load(fd, PIN)
        ctx.commit(
            fd,
            dict(
                receipt,
                last_attempt=dict(
                    status="running", at="2026-01-02T00:00:00+00:00", error_code=None
                ),
            ),
        )
        during = store.get_collector(p, run, PIN)
        rows = collection_rows(p, run, PIN)["rows"]
    after = store.get_collector(p, run, PIN)
    assert (
        during["collected"]
        and after["collected"]
        and after["status"] == "failed"
        and during["latest"] == after["latest"] == prior["latest"]
        and rows == [{"day": "2026-01-02"}]
    )


def test_damaged(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    prior = collect_source(p, PIN)
    (p / prior["latest"]["files"][0]).write_bytes(b"corrupt")
    after = observe(store.get_collector, p, run, PIN)
    assert (
        isinstance(after, dict)
        and after["status"] == "integrity_error"
        and not after["collected"]
        and after["latest"] is None
        and observe(collection_rows, p, run, PIN) == "ARTIFACT_INTEGRITY"
    )


def test_fallback(project):
    p, run = project
    code = (
        'from pathlib import Path\ndef collect():\n    return [{"day":Path("day").read_text()}]\n'
    )
    pin = store.save_collector(p, SPEC, code)
    (p / "day").write_text("2026-01-01")
    first = collect_source(p, pin)["latest"]
    (p / "day").write_text("2026-01-02")
    second = collect_source(p, pin)["latest"]
    (p / second["files"][1]).write_bytes(b"bad")
    after = store.get_collector(p, run, pin)
    assert (
        after["status"] == "integrity_error"
        and not after["collected"]
        and after["latest"] == first
        and store.list_collectors(p, run)[0]["latest"] == first
        and collection_rows(p, run, pin, release_sha256=first["release_sha256"])["rows"]
        == [{"day": "2026-01-01"}]
    )


def test_sanitized(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    with store.context(p, run) as ctx, store.source(ctx, PIN, writer=True) as fd:
        receipt, _ = ctx.load(fd, PIN)
        receipt.update(
            last_attempt=dict(
                status="failed",
                at="2026-01-02T00:00:00+00:00",
                error_code="synthetic private detail",
            )
        )
        ctx.commit(fd, receipt)
    assert observe(store.get_collector, p, run, PIN) == "SOURCE_INTEGRITY"


def test_entry(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    with store.context(p, run) as ctx, store.source(ctx, PIN, writer=True) as fd:
        receipt, _ = ctx.load(fd, PIN)
        receipt.update(
            last_attempt=dict(status="collected", at="2026-01-02T00:00:00+00:00", error_code=None),
            releases=[
                dict(
                    owner="foreign",
                    source_id=PIN,
                    release_sha256="a" * 64,
                    collected_at="2026-01-02T00:00:00+00:00",
                )
            ],
        )
        ctx.commit(fd, receipt)
    assert observe(store.get_collector, p, run, PIN) == "SOURCE_INTEGRITY"
