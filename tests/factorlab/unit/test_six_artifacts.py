"""Public release tests for portable FactorLab artifacts."""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from factorlab.io.artifacts import (
    ArtifactError,
    Table,
    describe,
    open_db,
    publish,
    read_rows,
    reference,
)


def example(root, version="v1", rows=None, **options):
    rows = [{"sid": "A", "price": 10.0}, {"sid": "B", "price": None}] if rows is None else rows
    return publish(
        root,
        kind="dataset",
        name="daily",
        version=version,
        tables={"bars": Table({"sid": "text", "price": "float64"}, ["sid"], rows)},
        **options,
    )


def test_move_only_snapshot_and_description(tmp_path):
    path = example(tmp_path)
    new = tmp_path / "moved"
    new.mkdir()
    for name in ["artifact.sqlite", "manifest.json"]:
        shutil.copy(path / name, new)
    sha = describe(path)["release_sha256"]
    assert len(sha) == 64
    assert describe(new, expected_sha=sha)["tables"][0]["key"] == ["sid"]
    assert read_rows(new, "bars") == [{"sid": "A", "price": 10.0}, {"sid": "B", "price": None}]
    assert read_rows(new, "bars", columns=["sid"]) == [{"sid": "A"}, {"sid": "B"}]


def test_noop_order_version_and_revisions(tmp_path):
    path = example(tmp_path)
    frozen = describe(path)
    same = [{"sid": "B", "price": None}, {"sid": "A", "price": 10.0}]
    stamp = (path / "artifact.sqlite").stat().st_mtime_ns
    assert example(tmp_path, rows=same) == path
    assert (path / "artifact.sqlite").stat().st_mtime_ns == stamp
    assert describe(path) == frozen
    other = describe(example(tmp_path, "v2", same))
    assert other["content_sha256"] == frozen["content_sha256"]
    assert other["release_sha256"] != frozen["release_sha256"]
    with pytest.raises(ArtifactError, match="VERSION_CONFLICT"):
        example(tmp_path, rows=same[:1])
    with pytest.raises(ArtifactError):
        example(tmp_path, "bad", same * 2)
    assert describe(path) == frozen
    assert not (path.parent / "bad").exists()


@pytest.mark.parametrize("field,value", [("version", "../oops"), ("kind", "a"), ("name", "/bad")])
def test_invalid_destination(tmp_path, field, value):
    config = {"kind": "dataset", "name": "test", "version": "v1", field: value}
    with pytest.raises(ArtifactError):
        publish(tmp_path, **config, tables={"bars": Table({"sid": "text"}, ["sid"], [])})


def test_sha_and_public_projection(tmp_path):
    d = example(tmp_path)
    sha = describe(d)["release_sha256"]
    with pytest.raises(ArtifactError):
        read_rows(d, "bars", expected_sha="0" * 64)
    with pytest.raises(ArtifactError):
        read_rows(d, "bars", columns=["oops"])
    with pytest.raises(ArtifactError):
        read_rows(d, "sqlite_schema")
    with pytest.raises(ArtifactError):
        reference(d, "src", tables=["secret"])
    with pytest.raises(ArtifactError):
        example(tmp_path, version="v3", quality={"status": "fail"})
    (d / "artifact.sqlite").write_bytes(b"bad")
    with pytest.raises(ArtifactError):
        describe(d, expected_sha=sha)
    (d / "manifest.json").write_text("{}")
    with pytest.raises(ArtifactError):
        describe(d)


def test_transitive_roots_and_conflicts(tmp_path):
    d = example(tmp_path)
    ancestor = reference(d, "prices")

    def derive(name, inputs):
        return publish(
            tmp_path,
            name=name,
            version="v1",
            kind="factor",
            tables={"f": Table({"id": "int64"}, ["id"], [{"id": 1}])},
            inputs=inputs,
        )

    f = derive("mom", [ancestor])
    assert describe(f)["roots"][0]["release_sha256"] == ancestor["release_sha256"]
    m = derive("joined", [reference(f, "factor"), ancestor])
    assert len(describe(m)["roots"]) == 1
    with pytest.raises(ArtifactError, match="ROOT_CONFLICT"):
        derive("wrong", [reference(f, "factor"), reference(example(tmp_path, "v2"), "prices")])


def test_minimal_import():
    subprocess.run(
        [
            sys.executable,
            "-S",
            "-c",
            "import factorlab.io.artifacts; import sys; assert 'factorlab.market.panel' not in sys.modules",
        ],
        check=True,
    )


