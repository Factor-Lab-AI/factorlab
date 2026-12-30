"""Synthetic project collector contracts. Never execute provider code."""
from pathlib import Path

import pytest

from factorlab import production

SPEC = dict(version=1, title="样本", provider="Fixture", description="两条离线记录",
            dependencies=[], table="quotes", keys=["day"], time_column="day", expected_rows=2,
            columns=[dict(name="day", type="TEXT"), dict(name="value", type="REAL")])
CODE = 'def collect():\r\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\r\n'
PIN = "e2564b1272eb1f916b0ed5808a4cdda72cc7d7027966bb23a0f24487df5069e4"


def test_canonical_binding():
    preview = production.collectors.preview_collector(SPEC, CODE)
    assert preview.get("pin") == PIN


def test_reject_unsafe():
    api = production.collectors
    for bad in [dict(version=True), dict(title=" "), dict(provider="a\nb"), dict(table="SQLite_x"),
                dict(keys=["Day"]), dict(keys=["day"]*2), dict(time_column="value"),
                dict(expected_rows=True), dict(expected_rows=100001), dict(other=1),
                dict(columns=SPEC["columns"]*2), dict(dependencies=["p==1", "p==1"]),
                dict(dependencies=["--evil"]), dict(columns=[dict(name="day", type="BOOL")])]:
        with pytest.raises(api.CollectorError, match="INVALID_SPEC"):
            api.preview_collector(SPEC | bad, CODE)
    for bad in ["", "\ufeff"+CODE, "x", "async "+CODE, CODE+"print(1)", "x = f()\n"+CODE,
                "def collect(a): pass", CODE+"#"+("x"*65536), "@f\n"+CODE, CODE+"#\0"]:
        with pytest.raises(api.CollectorError, match="INVALID_SCRIPT"):
            api.preview_collector(SPEC, bad)
    assert api.preview_collector(SPEC, CODE.replace("\r", "")+"\n")["pin"] == PIN


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    from factorlab.scaffold import create
    from factorlab.project import load_project
    from factorlab.runs import execute

    root = tmp_path_factory.mktemp("core") / "project"
    create(root)
    return root, execute(load_project(root)).summary["run_id"]


@pytest.fixture
def project(template, tmp_path):
    import shutil

    return shutil.copytree(template[0], tmp_path / "project"), template[1]


def registration(project):
    root, run = project
    api = production.collectors
    assert api.list_collectors(root, run) == []
    marker = root / "marker"
    script = 'def collect():\n    open("marker","w").close()\n    return []'
    pin = production.save_collector(root, SPEC, script, run_id=run)
    assert production.save_collector(root, SPEC, script) == pin
    detail = api.get_collector(root, run, pin)
    assert detail["script"] == script+"\n" and not marker.exists()
    assert Path(root, detail["script_path"]).read_text() == detail["script"]
    listing, = api.list_collectors(root, run)
    assert "script" not in listing and not listing["collected"] and listing["latest"] is None
    return listing["status"]


def test_registration(project):
    assert registration(project) == "saved"


def test_binding_and_links(project):
    api = production.collectors
    root, run = project
    with pytest.raises(api.CollectorError):
        api.save_collector(root, SPEC, CODE, run_id="0"*64)
    with pytest.raises(api.CollectorError):
        api.get_collector(root, run, "../x")
    with pytest.raises(api.CollectorError, match="SOURCE_NOT_FOUND"):
        api.get_collector(root, run, PIN)
    target = root / "production/collectors"
    target.symlink_to(root)
    with pytest.raises(api.CollectorError):
        api.save_collector(root, SPEC, CODE)
    assert not (root / PIN).exists()
    target.unlink()
    script = target / PIN / "collect.py"
    script.parent.mkdir(parents=True)
    script.write_text("occupied")
    with pytest.raises(api.CollectorError, match="SOURCE_CONFLICT"):
        api.save_collector(root, SPEC, CODE)
    assert script.read_text() == "occupied"
    script.unlink()
    api.save_collector(root, SPEC, CODE)
    script.unlink()
    script.symlink_to(root / "factorlab.toml")
    with pytest.raises(api.CollectorError, match="SOURCE_INTEGRITY"):
        api.get_collector(root, run, PIN)


