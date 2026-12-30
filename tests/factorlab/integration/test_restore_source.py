"""Offline, synthetic Studio runs. Installed-wheel checks are covered separately."""

import json
import shlex
import shutil
import sqlite3
from pathlib import Path

import pytest
from test_project_studio import open_app
from test_project_studio import original as original  # noqa: PLC0414

from factorlab.production import restore_source as restore
from factorlab.six.authoring import ledger, sources

SPEC = {"provider": "yfinance", "symbol": "QQQ", "days": 10, "unit": "sessions", "interval": "1d"}
PIN = "095e856c002f5a7b77562602cfa01fd72fafdc1c2318a7ab7685fbc7ba136499"


def call(root, capsys, *args):
    code = restore.main(["--project", str(root), *args])
    output = capsys.readouterr()
    return code, json.loads(output.out) if output.out else output.err


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def old(original, tmp_path, monkeypatch):
    root = tmp_path / "synthetic"
    shutil.copytree(original, root)
    app = open_app((root, tmp_path))
    with app.state.studio.registry._db() as db:
        ledger.register_source(db, sources.definition(SPEC))
        ledger.register_source(db, sources.definition(dict(SPEC, unit="calendar")))
    # Scaffold tests have no installed distribution. Keep real run and state checks.
    monkeypatch.setattr(restore, "_installed", lambda root, run: None, raising=False)
    monkeypatch.setattr(restore, "_legacy_release", lambda run: None, raising=False)
    return root


def test_prepare(old, capsys):
    before = snapshot(old)
    code, result = call(old, capsys, "--prepare")
    assert (code, result if code else [s["spec"]["unit"] for s in result], snapshot(old) == before) == (
        0,
        ["sessions", "calendar"],
        True,
    )


def test_wrong_operation_is_read_only(old, capsys):
    before = snapshot(old)
    code, _ = call(old, capsys, "--prepare", "--confirm")
    assert (code != 0, snapshot(old)) == (True, before)


@pytest.fixture(scope="module")
def second(original, tmp_path_factory):
    from factorlab.project import load_project
    from factorlab.runs import execute

    root = tmp_path_factory.mktemp("next") / "project"
    shutil.copytree(original, root)
    prices = root / "production/prices.py"
    prices.write_text(prices.read_text() + "\n# upgrade\n")
    key = execute(load_project(root)).summary["run_id"]
    open_app((root, root.parent))
    return root, key


@pytest.fixture
def upgraded(old, capsys, second):
    _, entries = call(old, capsys, "--prepare")
    entry = entries[0]
    src, key = second
    for part in ("runs", "state"):
        folder = Path("artifacts", part, key)
        shutil.copytree(src / folder, old / folder)
    shutil.copyfile(src / "production/prices.py", old / "production/prices.py")
    shutil.copyfile(src / "artifacts/current.json", old / "artifacts/current.json")
    (old / "artifacts" / f".studio-{key}.lock").touch()
    return old, shlex.split(entry["preview"])[6:], key


def test_preview(upgraded, capsys):
    root, args, key = upgraded
    before = snapshot(root)
    code, result = call(root, capsys, *args)
    assert (
        code,
        result if code else (result["run_id"], result["spec"], result["source_id"]),
        snapshot(root) == before,
    ) == (0, (key, SPEC, PIN), True)


def test_no_proof_or_cloned_root(upgraded, capsys, tmp_path):
    root, args, _ = upgraded
    clone = tmp_path / "clone"
    shutil.copytree(root, clone)
    for target, options in [(clone, args), (root, args[:-2]), (root, args[:-1] + ["0" * 64])]:
        before = snapshot(target)
        code, text = call(target, capsys, *options)
        assert code and PIN not in text and snapshot(target) == before


def test_replaced_database(upgraded, capsys):
    root, args, _ = upgraded
    db = root / "artifacts/state" / args[1] / "studio.sqlite"
    backup = db.rename(db.with_suffix(".backup"))
    shutil.copyfile(backup, db)
    assert call(root, capsys, *args)[0] != 0


def test_bound_command(upgraded, capsys):
    root, args, _key = upgraded
    _, preview = call(root, capsys, *args)
    command = shlex.split(preview.get("confirm_command", ""))
    assert command[:-1] == [
        str(root / ".venv/bin/python"),
        "-I",
        "-m",
        "factorlab.production.restore_source",
        "--project",
        str(root),
        *args,
        "--confirm",
        "--target",
    ]


@pytest.fixture
def ready(upgraded, capsys):
    root, args, key = upgraded
    _, preview = call(root, capsys, *args)
    return root, shlex.split(preview["confirm_command"])[6:], key


def test_confirm(ready, capsys):
    root, args, key = ready
    before = snapshot(root)
    code, output = call(root, capsys, *args)
    changed = {k for k, v in snapshot(root).items() if before.get(k) != v}
    assert (code, output, changed) == (
        0,
        {"source_id": PIN, "revision": 1, "run_id": key, "collected": False},
        {Path("artifacts/state", key, "studio.sqlite")},
    )