def test_invalid_fields_and_ambiguous_inputs(tmp_path):
    d = example(tmp_path)
    ref = reference(d, "daily")
    with pytest.raises(ArtifactError, match="DUPLICATE_ALIAS"):
        example(tmp_path, "v2", inputs=[ref, ref])
    with pytest.raises(ArtifactError):
        example(tmp_path, "v3", rows=[{"sid": "A", "price": float("inf")}])
    with pytest.raises(ArtifactError):
        example(tmp_path, "v4", rows=[{"sid": "A", "price": float("nan")}])
    with pytest.raises(ArtifactError):
        publish(
            tmp_path,
            name="a",
            kind="dataset",
            version="v1",
            tables={"bad ;": Table({"k": "text"}, ["k"], [])},
        )
    with pytest.raises(ArtifactError):
        describe(tmp_path / "absent")
    with pytest.raises(ArtifactError):
        open_db(tmp_path / "absent")


def test_blob_clock_and_missing_columns(tmp_path):
    columns = {"id": "int64", "payload": "blob", "at": "instant"}
    clock = {"event": "at", "known": "at"}

    def write(at, extra=None):
        return publish(
            tmp_path,
            name="archive",
            kind="model",
            version="v1",
            tables={
                "state": Table(
                    columns,
                    ["id"],
                    [dict(id=1, payload=b"payload", at=at, **(extra or {}))],
                    clock=clock,
                )
            },
        )

    with pytest.raises(ArtifactError):
        write("not-time")
    at = "2025-01-01T00:00:00.000000Z"
    with pytest.raises(ArtifactError):
        write(at, {"additional_field": "silent loss"})
    release = write(at)
    assert read_rows(release, "state")[0]["payload"] == b"payload"
    assert describe(release)["tables"][0]["range"]["start"] == at


def test_projection_and_clock(tmp_path):
    path = example(tmp_path)
    with pytest.raises(ArtifactError, match="COLUMN_MISSING"):
        reference(path, "prices", tables=["bars"], projection={"bars": ["wrong"]})
    with pytest.raises(ArtifactError):
        publish(
            tmp_path,
            name="bad",
            kind="dataset",
            version="v1",
            tables={"b": Table({"id": "text"}, ["id"], [], clock={"known": "typo", "event": "id"})},
        )
    with pytest.raises(ArtifactError):
        publish(
            tmp_path,
            name="naive",
            kind="dataset",
            version="v1",
            tables={"b": Table({"id": "instant"}, ["id"], [{"id": "2024-01-01T01:01:01"}])},
        )
    p = publish(
        tmp_path,
        name="tz",
        kind="dataset",
        version="v1",
        tables={"b": Table({"id": "instant"}, ["id"], [{"id": "2025-01-01T09:00:00-05:00"}])},
    )
    assert read_rows(p, "b")[0]["id"] == "2025-01-01T14:00:00.000000Z"


def _reseal(path, change):
    manifest = path / "manifest.json"
    body = json.loads(manifest.read_text())
    del body["release_sha256"]
    change(body)
    body["file_sha256"] = hashlib.sha256((path / "artifact.sqlite").read_bytes()).hexdigest()
    normalized = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    body["release_sha256"] = hashlib.sha256(normalized.encode()).hexdigest()
    manifest.write_text(json.dumps(body))


@pytest.mark.parametrize(
    "change",
    [
        lambda m: m.pop("producer"),
        lambda m: m.update(quality={"status": "failed"}),
        lambda m: m["tables"][0].update(name="absent"),
        lambda m: m["tables"][0]["columns"][0].update(name="absent"),
        lambda m: m["tables"][0]["columns"][1].update(type="text"),
        lambda m: m["tables"][0].update(key=["price"]),
        lambda m: m.update(content_sha256="1" * 64),
        lambda m: m["tables"][0].update(content_sha256="a" * 64),
        lambda m: m["tables"][0]["coverage"].update(rows=17),
        lambda m: m.update(inputs=[], roots=[]),
        lambda m: m.update(roots=[]),
    ],
)
def test_resealed_inconsistent_snapshots_rejected(tmp_path, change):
    path = example(tmp_path, "derived", inputs=[reference(example(tmp_path), "bars")])
    _reseal(path, change)
    with pytest.raises(ArtifactError):
        describe(path)