def test_typed_records():
    api = production.collectors
    rows = [{"day": "2026-01-05", "value": 1}, {"day": "2026-01-02", "value": None}]
    result = api.output.validate(SPEC, rows)
    assert result == ("2026-01-02", "2026-01-05")


def test_invalid_records():
    api = production.collectors
    validate = api.output.validate
    row = {"day": "2026-01-02", "value": 1.5}
    spec = SPEC | dict(expected_rows=None)
    for rows in [[], [row, row], [None], [row | dict(extra=1)], [row | dict(value=True)],
                 [row | dict(day=None)], [row | dict(day="2026-02-30")],
                 [row | dict(value=float("inf"))], [row | dict(day="")],
                 [row | dict(day="2026-01-04T09:00:00Z"), row]]:
        with pytest.raises(api.CollectorError):
            validate(spec, rows)
    with pytest.raises(api.CollectorError, match="INCOMPLETE_OUTPUT"):
        validate(SPEC, [row])
    stamp = "2026-02-28T14:30:00Z"
    assert validate(spec, [row | dict(day=stamp)]) == (stamp, stamp)
    integer = spec | dict(time_column=None, columns=[SPEC["columns"][0], dict(name="value", type="INTEGER")])
    assert validate(integer, [row | dict(value=2**63-1)]) == (None, None)
    for changes in [dict(value=2**63), dict(value=False), dict(day="x"*4097), dict(day="a\0")]:
        with pytest.raises(api.CollectorError):
            validate(integer, [dict(day="a", value=0) | changes])


def publish(project):
    api = production.collectors
    root, run = project
    before = (root/"artifacts/current.json").read_bytes()
    pin = production.save_collector(root, SPEC, CODE)
    result = api.collect_source(root, pin, run_id=run)
    assert result["collected"] and result["status"] == "collected"
    latest = result["latest"]
    assert latest["start"] == "2026-01-02" and latest["end"] == "2026-01-05"
    assert latest["row_count"] == 2 and all((root/p).is_file() for p in latest["files"])
    assert api.collect_source(root, pin)["latest"] == latest
    assert api.get_collector(root, run, pin)["latest"] == latest
    assert api.list_collectors(root, run)[0]["collected"]
    assert (root/"artifacts/current.json").read_bytes() == before
    for page, size in [(0, 1), (1, 101), (True, 1)]:
        with pytest.raises(api.CollectorError):
            api.collection_rows(root, run, pin, page=page, page_size=size)
    assert api.collection_rows(root, run, pin, page=3, page_size=1)["rows"] == []
    return api.collection_rows(root, run, pin, page=2, page_size=1)["rows"]


def test_publish(project):
    assert publish(project) == [{"day": "2026-01-05", "value": 2.0}]


VARIABLE = """def collect():
    from pathlib import Path
    print("SYNTHETIC_PRIVATE")
    return [{"day":"2026-01-01","value":int(Path("input").read_text())}]
"""


def history(root):
    api = production.collectors
    pin = api.save_collector(root, SPEC | dict(expected_rows=1), VARIABLE)
    (root/"input").write_text("1")
    old = api.collect_source(root, pin)["latest"]
    (root/"input").write_text("2")
    new = api.collect_source(root, pin)["latest"]
    assert old != new
    return pin, old, new


def corrupt(project):
    root, run = project
    api = production.collectors
    pin, old, new = history(root)
    (root/new["files"][0]).write_bytes(b"bad")
    with pytest.raises(api.CollectorError, match="ARTIFACT_INTEGRITY"):
        api.collection_rows(root, run, pin)
    rows = api.collection_rows(root, run, pin, release_sha256=old["release_sha256"])
    assert rows["rows"][0]["value"] == 1
    item = api.get_collector(root, run, pin)
    listing, = api.list_collectors(root, run)
    assert item["latest"] == old and not listing["collected"]
    assert listing["status"] == item["status"]
    (root/old["files"][1]).unlink()
    assert api.get_collector(root, run, pin)["latest"] is None
    return item["status"]


def test_corrupt_latest(project):
    assert corrupt(project) == "integrity_error"