def test_stale_target(ready, capsys):
    root, args, key = ready
    with sqlite3.connect(root / "artifacts/state" / key / "studio.sqlite") as db:
        ledger.register_source(db, sources.definition(dict(SPEC, symbol="ABC")))
    before = snapshot(root)
    code, _ = call(root, capsys, *args)
    assert code and snapshot(root) == before


def test_receipt_loss(ready, capsys):
    root, args, key = ready
    call(root, capsys, *args)
    committed = snapshot(root)
    retry = call(root, capsys, *args)
    assert (retry, snapshot(root) == committed) == (
        (0, {"run_id": key, "revision": 1, "source_id": PIN, "collected": False}),
        True,
    )


def test_interruption(ready, capsys, monkeypatch):
    root, args, _key = ready
    before = snapshot(root)
    register = ledger.register_source

    def interrupt(db, plan):
        register(db, plan)
        raise RuntimeError("private sentinel")

    with monkeypatch.context() as patch:
        patch.setattr(ledger, "register_source", interrupt)
        assert call(root, capsys, *args) == (1, "RESTORE_REJECTED\n")
        assert snapshot(root) == before
    assert call(root, capsys, *args)[0] == 0


@pytest.mark.parametrize(
    "variant",
    [
        "old",
        "new",
        "run",
        "studio",
        "alias",
        "link",
        "sidecar",
        "current",
        "receipt",
        "binding",
        "tamper",
    ],
)
def test_changes_after_preview(ready, capsys, variant, tmp_path):
    import fcntl
    from contextlib import ExitStack

    root, args, key = ready
    base = root / "artifacts"
    old = args[1]
    db = base / "state" / old / "studio.sqlite"
    with ExitStack() as stack:
        if variant in ("old", "new", "run"):
            name = {"old": f".studio-{old}.lock", "new": f".studio-{key}.lock", "run": "run.lock"}[
                variant
            ]
            lock = stack.enter_context((base / name).open("rb"))
            fcntl.flock(lock, fcntl.LOCK_EX)
        elif variant == "studio":
            (base / "state" / key / "binding.json").unlink()
        elif variant == "alias":
            alias = tmp_path / "alias"
            alias.symlink_to(root)
            root = alias
        elif variant == "link":
            db.symlink_to(db.rename(tmp_path / "other"))
        elif variant == "sidecar":
            db.with_name("studio.sqlite-wal").touch()
        elif variant == "current":
            (base / "current.json").write_text("{}")
        elif variant == "receipt":
            (base / "runs" / old / "receipt.json").write_text("{}")
        elif variant == "binding":
            (db.parent / "binding.json").write_text("{}")
        else:
            with sqlite3.connect(db) as conn:
                conn.execute("UPDATE production_sources SET spec='{}'")
        before = snapshot(root)
        code, _ = call(root, capsys, *args)
        assert code and snapshot(root) == before


def test_initialize_hint(upgraded, capsys):
    root, args, key = upgraded
    shutil.rmtree(root / "artifacts/state" / key)
    (root / "artifacts" / f".studio-{key}.lock").unlink()
    before = snapshot(root)
    assert (call(root, capsys, *args), snapshot(root) == before) == (
        (1, "RESTORE_INIT_REQUIRED 请先启动当前 Studio 一次并关闭，再重新预览。\n"),
        True,
    )


def test_verify_legacy_release():
    from types import SimpleNamespace

    receipt = {
        "environment": {"framework_sha256": restore.LEGACY_FRAMEWORK},
        "code": {"framework-wheel.sha256": restore.LEGACY_PIN},
    }
    run = SimpleNamespace(summary={"framework": "0.1.0"}, receipt=receipt)
    restore._legacy_release(run)
    receipt["environment"]["framework_sha256"] = "1" * 64
    with pytest.raises(ValueError):
        restore._legacy_release(run)


def test_uninstalled_scaffold(original, capsys):
    assert call(original, capsys, "--prepare") == (1, "RESTORE_REJECTED\n")


def test_old_self_consistent_replacement(ready, capsys):
    root, args, _ = ready
    db = root / "artifacts/state" / args[1] / "studio.sqlite"
    with sqlite3.connect(db) as conn:
        ledger.register_source(conn, sources.definition(dict(SPEC, symbol="XYZ")))
    before = snapshot(root)
    assert call(root, capsys, *args)[0] and snapshot(root) == before


def test_old_untrusted_version(old, monkeypatch, capsys):
    monkeypatch.setattr(restore, "TEMPLATE", "0" * 64)
    assert call(old, capsys, "--prepare") == (1, "RESTORE_REJECTED\n")