@pytest.mark.parametrize(
    "sql",
    ["UPDATE bars SET price=77", "DELETE FROM root_ref", "UPDATE input_ref SET metadata='{}'"],
)
def test_resealed_sql_changes_still_fail_logical_checks(tmp_path, sql):
    path = example(tmp_path, "derived", inputs=[reference(example(tmp_path), "bars")])
    db = sqlite3.connect(path / "artifact.sqlite")
    with db:
        db.execute(sql)
    db.close()
    _reseal(path, lambda m: None)
    with pytest.raises(ArtifactError):
        describe(path)


def test_detached_branch_scopes(tmp_path):
    raw = example(tmp_path)
    refs = []
    for n, col in enumerate(("price", "sid")):
        ancestor = reference(
            raw,
            "daily",
            tables=["bars"],
            projection={"bars": [col]},
            scope={"period": n},
            transform_sha256=str(n) * 64,
        )
        derived = publish(
            tmp_path,
            kind="factor",
            name=f"f{n}",
            version="r1",
            tables={"f": Table({"v": "int64"}, ["v"], [{"v": 4}])},
            inputs=[ancestor],
        )
        refs.append(reference(derived, f"feature{n}"))
    model = example(tmp_path, "detached", inputs=refs)
    shutil.rmtree(raw)
    shutil.rmtree(tmp_path / "factor")
    paths = describe(model)["roots"][0]["paths"]
    assert [p[0]["alias"] for p in paths] == ["feature0", "feature1"]
    assert [p[1]["scope"]["period"] for p in paths] == [0, 1]
    assert [p[1]["projection"]["bars"] for p in paths] == [["price"], ["sid"]]
    assert [p[1]["transform_sha256"] for p in paths] == ["0" * 64, "1" * 64]


def test_no_disk_build_for_same_version(tmp_path, monkeypatch):
    path = example(tmp_path)

    def no_space(*args, **kwargs):
        raise OSError("temporary volume unavailable")

    monkeypatch.setattr(tempfile, "TemporaryDirectory", no_space)
    assert example(tmp_path) == path
    with pytest.raises(ArtifactError, match="VERSION_CONFLICT"):
        example(tmp_path, rows=[{"sid": "A", "price": -1}])
    with pytest.raises(ArtifactError, match="VERSION_CONFLICT"):
        example(tmp_path, producer={"id": "changed"})


@pytest.mark.parametrize("at", ["manifest", "stage", "published"])
def test_fault_before_or_after_atomic_rename(tmp_path, monkeypatch, at):
    previous = example(tmp_path)
    sha = describe(previous)["release_sha256"]
    dest = previous.parent / "v2"
    original = os.fsync

    def crash(fd):
        directory = stat.S_ISDIR(os.fstat(fd).st_mode)
        if (at == "manifest" and not directory) or (
            directory and dest.exists() == (at == "published")
        ):
            raise OSError("power cut")
        return original(fd)

    with monkeypatch.context() as fault:
        fault.setattr(os, "fsync", crash)
        with pytest.raises(OSError, match="power cut"):
            example(tmp_path, "v2")
    assert describe(previous)["release_sha256"] == sha
    assert dest.exists() == (at == "published")
    if dest.exists():
        assert describe(dest)["version"] == "v2"
    assert example(tmp_path, "v2") == dest


def test_public_type_hints():
    import factorlab

    for func in (publish, describe, open_db, read_rows, reference, factorlab.__getattr__):
        signature = inspect.signature(func)
        assert all(
            p.annotation is not inspect.Parameter.empty for p in signature.parameters.values()
        )
        assert signature.return_annotation is not inspect.Signature.empty


def test_logical_coverage_is_semantic(tmp_path):
    def release(version, valid):
        path = publish(
            tmp_path,
            kind="dataset",
            name="bars",
            version=version,
            tables={"t": Table({"id": "int64"}, ["id"], [{"id": 1}], coverage={"expected": valid})},
        )
        return describe(path)["content_sha256"]

    assert release("v1", 1) != release("v2", 2)


def test_normalized_digest_vector_in_new_interpreters(tmp_path):
    # Hand-built v1 bytes: canonical schema, I1/B27(14Z)/F(+0)/B1(ff), I2/N/N/N,
    # then UTF-8 {"rows":2}. The release timestamp and physical layout are irrelevant.
    expected = "8ced50c94f110174ea47ebb2ac56af05f603dc5f894f8a96f3c44b856d01745b"
    code = """
import sys
from factorlab.io.artifacts import Table, describe, publish
rows=[dict(k=1,t=sys.argv[2],v=float(sys.argv[3]),b=bytes([255])),dict(k=2,t=None,v=None,b=None)]
if sys.argv[3]=="-0": rows.reverse()
p=publish(sys.argv[1],kind="dataset",name="vector",version="v1",tables={
  "v": Table(dict(k="int64",t="instant",v="float64",b="blob"),["k"],rows)})
print(describe(p)["content_sha256"])
"""
    for at, zero in [("2025-01-01T09:00:00-05:00", "-0"), ("2025-01-01T14:00:00Z", "0")]:
        assert (
            subprocess.check_output(
                [sys.executable, "-S", "-c", code, str(tmp_path / zero), at, zero], text=True
            ).strip()
            == expected
        )