def test_failed_attempt(project, capfd):
    root, run = project
    api = production.collectors
    pin, _, latest = history(root)
    (root/"input").unlink()
    with pytest.raises(api.CollectorError, match="^COLLECTION_FAILED$"):
        api.collect_source(root, pin)
    assert "SYNTHETIC_PRIVATE" not in str(capfd.readouterr())
    item = api.get_collector(root, run, pin)
    assert item["latest"] == latest and item["status"] == "failed"
    assert item["last_attempt"]["error_code"] == "COLLECTION_FAILED"
    for code, error in [("return []", "INCOMPLETE_OUTPUT"), ("return 1", "INVALID_OUTPUT"),
                        ("return [dict(bad=float('nan'))]", "INVALID_OUTPUT")]:
        bad = api.save_collector(root, SPEC, "def collect(): "+code)
        with pytest.raises(api.CollectorError, match=error):
            api.collect_source(root, bad)
        assert not api.get_collector(root, run, bad)["collected"]


def interrupted(project, monkeypatch):
    root, run = project
    api = production.collectors
    pin = api.save_collector(root, SPEC, CODE)
    original = api.store.Context.commit

    def stop(ctx, fd, receipt):
        if receipt["releases"]:
            raise KeyboardInterrupt
        original(ctx, fd, receipt)

    with monkeypatch.context() as m:
        m.setattr(api.store.Context, "commit", stop)
        with pytest.raises(KeyboardInterrupt):
            api.collect_source(root, pin)
    item = api.get_collector(root, run, pin)
    assert not item["collected"]
    with pytest.raises(api.CollectorError, match="SOURCE_NOT_FOUND"):
        api.collection_rows(root, run, pin)
    assert api.collect_source(root, pin)["status"] == "collected"
    return item["status"]


def test_interrupted_writer(project, monkeypatch):
    assert interrupted(project, monkeypatch) == "failed"


def test_running_old_reader_and_competitor(project, monkeypatch):
    root, run = project
    api = production.collectors
    pin, _, latest = history(root)
    execute = api.runner.execute

    def inspect_running(directory, preview):
        with pytest.raises(api.CollectorError, match="COLLECTION_BUSY"):
            api.collect_source(root, pin)
        item = api.get_collector(root, run, pin)
        assert item["status"] == "running" and item["latest"] == latest
        assert api.collection_rows(root, run, pin)["rows"][0]["value"] == 2
        return execute(directory, preview)

    monkeypatch.setattr(api.runner, "execute", inspect_running)
    assert api.collect_source(root, pin)["collected"]


def test_swap_before_execution(project, monkeypatch):
    import os
    root, run = project
    api = production.collectors
    pin = api.save_collector(root, SPEC, CODE)
    execute = api.runner.execute

    def swap(directory, preview):
        path = root / preview["script_path"]
        path.write_text('def collect(): open("unsafe", "w").close()')
        return execute(directory, preview)

    monkeypatch.setattr(api.runner, "execute", swap)
    with pytest.raises(api.CollectorError, match="SOURCE_INTEGRITY"):
        api.collect_source(root, pin)
    assert not (root / "unsafe").exists()
    path = root / "production/collectors" / pin / "collect.py"
    path.unlink()
    os.mkfifo(path)
    with pytest.raises(api.CollectorError, match="SOURCE_INTEGRITY"):
        api.collect_source(root, pin)


def test_empty_unconstrained():
    api = production.collectors
    with pytest.raises(api.CollectorError) as error:
        api.output.validate(SPEC | dict(expected_rows=None), [])
    assert str(error.value) == "INVALID_OUTPUT"


def test_script_edges():
    api = production.collectors
    script = '"doc"\nimport math\nK=1\ndef helper(n=1): return n\n' + CODE
    assert api.preview_collector(SPEC, script)["pin"] != PIN
    for source in ["def f(x: eval('1')): pass\n", "secret='private'\n"]:
        with pytest.raises(api.CollectorError, match="INVALID_SCRIPT"):
            api.preview_collector(SPEC, source + CODE)
    for size in (65535, 65536):
        normalized = CODE.replace("\r", "")
        text = normalized+"#"+" "*(size-len(normalized)-2)+"\n"
        assert len(api.preview_collector(SPEC, text)["script"].encode()) == size