def test_old_duplicate_field(old, capsys):
    (db,) = old.glob("artifacts/state/*/studio.sqlite")
    with sqlite3.connect(db) as conn:
        conn.execute("""UPDATE production_sources SET spec='{"unit":"calendar","unit":"sessions"}'""")
    assert call(old, capsys, "--prepare") == (1, "RESTORE_REJECTED\n")


def test_no_overwrite_conflict(upgraded, capsys):
    root, args, key = upgraded
    with sqlite3.connect(root / "artifacts/state" / key / "studio.sqlite") as db:
        db.execute("INSERT INTO production_sources VALUES (1, ?, '{}', 'bad')", (PIN,))
    _, preview = call(root, capsys, *args)
    before = snapshot(root)
    code, _ = call(root, capsys, *shlex.split(preview["confirm_command"])[6:])
    assert code and snapshot(root) == before


def test_prepare_options(old, capsys):
    assert call(old, capsys, "--prepare", "--proof", "private")[0] == 1
    assert call(old, capsys, "--from-run", "../../tmp")[0] == 1


def test_binding_drift(ready, capsys, monkeypatch):
    root, args, key = ready
    folder = root / "artifacts/state" / key
    db = folder / "studio.sqlite"
    original_bytes = db.read_bytes()
    register = ledger.register_source

    def drift(conn, plan):
        revision = register(conn, plan)
        (folder / "binding.json").write_bytes(b"{}")
        return revision

    monkeypatch.setattr(ledger, "register_source", drift)
    code, _ = call(root, capsys, *args)
    assert (code, db.read_bytes() == original_bytes) == (1, True)


def test_unknown_legacy_columns(old, capsys):
    (db,) = old.glob("artifacts/state/*/studio.sqlite")
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE production_sources ADD COLUMN extra TEXT")
    before = snapshot(old)
    assert (call(old, capsys, "--prepare"), snapshot(old) == before) == ((1, "RESTORE_REJECTED\n"), True)


def test_lock_replacement(ready, capsys, monkeypatch):
    root, args, key = ready
    db = root / "artifacts/state" / key / "studio.sqlite"
    before = db.read_bytes()
    record = ledger.record

    def exchange(*values):
        record(*values)
        lock = root / "artifacts/run.lock"
        lock.unlink()
        lock.touch()

    monkeypatch.setattr(ledger, "record", exchange)
    code, _ = call(root, capsys, *args)
    assert (code, db.read_bytes() == before) == (1, True)


def test_corrupt_index(old, capsys):
    from contextlib import closing

    (path,) = old.glob("artifacts/state/*/studio.sqlite")
    with closing(sqlite3.connect(path)) as db:
        size = db.execute("PRAGMA page_size").fetchone()[0]
        page = db.execute(
            "SELECT rootpage FROM sqlite_schema WHERE type='index' AND tbl_name='production_sources'"
        ).fetchone()[0]
    raw = bytearray(path.read_bytes())
    offset = raw.index(PIN.encode(), (page - 1) * size, page * size)
    raw[offset + 63] ^= 1
    path.write_bytes(raw)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT source_id FROM production_sources NOT INDEXED").fetchall()
        if (PIN,) not in rows or db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]:
            pytest.fail("fixture must retain the row but corrupt its unique index")
    before = snapshot(old)
    assert (call(old, capsys, "--prepare"), snapshot(old) == before) == ((1, "RESTORE_REJECTED\n"), True)


def test_post_record_binding(ready, capsys, monkeypatch):
    from contextlib import closing

    root, args, key = ready
    folder = root / "artifacts/state" / key
    path = folder / "studio.sqlite"
    before = path.read_bytes()
    record = ledger.record
    staged = []

    def counts(db):
        return (
            db.execute("SELECT count(*) FROM production_sources").fetchone()[0],
            db.execute("SELECT count(*) FROM journal WHERE action='restore_source'").fetchone()[0],
            ledger.revision(db),
        )

    def drift(db, *values):
        record(db, *values)
        staged.append(counts(db))
        (folder / "binding.json").write_bytes(b"{}")

    monkeypatch.setattr(ledger, "record", drift)
    result = call(root, capsys, *args)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        after = counts(db)
    assert (staged, result, after, path.read_bytes() == before) == (
        [(1, 1, 1)], (1, "RESTORE_REJECTED\n"), (0, 0, 0), True
    )


def test_help_parameter_origin(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "160")
    restore.main(["--help"])
    lines = [line.strip() for line in capsys.readouterr().out.splitlines()]
    origins = {line.split()[0]: line.split(maxsplit=2)[-1] for line in lines if line.startswith("--")}
    assert [origins[key] for key in ("--from-run", "--source-id", "--proof", "--target")] == [
        "升级前 --prepare 输出的旧运行 from_run",
        "升级前 --prepare 输出的来源 source_id",
        "升级前 --prepare 输出并独立保存的见证 proof",
        "当前预览输出的 confirm_command 中的 --target 值",
    ]