@pytest.mark.parametrize(
    "change",
    [
        lambda body: body.update(inputs={}),
        lambda body: body.update(producer="producer"),
        lambda body: body.update(quality={"status": "pass", "unknown": True}, capabilities={}),
        lambda body: body["tables"][0].update(key=[]),
        lambda body: body.update(protocol="unrelated"),
    ],
)
def test_invalid_manifest_structure(tmp_path, change):
    path = example(tmp_path)
    _reseal(path, change)
    with pytest.raises(ArtifactError):
        describe(path)


def test_bad_inputs_do_not_create_releases(tmp_path):
    for key, value in (
        ("inputs", [{"alias": "incomplete"}]),
        ("producer", "bad"),
        ("quality", "pass"),
    ):
        with pytest.raises(ArtifactError):
            example(tmp_path, **{key: value})
    assert not (tmp_path / "dataset/daily/v1").exists()


def test_write_conflicts_with_existing_publication(tmp_path):
    path = example(tmp_path)
    with pytest.raises(ArtifactError, match="VERSION_CONFLICT"):
        publish(
            tmp_path,
            kind="dataset",
            name="daily",
            version="v1",
            tables={"other": Table({"id": "int64"}, ["id"], [])},
        )
    with pytest.raises(ArtifactError):
        publish(tmp_path, kind="dataset", name="daily", version="v2", tables={})
    with pytest.raises(ArtifactError, match="UNKNOWN_TABLE"):
        reference(path, "alias", projection={"nonpublic": ["x"]})
    ref = reference(path, "alias", projection={"bars": ["sid"]})
    assert ref["projection"] == {"bars": ["sid"]}
    with pytest.raises(ArtifactError, match="VERSION_CONFLICT"):
        example(tmp_path, rows=[{"sid": "A", "price": 10.0}, {"sid": "A", "price": 10.0}])


def test_rename_race_preserves_first_release(tmp_path, monkeypatch):
    original = Path.rename

    def race(stage, dest):
        monkeypatch.setattr(Path, "rename", original)
        example(tmp_path, rows=[{"sid": "RACE", "price": 2.0}])
        return original(stage, dest)

    monkeypatch.setattr(Path, "rename", race)
    with pytest.raises(ArtifactError, match="VERSION_CONFLICT"):
        example(tmp_path)
    assert read_rows(tmp_path / "dataset/daily/v1", "bars")[0]["sid"] == "RACE"


def test_lazy_legacy_panel():
    import factorlab

    with pytest.raises(AttributeError):
        _ = factorlab.unknown
    assert callable(factorlab.load_panel)


def test_break_before_rename_does_not_publish(tmp_path, monkeypatch):
    old = example(tmp_path)

    def fail(_, dest):
        raise OSError("rename failed")

    with monkeypatch.context() as m:
        m.setattr(Path, "rename", fail)
        with pytest.raises(OSError, match="rename failed"):
            example(tmp_path, "v2")
    assert [p.name for p in old.parent.iterdir()] == ["v1"]
    assert read_rows(old, "bars")[0]["price"] == 10


def test_empty_clocked_table_roundtrip_and_race(tmp_path, monkeypatch):
    def create():
        return publish(
            tmp_path,
            name="daily",
            version="v1",
            kind="dataset",
            tables={
                "bars": Table(
                    {"sid": "text", "when": "instant"},
                    ("sid", "when"),
                    [],
                    clock={"event": "when", "known": "when"},
                )
            },
            capabilities=("demo",),
        )

    original = Path.rename

    def race(stage, dest):
        monkeypatch.setattr(Path, "rename", original)
        create()
        return original(stage, dest)

    monkeypatch.setattr(Path, "rename", race)
    path = create()
    assert describe(path)["tables"][0]["coverage"] == {"rows": 0}


