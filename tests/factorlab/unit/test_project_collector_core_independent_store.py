import json
import shutil

import pytest

from factorlab import runs, scaffold
from factorlab.production.collectors import store
from factorlab.production.collectors.schema import CollectorError, preview_collector
from factorlab.project import load_project

SPEC = dict(
    version=1,
    title="demo",
    provider="Fixture",
    description="offline",
    dependencies=[],
    table="quotes",
    columns=[dict(name="day", type="TEXT")],
    keys=["day"],
    time_column="day",
    expected_rows=1,
)
CODE = 'def collect():\n    return [{"day":"2026-01-02"}]\n'
PRE = preview_collector(SPEC, CODE)
PIN = PRE["pin"]


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    p = tmp_path_factory.mktemp("synthetic").resolve()
    scaffold._render(p, "synthetic")
    return p, runs.execute(load_project(p)).summary["run_id"]


@pytest.fixture
def project(template, tmp_path):
    p, run = template
    return shutil.copytree(p, tmp_path.resolve() / "project"), run


def observe(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except CollectorError as exc:
        return str(exc)
    except (OSError, ValueError, KeyError) as exc:
        return type(exc).__name__


def test_empty(project):
    p, run = project
    assert (
        hasattr(store, "list_collectors")
        and store.list_collectors(p, run) == []
        and not (p / "artifacts/state" / run / "production/collectors").exists()
    )


def test_save(project):
    p, run = project
    assert (
        hasattr(store, "save_collector")
        and store.save_collector(p, SPEC, CODE) == PIN
        and (p / PRE["script_path"]).read_bytes() == CODE.encode()
    )


def test_registration(project):
    p, run = project
    store.save_collector(p, SPEC, CODE, run_id=run)
    expected = dict(PRE, status="saved", collected=False, last_attempt=None, latest=None)
    expected.pop("script")
    assert store.list_collectors(p, run) == [expected]


def test_details(project):
    p, run = project
    store.save_collector(p, SPEC, CODE.replace("\n", "\r\n"))
    expected = dict(PRE, status="saved", collected=False, last_attempt=None, latest=None)
    assert hasattr(store, "get_collector") and store.get_collector(p, run, PIN) == expected


def test_repeat(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    paths = [
        p / PRE["script_path"],
        p / "artifacts/state" / run / "production/collectors" / PIN / "receipt.json",
    ]
    before = [f.stat().st_mtime_ns for f in paths]
    again = observe(store.save_collector, p, SPEC, CODE + "\n", run_id=run)
    assert (again, [f.stat().st_mtime_ns for f in paths], len(store.list_collectors(p, run))) == (
        PIN,
        before,
        1,
    )


def test_conflict(project):
    p, run = project
    script = p / PRE["script_path"]
    script.parent.mkdir(parents=True)
    script.write_bytes(b"other")
    assert (observe(store.save_collector, p, SPEC, CODE), script.read_bytes()) == (
        "SOURCE_CONFLICT",
        b"other",
    )


def test_run(project):
    p, run = project
    wrong = "f" * 64
    assert (
        observe(store.save_collector, p, SPEC, CODE, run_id=wrong),
        (p / PRE["script_path"]).exists(),
    ) == ("SOURCE_INTEGRITY", False)


def test_invalid_id(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    assert observe(store.get_collector, p, run, "../collectors/" + PIN) == "INVALID_SPEC"


def test_absent(project):
    p, run = project
    assert observe(store.get_collector, p, run, "e" * 64) == "SOURCE_NOT_FOUND"


def test_orphan(project):
    p, run = project
    folder = p / "artifacts/state" / run / "production/collectors"
    (folder / PIN).mkdir(parents=True)
    (folder / ".partial").mkdir()
    assert (
        observe(store.list_collectors, p, run),
        observe(store.save_collector, p, SPEC, CODE),
    ) == ([], PIN)


def test_mixed_orphan(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    folder = p / "artifacts/state" / run / "production/collectors"
    (folder / ("0" * 64)).mkdir()
    (folder / ".staging").mkdir()
    assert [x["pin"] for x in store.list_collectors(p, run)] == [PIN]


def test_directory_links(project):
    p, run = project
    outside = p.parent / "outside"
    outside.mkdir()
    (p / "production/collectors").symlink_to(outside)
    assert (observe(store.save_collector, p, SPEC, CODE), list(outside.iterdir())) == (
        "SOURCE_INTEGRITY",
        [],
    )


def test_ancestor(project):
    p, run = project
    alias = p.parent.parent / (p.parent.name + "-link")
    alias.symlink_to(p.parent)
    assert (
        observe(store.save_collector, alias / p.name, SPEC, CODE),
        (p / PRE["script_path"]).exists(),
    ) == ("SOURCE_INTEGRITY", False)


def test_file_links(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    script = p / PRE["script_path"]
    other = script.rename(p / "other")
    script.symlink_to(other)
    assert observe(store.get_collector, p, run, PIN) == "SOURCE_INTEGRITY"


def test_script_binding(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    f = p / PRE["script_path"]
    results = []
    for content in [CODE + "\n", CODE + "# other\n", "pass"]:
        f.write_text(content)
        results.append(observe(store.get_collector, p, run, PIN))
    assert results == ["SOURCE_INTEGRITY"] * 3


def test_registration_binding(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    f = p / "artifacts/state" / run / "production/collectors" / PIN / "receipt.json"
    receipt = json.loads(f.read_bytes())
    results = []
    for k in ["pin", "script_sha256", "script_path", "owner", "run"]:
        f.write_text(
            json.dumps(dict(receipt, **{k: "a" * 64}), sort_keys=True, separators=(",", ":"))
        )
        results.append(observe(store.get_collector, p, run, PIN))
    assert results == ["SOURCE_INTEGRITY"] * 5


def test_run_lock(project):
    p, run = project
    import fcntl

    with (p / "artifacts/run.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert (
            observe(store.save_collector, p, SPEC, CODE),
            (p / PRE["script_path"]).exists(),
        ) == ("COLLECTION_BUSY", False)


def test_swap_root(project):
    p, run = project
    orig = store.write

    def switch(fd, name, data, **kw):
        orig(fd, name, data, **kw)
        if name == "collect.py":
            p.rename(p.parent / "before")
            p.mkdir()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "write", switch)
        got = observe(store.save_collector, p, SPEC, CODE)
    assert (
        got == "SOURCE_INTEGRITY"
        and not any(p.iterdir())
        and not list((p.parent / "before/artifacts/state").rglob("receipt.json"))
    )


def test_lock_change(project):
    p, run = project

    def change():
        with store.context(p, run) as ctx:
            path = p / "artifacts/run.lock"
            path.rename(p / "old")
            path.touch()
            ctx.check()

    assert observe(change) == "SOURCE_INTEGRITY"


def test_current_change(project):
    p, run = project

    def change():
        with store.context(p, run) as ctx:
            (p / "artifacts/current.json").write_bytes(b"{}")
            ctx.check()

    assert observe(change) == "SOURCE_INTEGRITY"


def test_envelope(project):
    p, run = project
    store.save_collector(p, SPEC, CODE)
    path = p / "artifacts/state" / run / "production/collectors" / PIN / "receipt.json"
    raw = json.loads(path.read_bytes())
    assert (
        set(raw) == {"receipt", "seal"}
        and raw["receipt"] == dict(pin=PIN, spec=SPEC, last_attempt=None, releases=[])
        and len(raw["seal"]) == 64
    )