def test_timeout_and_orphan(project, monkeypatch):
    root, run = project
    api = production.collectors
    pin = api.save_collector(root, SPEC, "def collect():\n    import time\n    time.sleep(2)\n    return []")
    assert api.runner.TIMEOUT == 120
    with monkeypatch.context() as context:
        context.setattr(api.runner, "TIMEOUT", 0.2)
        with pytest.raises(api.CollectorError, match="COLLECTION_FAILED"):
            api.collect_source(root, pin)
    directory = root / "artifacts/state" / run / "production/collectors"
    (directory/".tmp").mkdir()
    (directory/("1"*64)).mkdir()
    assert len(api.list_collectors(root, run)) == 1
    with pytest.raises(api.CollectorError, match="SOURCE_NOT_FOUND"):
        api.get_collector(root, run, "1"*64)


def test_parent_link(project):
    root, run = project
    alias = root.parent / "alias"
    alias.symlink_to(root.parent)
    try:
        production.save_collector(alias / root.name, SPEC, CODE, run_id=run)
    except production.collectors.CollectorError:
        pass
    assert not (root / "production/collectors").exists()


def test_run_and_project_scope(project, tmp_path):
    import shutil

    root, run = project
    api = production.collectors
    pin = api.save_collector(root, SPEC, CODE)
    other = shutil.copytree(root, tmp_path / "duplicate")
    with pytest.raises(api.CollectorError, match="SOURCE_INTEGRITY"):
        api.collect_source(other, pin)
    with pytest.raises(api.CollectorError, match="SOURCE_INTEGRITY"):
        api.collect_source(root, pin, run_id="0"*64)
    script = root / "production/collectors" / pin / "collect.py"
    script.write_bytes(CODE.encode())
    with pytest.raises(api.CollectorError, match="SOURCE_INTEGRITY"):
        api.get_collector(root, run, pin)


def test_read_growth_limit(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace
    store = production.collectors.store
    (tmp_path / "file").write_bytes(b"0123")
    fd = os.open(tmp_path, os.O_DIRECTORY)
    try:
        real = os.fstat
        def changed(descriptor):
            return SimpleNamespace(st_mode=real(descriptor).st_mode, st_nlink=1, st_size=1)
        with monkeypatch.context() as m:
            m.setattr(os, "fstat", changed)
            with pytest.raises(OSError, match="^size$"):
                store.read(fd, "file", 3)
    finally:
        os.close(fd)


def test_binding(project, monkeypatch):
    root, run = project
    api = production.collectors
    write = api.store.write

    def exchange(fd, name, *args, **kwargs):
        write(fd, name, *args, **kwargs)
        if name == "collect.py":
            root.rename(root.with_name("moved"))
            root.mkdir()

    monkeypatch.setattr(api.store, "write", exchange)
    try:
        status = api.save_collector(root, SPEC, CODE, run_id=run)
    except api.CollectorError as exc:
        status = str(exc)
    assert status == "SOURCE_INTEGRITY"


def test_retry_save_and_external_links(project, monkeypatch):
    import os
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    root, run = project
    api = production.collectors
    entered, resume = Event(), Event()

    def interrupt(*args):
        entered.set()
        resume.wait(timeout=10)
        raise InterruptedError

    with monkeypatch.context() as m, ThreadPoolExecutor(1) as pool:
        m.setattr(api.store.Context, "commit", interrupt)
        pending = pool.submit(api.save_collector, root, SPEC, CODE)
        assert entered.wait(10)
        try:
            with pytest.raises(api.CollectorError, match="COLLECTION_BUSY"):
                api.save_collector(root, SPEC, CODE)
        finally:
            resume.set()
        with pytest.raises(api.CollectorError):
            pending.result()
    assert api.list_collectors(root, run) == []
    assert api.save_collector(root, SPEC, CODE) == PIN
    script = root / api.get_collector(root, run, PIN)["script_path"]
    os.link(script, root / "external-link")
    with pytest.raises(api.CollectorError, match="SOURCE_INTEGRITY"):
        api.collect_source(root, PIN)