def test_active_reads_are_readonly(tmp_path):
    release = example(tmp_path)
    con = open_db(release)
    try:
        assert con.execute("PRAGMA query_only").fetchone()[0] == 1
    finally:
        con.close()
    blocked = tmp_path / "bad-root"
    blocked.mkdir()
    (blocked / "dataset").symlink_to(tmp_path / "dataset", target_is_directory=True)
    with pytest.raises(ArtifactError, match="INVALID_DESTINATION"):
        example(blocked)


def test_ambiguous_duplicate_columns_and_malformed_rows(tmp_path):
    p = example(tmp_path)
    with pytest.raises(ArtifactError):
        read_rows(p, "bars", columns=["sid", "sid"])
    with pytest.raises(ArtifactError):
        publish(
            tmp_path,
            kind="dataset",
            name="dupe",
            version="v1",
            tables={"raw": Table({"id": "text"}, ["id", "id"], [])},
        )
    with pytest.raises(ArtifactError):
        publish(
            tmp_path,
            kind="dataset",
            name="bad",
            version="v1",
            tables={"raw": Table({"id": "text"}, ["id"], [])},
            inputs=[dict(reference(p, "alias"), roots=[{}])],
        )


def test_bad_reference_identity(tmp_path):
    p = example(tmp_path)
    ref = reference(p, "input")
    with pytest.raises(ArtifactError):
        example(tmp_path, "v2", inputs=[dict(ref, release_sha256="")])
    with pytest.raises(ArtifactError):
        publish(
            tmp_path,
            kind="dataset",
            name="invalid",
            version="v1",
            tables={"raw": Table({"id": "text"}, ["id"], [])},
            inputs=[dict(ref, roots=[{}])],
        )


def test_read_time_vs_substituted_snapshot(tmp_path, monkeypatch):
    path = example(tmp_path)
    file = path / "artifact.sqlite"
    alternate = tmp_path / "copy.sqlite"
    shutil.copyfile(file, alternate)
    original = sqlite3.connect

    def change_access_time(*args, **kwargs):
        db = original(*args, **kwargs)
        info = file.stat()
        os.utime(file, ns=(info.st_atime_ns + 10_000_000_000, info.st_mtime_ns))
        return db

    with monkeypatch.context() as context:
        context.setattr(sqlite3, "connect", change_access_time)
        db = open_db(path)
        db.close()

    def replace_before_read(*args, **kwargs):
        monkeypatch.setattr(sqlite3, "connect", original)
        alternate.replace(file)
        return original(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", replace_before_read)
    with pytest.raises(ArtifactError, match="SNAPSHOT_CHANGED"):
        open_db(path)


@pytest.mark.parametrize(
    "kind,value,stored,other",
    [
        ("int64", "7", 7, "8"),
        ("float64", "1.5", 1.5, "2.5"),
        ("text", 7, "7", 8),
    ],
)
def test_first_write_and_repeat_have_identical_types(tmp_path, kind, value, stored, other):
    def create(x):
        return publish(
            tmp_path,
            kind="dataset",
            name="typed",
            version="r1",
            tables={"items": Table({"k": kind}, ["k"], [{"k": x}])},
        )

    dest = create(value)
    assert read_rows(dest, "items") == [{"k": stored}]
    assert create(value) == create(stored) == dest
    with pytest.raises(ArtifactError, match="VERSION_CONFLICT"):
        create(other)


def test_sync_retry_after_rename_must_flush_parent(tmp_path, monkeypatch):
    path = example(tmp_path)
    dest = path.parent / "v2"
    sync = os.fsync

    def fail(fd):
        if dest.exists() and os.path.samestat(os.fstat(fd), dest.parent.stat()):
            raise OSError("parent flush")
        return sync(fd)

    with monkeypatch.context() as m:
        m.setattr(os, "fsync", fail)
        for _ in range(2):
            with pytest.raises(OSError, match="parent flush"):
                example(tmp_path, "v2")
    assert example(tmp_path, "v2") == dest


def test_exact_manifest_fsync_failure(tmp_path, monkeypatch):
    path = example(tmp_path)
    sync = os.fsync

    def fail(fd):
        if stat.S_ISREG(os.fstat(fd).st_mode) and any(
            os.path.samestat(os.fstat(fd), p.stat())
            for p in path.parent.glob(".build-*/manifest.json")
        ):
            raise OSError("manifest flush")
        return sync(fd)

    with monkeypatch.context() as m:
        m.setattr(os, "fsync", fail)
        with pytest.raises(OSError, match="manifest flush"):
            example(tmp_path, "v2")
    assert not (path.parent / "v2").exists()
    assert example(tmp_path) == path
