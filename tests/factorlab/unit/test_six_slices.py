"""Synthetic TDD tests for factorlab.io.slices controlled SQL -> Arrow -> Parquet slices."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from factorlab.io import artifacts, slices
from factorlab.io.artifacts import Table
from factorlab.io.slices import materialize, read_slice

# Fixed UTC ISO instants used by the synthetic fixtures.
JAN05_START = "2025-01-05T00:00:00.000000Z"
JAN05_END = "2025-01-05T21:00:00.000000Z"
JAN05_KN = "2025-01-05T21:05:00.000000Z"
JAN06_START = "2025-01-06T00:00:00.000000Z"
JAN06_END = "2025-01-06T21:00:00.000000Z"
JAN06_KN = "2025-01-06T21:05:00.000000Z"
JAN07_START = "2025-01-07T00:00:00.000000Z"
JAN07_END = "2025-01-07T21:00:00.000000Z"
JAN07_KN = "2025-01-07T21:05:00.000000Z"
JAN08_START = "2025-01-08T00:00:00.000000Z"
JAN08_REV = "2025-01-08T02:00:00.000000Z"
JAN08_LATE = "2025-01-08T02:00:00.000001Z"
JAN08_END = "2025-01-08T21:00:00.000000Z"
JAN08_KN = "2025-01-08T21:05:00.000000Z"
JAN09_START = "2025-01-09T00:00:00.000000Z"
JAN09_END = "2025-01-09T21:00:00.000000Z"
JAN09_KN = "2025-01-09T21:05:00.000000Z"
JAN10_START = "2025-01-10T00:00:00.000000Z"
DEC01 = "2024-12-01T00:00:00.000000Z"
FEB01_00 = "2025-02-01T00:00:00.000000Z"
FEB01_01 = "2025-02-01T01:00:00.000000Z"
FEB01_12 = "2025-02-01T12:00:00.000000Z"
FEB02_00 = "2025-02-02T00:00:00.000000Z"
MAR03_START = "2025-03-03T00:00:00.000000Z"
MAR03_END = "2025-03-03T21:00:00.000000Z"
MAR03_KN = "2025-03-03T21:05:00.000000Z"
MAR04_START = "2025-03-04T00:00:00.000000Z"
MAR04_END = "2025-03-04T21:00:00.000000Z"
MAR04_KN = "2025-03-04T21:05:00.000000Z"
MAR05_START = "2025-03-05T00:00:00.000000Z"

HEX = set("0123456789abcdef")
REQUIRED_MANIFEST_FIELDS = (
    "plan_digest",
    "source_refs",
    "layer",
    "run",
    "fold",
    "purpose",
    "role",
    "columns",
    "key",
    "scope",
    "start",
    "end_excl",
    "as_of",
    "warmup",
    "settlement",
    "rows",
    "schema_digest",
    "dependency_digest",
    "logical_digest",
    "file_sha256",
)


def _is_sha(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= HEX


def _bars_rows():
    return [
        {"sid": "A", "bar_end": JAN05_END, "available_at": JAN05_KN, "close": 99.0, "volume": 900},
        {"sid": "B", "bar_end": JAN06_END, "available_at": JAN06_KN, "close": 50.0, "volume": 500},
        {"sid": "A", "bar_end": JAN06_END, "available_at": JAN06_KN, "close": 100.0, "volume": 1000},
        {"sid": "A", "bar_end": JAN07_END, "available_at": JAN07_KN, "close": 101.0, "volume": 1100},
        {"sid": "A", "bar_end": JAN07_END, "available_at": JAN08_REV, "close": 101.5, "volume": 1150},
        {"sid": "B", "bar_end": JAN07_END, "available_at": JAN08_LATE, "close": 51.0, "volume": 520},
        {"sid": "C", "bar_end": JAN07_END, "available_at": JAN07_KN, "close": 25.0, "volume": 250},
        {"sid": "A", "bar_end": JAN08_END, "available_at": JAN08_KN, "close": 102.0, "volume": 1200},
        {"sid": "A", "bar_end": JAN09_END, "available_at": JAN09_KN, "close": 103.0, "volume": 1300},
    ]


def _bars_table(rows=None):
    return Table(
        columns={
            "sid": "text",
            "bar_end": {"type": "instant", "nullable": False, "semantic": "session_close"},
            "available_at": {"type": "instant", "nullable": False, "semantic": "first_usable"},
            "close": {
                "type": "float64",
                "nullable": True,
                "semantic": "close",
                "unit": "USD/share",
                "basis": "raw",
            },
            "volume": {"type": "int64", "nullable": True},
        },
        key=["sid", "bar_end", "available_at"],
        rows=list(_bars_rows() if rows is None else rows),
        role="market_bar",
        domain={
            "market": "US",
            "id_space": "demo.sid.v1",
            "universe": "DEMO",
            "calendar": "XNYS",
            "timezone": "America/New_York",
        },
        frequency="1d",
        clock={"event": "bar_end", "known": "available_at", "rule": "source_timestamp"},
    )


def _membership_rows():
    return [
        {"sid": "A", "start": DEC01, "end_excl": JAN08_START, "available_at": DEC01},
        {"sid": "A", "start": JAN08_START, "end_excl": None, "available_at": JAN08_START},
        {"sid": "A", "start": JAN08_START, "end_excl": None, "available_at": JAN09_START},
        {"sid": "B", "start": JAN07_START, "end_excl": JAN07_START, "available_at": JAN07_START},
        {
            "sid": "C",
            "start": "2025-01-05T00:00:00.000000Z",
            "end_excl": JAN06_START,
            "available_at": "2025-01-05T00:00:00.000000Z",
        },
        {"sid": "D", "start": JAN06_START, "end_excl": JAN10_START, "available_at": JAN06_START},
        {"sid": "E", "start": JAN09_START, "end_excl": JAN10_START, "available_at": JAN09_START},
    ]


def _membership_table():
    return Table(
        columns={
            "sid": "text",
            "start": {"type": "instant", "nullable": False},
            "end_excl": {"type": "instant", "nullable": True},
            "available_at": {"type": "instant", "nullable": False},
        },
        key=["sid", "start", "available_at"],
        rows=_membership_rows(),
        role="membership",
        clock={"event": "start", "known": "available_at"},
    )


def _publish_d1(tmp_path, *, version="2026.12-r1", bars_rows=None):
    return artifacts.publish(
        tmp_path / "published",
        kind="dataset",
        name="demo_d1",
        version=version,
        tables={"bars": _bars_table(bars_rows), "membership": _membership_table()},
        producer={
            "id": "synthetic",
            "version": "1.0",
            "recipe_sha256": "1" * 64,
            "source_sha256": "2" * 64,
        },
        quality={"policy": "synthetic", "status": "pass"},
        capabilities=["daily_close"],
        refresh="session_close+4h",
    )


@pytest.fixture
def d1(tmp_path):
    return _publish_d1(tmp_path)


def _publish_edges(tmp_path):
    rows = [
        {
            "sid": "e1",
            "event_at": FEB01_00,
            "known_at": FEB01_00,
            "count": 7,
            "ratio": 1.5,
            "raw": b"\x00\xff",
        },
        {"sid": "e2", "event_at": FEB01_00, "known_at": None, "count": 8, "ratio": 0.5, "raw": None},
        {
            "sid": "e3",
            "event_at": FEB01_00,
            "known_at": FEB02_00,
            "count": None,
            "ratio": None,
            "raw": b"abc",
        },
        {"sid": "e4", "event_at": FEB02_00, "known_at": FEB01_12, "count": 9, "ratio": 2.25, "raw": b""},
        {"sid": "e5", "event_at": FEB01_00, "known_at": FEB01_01, "count": 0, "ratio": 0.0, "raw": b""},
    ]
    table = Table(
        columns={
            "sid": "text",
            "event_at": "instant",
            "known_at": {"type": "instant", "nullable": True},
            "count": {"type": "int64", "nullable": True},
            "ratio": {"type": "float64", "nullable": True},
            "raw": {"type": "blob", "nullable": True},
        },
        key=["sid", "event_at"],
        rows=rows,
        role="event",
        clock={"event": "event_at", "known": "known_at"},
    )
    return artifacts.publish(
        tmp_path / "published_edges",
        kind="dataset",
        name="demo_edges",
        version="2026.12-r1",
        tables={"edges": table},
    )


def _publish_dups(tmp_path):
    rows = [
        {"sid": "X", "bar_end": MAR03_END, "available_at": MAR03_KN, "value": 1.0},
        {"sid": "X", "bar_end": MAR04_END, "available_at": MAR03_KN, "value": 2.0},
        {"sid": "Y", "bar_end": MAR03_END, "available_at": MAR04_KN, "value": 3.0},
    ]
    table = Table(
        columns={
            "sid": "text",
            "bar_end": "instant",
            "available_at": "instant",
            "value": {"type": "float64", "nullable": True},
        },
        key=["sid", "bar_end", "available_at"],
        rows=rows,
        role="dups",
        clock={"event": "bar_end", "known": "available_at"},
    )
    return artifacts.publish(
        tmp_path / "published_dups",
        kind="dataset",
        name="demo_dups",
        version="2026.12-r1",
        tables={"dups": table},
    )


def _args(**overrides):
    values = {
        "layer": "L2",
        "run": "r1",
        "fold": "f0",
        "purpose": "fit",
        "start": JAN07_START,
        "end_excl": JAN09_START,
        "as_of": JAN08_REV,
        "columns": ["sid", "bar_end", "available_at", "close", "volume"],
        "time_col": "bar_end",
        "key": ["sid", "bar_end"],
    }
    values.update(overrides)
    return values


def _expected_bar_rows():
    return [
        {"sid": "A", "bar_end": JAN07_END, "available_at": JAN07_KN, "close": 101.0, "volume": 1100},
        {"sid": "A", "bar_end": JAN07_END, "available_at": JAN08_REV, "close": 101.5, "volume": 1150},
        {"sid": "C", "bar_end": JAN07_END, "available_at": JAN07_KN, "close": 25.0, "volume": 250},
    ]


def _read(manifest_path, *, layer="L2", run="r1", fold="f0", purpose="fit"):
    return read_slice(manifest_path, layer=layer, run=run, fold=fold, purpose=purpose)


def _doc(manifest_path):
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def _assert_layout(manifest_path, *, layer, run, fold, purpose, dest=None):
    doc = _doc(manifest_path)
    assert manifest_path.name == "slice.json"
    if dest is not None:
        rel = manifest_path.resolve().relative_to(Path(dest).resolve()).parts
    else:
        rel = manifest_path.parts[-6:]
    assert rel[0:4] == (layer, run, fold, purpose), rel
    assert _is_sha(rel[4])
    assert rel[5] == "slice.json"
    assert isinstance(doc["role"], str) and doc["role"]
    return doc


def _parquet_path(manifest_path, doc=None):
    doc = _doc(manifest_path) if doc is None else doc
    assert len(doc["parts"]) == 1
    assert doc["parts"][0]["sha256"] == doc["file_sha256"]
    return manifest_path.parent / doc["parts"][0]["file"]


def test_materialize_half_open_window_as_of_and_visible_revisions(d1, tmp_path):
    dest = tmp_path / "work"
    manifest_path = materialize(d1, "bars", dest, **_args())
    assert isinstance(manifest_path, Path)
    dest_resolved = dest.resolve()
    doc = _assert_layout(
        manifest_path, layer="L2", run="r1", fold="f0", purpose="fit", dest=dest_resolved
    )
    assert manifest_path.is_file()

    for field in REQUIRED_MANIFEST_FIELDS:
        assert field in doc, field
    assert doc["layer"] == "L2"
    assert doc["run"] == "r1"
    assert doc["fold"] == "f0"
    assert doc["purpose"] == "fit"
    assert doc["columns"] == ["sid", "bar_end", "available_at", "close", "volume"]
    assert doc["key"] == ["sid", "bar_end"]
    assert doc["scope"] == {"start": JAN07_START, "end_excl": JAN09_START, "as_of": JAN08_REV}
    assert doc["start"] == JAN07_START
    assert doc["end_excl"] == JAN09_START
    assert doc["as_of"] == JAN08_REV
    assert not doc["warmup"]
    assert not doc["settlement"]
    assert doc["rows"] == 3
    for field in ("plan_digest", "schema_digest", "dependency_digest", "logical_digest", "file_sha256"):
        assert _is_sha(doc[field]), field
    parquet_path = _parquet_path(manifest_path, doc)
    assert parquet_path.is_file()
    assert sorted(p.name for p in manifest_path.parent.iterdir()) == sorted(
        ["slice.json", doc["parts"][0]["file"]]
    )

    release = artifacts.describe(d1)["release_sha256"]
    assert len(doc["source_refs"]) == 1
    ref = doc["source_refs"][0]
    assert ref["alias"] == "bars"
    assert ref["kind"] == "dataset"
    assert ref["name"] == "demo_d1"
    assert ref["version"] == "2026.12-r1"
    assert ref["release_sha256"] == release
    assert ref["tables"] == ["bars"]
    projection = ref["projection"]
    if isinstance(projection, dict):
        assert projection.get("bars") == ["sid", "bar_end", "available_at", "close", "volume"]
    else:
        assert projection == ["sid", "bar_end", "available_at", "close", "volume"]
    assert ref["scope"] == {"start": JAN07_START, "end_excl": JAN09_START, "as_of": JAN08_REV}
    assert "transform_sha256" in ref

    expected = _expected_bar_rows()
    rows = _read(manifest_path)
    assert rows == expected
    assert list(rows[0]) == ["sid", "bar_end", "available_at", "close", "volume"]

    # Independent SQL reconciliation against the published snapshot.
    with sqlite3.connect(f"file:{d1 / 'artifact.sqlite'}?mode=ro", uri=True) as con:
        sql_rows = con.execute(
            "SELECT sid,bar_end,available_at,close,volume FROM bars "
            "WHERE bar_end >= ? AND bar_end < ? AND available_at <= ? "
            "ORDER BY sid,bar_end,available_at",
            (JAN07_START, JAN09_START, JAN08_REV),
        ).fetchall()
    assert [tuple(row[col] for col in doc["columns"]) for row in rows] == sql_rows

    table = pq.read_table(parquet_path)
    assert [(f.name, str(f.type), f.nullable) for f in table.schema] == [
        ("sid", "string", False),
        ("bar_end", "string", False),
        ("available_at", "string", False),
        ("close", "double", True),
        ("volume", "int64", True),
    ]

    # Returned rows are fresh dicts on every read.
    rows[0]["close"] = -1.0
    assert _read(manifest_path) == expected


def test_materialize_default_key_and_later_as_of(d1, tmp_path):
    dest = tmp_path / "work"
    manifest_path = materialize(d1, "bars", dest, **_args(purpose="score", key=None))
    doc = _doc(manifest_path)
    assert doc["key"] == ["sid", "bar_end", "available_at"]
    assert doc["known_col"] == "available_at"
    assert doc["rows"] == 3
    assert _read(manifest_path, purpose="score") == _expected_bar_rows()

    later = materialize(
        d1,
        "bars",
        dest,
        **_args(purpose="settlement", key=None, as_of=JAN09_START),
    )
    later_doc = _assert_layout(
        later, layer="L2", run="r1", fold="f0", purpose="settlement", dest=dest.resolve()
    )
    assert later_doc["settlement"] and not later_doc["warmup"]
    assert later_doc["rows"] == 5
    later_rows = _read(later, purpose="settlement")
    assert [row["sid"] for row in later_rows] == ["A", "A", "A", "B", "C"]
    assert later_rows[3]["available_at"] == JAN08_LATE
    assert later_rows[3]["close"] == 51.0


def test_materialize_projection_keeps_hidden_key_and_known_filters(d1, tmp_path):
    dest = tmp_path / "work"
    columns = ["close", "bar_end", "sid"]
    manifest_path = materialize(d1, "bars", dest, **_args(purpose="warmup", columns=columns, key=None))
    doc = _doc(manifest_path)
    assert doc["columns"] == columns
    assert doc["key"] == ["sid", "bar_end", "available_at"]
    assert doc["warmup"] and not doc["settlement"]
    rows = _read(manifest_path, purpose="warmup")
    assert list(rows[0]) == columns
    assert rows == [
        {"close": 101.0, "bar_end": JAN07_END, "sid": "A"},
        {"close": 101.5, "bar_end": JAN07_END, "sid": "A"},
        {"close": 25.0, "bar_end": JAN07_END, "sid": "C"},
    ]


def test_materialize_interval_end_col_supports_membership_spanning_window(d1, tmp_path):
    dest = tmp_path / "work"
    membership_args = {
        "columns": ["sid", "start", "end_excl", "available_at"],
        "time_col": "start",
        "key": ["sid", "start", "available_at"],
    }
    manifest_path = materialize(
        d1,
        "membership",
        dest,
        **_args(interval_end_col="end_excl", **membership_args),
    )
    doc = _assert_layout(
        manifest_path, layer="L2", run="r1", fold="f0", purpose="fit", dest=dest.resolve()
    )
    assert doc["columns"] == ["sid", "start", "end_excl", "available_at"]
    assert doc["key"] == ["sid", "start", "available_at"]
    assert doc["rows"] == 3
    rows = _read(manifest_path)
    assert rows == [
        {"sid": "A", "start": DEC01, "end_excl": JAN08_START, "available_at": DEC01},
        {"sid": "A", "start": JAN08_START, "end_excl": None, "available_at": JAN08_START},
        {"sid": "D", "start": JAN06_START, "end_excl": JAN10_START, "available_at": JAN06_START},
    ]

    # Without interval_end_col the same window only keeps intervals starting inside it.
    point = materialize(
        d1,
        "membership",
        dest,
        **_args(purpose="score", **membership_args),
    )
    point_rows = _read(point, purpose="score")
    assert point_rows == [
        {"sid": "A", "start": JAN08_START, "end_excl": None, "available_at": JAN08_START},
        {"sid": "B", "start": JAN07_START, "end_excl": JAN07_START, "available_at": JAN07_START},
    ]


def test_materialize_empty_window_publishes_typed_empty_slice(d1, tmp_path):
    dest = tmp_path / "work"
    manifest_path = materialize(
        d1,
        "bars",
        dest,
        **_args(
            start="2030-01-01T00:00:00.000000Z",
            end_excl="2030-02-01T00:00:00.000000Z",
            as_of="2030-02-01T00:00:00.000000Z",
        ),
    )
    doc = _doc(manifest_path)
    assert doc["rows"] == 0
    assert _is_sha(doc["logical_digest"])
    table = pq.read_table(_parquet_path(manifest_path, doc))
    assert table.num_rows == 0
    assert table.schema.names == doc["columns"]
    assert _read(manifest_path) == []


def test_materialize_preserves_types_and_filters_null_known(tmp_path):
    edges = _publish_edges(tmp_path)
    dest = tmp_path / "work"
    columns = ["sid", "event_at", "known_at", "count", "ratio", "raw"]
    common = {
        "layer": "L3",
        "run": "r1",
        "fold": "f0",
        "purpose": "fit",
        "start": FEB01_00,
        "end_excl": FEB02_00,
        "as_of": FEB01_12,
        "columns": columns,
        "time_col": "event_at",
        "known_col": "known_at",
        "key": None,
    }
    manifest_path = materialize(edges, "edges", dest, **common)
    rows = _read(manifest_path, layer="L3", run="r1", fold="f0", purpose="fit")
    assert rows == [
        {
            "sid": "e1",
            "event_at": FEB01_00,
            "known_at": FEB01_00,
            "count": 7,
            "ratio": 1.5,
            "raw": b"\x00\xff",
        },
        {"sid": "e5", "event_at": FEB01_00, "known_at": FEB01_01, "count": 0, "ratio": 0.0, "raw": b""},
    ]
    assert type(rows[0]["count"]) is int
    assert type(rows[0]["ratio"]) is float
    assert type(rows[0]["raw"]) is bytes
    assert type(rows[0]["sid"]) is str

    later = materialize(edges, "edges", dest, **{**common, "purpose": "score", "as_of": FEB02_00})
    later_rows = _read(later, layer="L3", run="r1", fold="f0", purpose="score")
    assert later_rows == [
        {
            "sid": "e1",
            "event_at": FEB01_00,
            "known_at": FEB01_00,
            "count": 7,
            "ratio": 1.5,
            "raw": b"\x00\xff",
        },
        {
            "sid": "e3",
            "event_at": FEB01_00,
            "known_at": FEB02_00,
            "count": None,
            "ratio": None,
            "raw": b"abc",
        },
        {"sid": "e5", "event_at": FEB01_00, "known_at": FEB01_01, "count": 0, "ratio": 0.0, "raw": b""},
    ]


def test_materialize_logical_digest_is_stable_across_runs_and_batches(d1, tmp_path):
    first_path = materialize(d1, "bars", tmp_path / "single", **_args())
    other_path = materialize(d1, "bars", tmp_path / "other-fold", **_args(fold="f1"))

    first = _doc(first_path)
    other = _doc(other_path)
    assert first["rows"] == other["rows"] == 3
    assert first["logical_digest"] == other["logical_digest"]
    assert first["schema_digest"] == other["schema_digest"]
    assert _read(first_path) == _read(other_path, fold="f1") == _expected_bar_rows()

    batched_path = materialize(d1, "bars", tmp_path / "batched", **_args(batch_rows=2))
    batched = _doc(batched_path)
    assert len(batched["parts"]) == 2
    assert batched["rows"] == first["rows"]
    assert batched["logical_digest"] == first["logical_digest"]
    assert _read(batched_path) == _expected_bar_rows()


def test_materialize_idempotent_rerun_is_zero_write(d1, tmp_path):
    dest = tmp_path / "work"
    first = materialize(d1, "bars", dest, **_args())
    doc = _doc(first)
    parquet_path = _parquet_path(first, doc)
    before = {
        "manifest_bytes": first.read_bytes(),
        "parquet_bytes": parquet_path.read_bytes(),
        "manifest_stat": first.stat().st_mtime_ns,
        "parquet_stat": parquet_path.stat().st_mtime_ns,
    }

    second = materialize(d1, "bars", dest, **_args())
    assert second == first
    assert first.read_bytes() == before["manifest_bytes"]
    assert parquet_path.read_bytes() == before["parquet_bytes"]
    assert first.stat().st_mtime_ns == before["manifest_stat"]
    assert parquet_path.stat().st_mtime_ns == before["parquet_stat"]
    assert sorted(p.name for p in first.parent.iterdir()) == sorted(
        ["slice.json", doc["parts"][0]["file"]]
    )
    assert [p.name for p in first.parent.parent.iterdir()] == [first.parent.name]


def test_materialize_isolates_overlapping_plans_and_rejects_overlapping_parts(d1, tmp_path):
    dest = tmp_path / "work"
    first = materialize(d1, "bars", dest, **_args())
    doc = _doc(first)
    parquet_path = _parquet_path(first, doc)
    original_manifest = first.read_bytes()
    original_parquet = parquet_path.read_bytes()

    distinct_plans = [
        {"start": JAN08_START, "end_excl": JAN10_START},
        {"start": JAN09_START, "end_excl": JAN10_START},
        {"as_of": JAN09_START},
        {"columns": ["sid", "bar_end", "close"]},
    ]
    # The API returns a separate immutable manifest for each explicitly requested plan.
    for overrides in distinct_plans:
        other = materialize(d1, "bars", dest, **_args(**overrides))
        assert other.parent != first.parent
        assert _doc(other)["plan_digest"] != doc["plan_digest"]
        assert first.read_bytes() == original_manifest
        assert parquet_path.read_bytes() == original_parquet
        assert sorted(p.name for p in first.parent.iterdir()) == sorted(
            ["slice.json", doc["parts"][0]["file"]]
        )

    duplicate = materialize(d1, "bars", dest, **_args(batch_rows=1))
    parts = _doc(duplicate)
    parts["parts"][1] = parts["parts"][0]
    duplicate.write_text(json.dumps(parts))
    with pytest.raises(ValueError):
        _read(duplicate)
    assert _read(first) == _expected_bar_rows()

    other_fold = materialize(d1, "bars", dest, **_args(fold="f1"))
    _assert_layout(other_fold, layer="L2", run="r1", fold="f1", purpose="fit", dest=dest.resolve())
    assert _read(other_fold, fold="f1") == _expected_bar_rows()

    warmup = materialize(d1, "bars", dest, **_args(purpose="warmup"))
    warmup_doc = _doc(warmup)
    assert warmup_doc["warmup"] and not warmup_doc["settlement"]

    settlement = materialize(d1, "bars", dest, **_args(purpose="settlement"))
    settlement_doc = _doc(settlement)
    assert settlement_doc["settlement"] and not settlement_doc["warmup"]

    membership = materialize(
        d1,
        "membership",
        dest,
        **_args(
            columns=["sid", "start", "end_excl", "available_at"],
            time_col="start",
            key=None,
            interval_end_col="end_excl",
        ),
    )
    membership_doc = _assert_layout(
        membership, layer="L2", run="r1", fold="f0", purpose="fit", dest=dest.resolve()
    )
    assert membership_doc["columns"] == ["sid", "start", "end_excl", "available_at"]


def test_materialize_rejects_duplicate_logical_keys_without_publishing(tmp_path):
    dups = _publish_dups(tmp_path)
    dest = tmp_path / "work"
    common = {
        "layer": "L2",
        "run": "r1",
        "fold": "f0",
        "purpose": "fit",
        "start": MAR03_START,
        "end_excl": MAR05_START,
        "as_of": MAR05_START,
        "columns": ["sid", "bar_end", "available_at", "value"],
        "time_col": "bar_end",
        "key": ["sid"],
    }
    with pytest.raises(ValueError):
        materialize(dups, "dups", dest, **common)
    purpose_dir = dest / "L2" / "r1" / "f0" / "fit"
    if purpose_dir.exists():
        assert not list(purpose_dir.rglob("slice.json"))
        assert not any(p.name.startswith(".tmp") for p in purpose_dir.iterdir())

    filtered = materialize(dups, "dups", dest, **{**common, "start": MAR04_START})
    assert _read(filtered) == [
        {"sid": "X", "bar_end": MAR04_END, "available_at": MAR03_KN, "value": 2.0}
    ]

    default_key = materialize(dups, "dups", dest, **{**common, "purpose": "score", "key": None})
    assert _read(default_key, purpose="score") == [
        {"sid": "X", "bar_end": MAR03_END, "available_at": MAR03_KN, "value": 1.0},
        {"sid": "X", "bar_end": MAR04_END, "available_at": MAR03_KN, "value": 2.0},
        {"sid": "Y", "bar_end": MAR03_END, "available_at": MAR04_KN, "value": 3.0},
    ]


def test_materialize_rejects_undeclared_tables_columns_and_injection(d1, tmp_path):
    dest = tmp_path / "work"
    cases = [
        {"table": "input_ref"},
        {"table": "root_ref"},
        {"table": "bars; DROP TABLE bars"},
        {"table": "../bars"},
        {"columns": ["sid", "secret"]},
        {"columns": ["sid", "sid"]},
        {"columns": []},
        {"columns": "sid"},
        {"time_col": "close"},
        {"time_col": "missing"},
        {"known_col": "close"},
        {"known_col": "missing"},
        {"key": ["sid", "sid"]},
        {"key": ["sid", "missing"]},
        {"key": []},
        {"start": JAN09_START, "end_excl": JAN07_START},
        {"start": JAN07_START, "end_excl": JAN07_START},
        {"start": 123},
        {"as_of": None},
        {"interval_end_col": "close"},
        {"interval_end_col": "missing"},
        {"interval_end_col": "bar_end"},
        {"layer": "../L2"},
        {"run": "a/b"},
        {"fold": ""},
        {"purpose": ".."},
        {"expected_sha": "not-a-sha"},
    ]
    for case in cases:
        params = _args()
        table = "bars"
        overrides = dict(case)
        if "table" in overrides:
            table = overrides.pop("table")
        params.update(overrides)
        with pytest.raises(ValueError) as err:
            materialize(d1, table, dest, **params)
        assert str(err.value), case
        assert str(tmp_path) not in str(err.value)

    assert not dest.exists()
    assert len(artifacts.read_rows(d1, "bars")) == len(_bars_rows())
    assert not (tmp_path / "L2").exists()


def test_materialize_validates_malformed_source_metadata(monkeypatch, tmp_path):
    columns = [
        {"name": "sid", "type": "text", "nullable": False},
        {"name": "bar_end", "type": "instant", "nullable": False},
        {"name": "available_at", "type": "instant", "nullable": False},
    ]

    def source_doc(*, cols=None, key=("sid", "bar_end", "available_at"), release="a" * 64, tables=None):
        table = {
            "name": "bars",
            "key": list(key) if key is not None else None,
            "columns": list(columns if cols is None else cols),
        }
        return {
            "kind": "dataset",
            "name": "x",
            "version": "v1",
            "release_sha256": release,
            "content_sha256": "b" * 64,
            "tables": [table] if tables is None else tables,
        }

    cases = [
        ("none", None, "SOURCE_INVALID"),
        ("tables-not-list", {**source_doc(), "tables": "bars"}, "SOURCE_INVALID"),
        ("bad-release", source_doc(release="xyz"), "SOURCE_INVALID"),
        ("missing-key", source_doc(key=None), "SOURCE_INVALID"),
        ("empty-key", source_doc(key=()), "SOURCE_INVALID"),
        ("duplicate-columns", source_doc(cols=columns + [columns[0]]), "SOURCE_INVALID"),
        (
            "bad-column-type",
            source_doc(cols=columns + [{"name": "x", "type": "decimal", "nullable": True}]),
            "SOURCE_INVALID",
        ),
        (
            "missing-column-type",
            source_doc(cols=columns + [{"name": "x", "nullable": True}]),
            "SOURCE_INVALID",
        ),
        ("missing-table", source_doc(tables=[]), "INVALID_ARGUMENT"),
    ]
    for name, bad_doc, _expected_code in cases:
        monkeypatch.setattr(slices, "describe", lambda *a, _doc=bad_doc, **k: _doc)
        out = tmp_path / f"out-{name}"
        with pytest.raises(ValueError) as err:
            materialize(tmp_path / "no-such-source", "bars", out, **_args())
        assert str(err.value), name
        assert not out.exists()


def test_materialize_expected_sha_binds_source_release(d1, tmp_path):
    release = artifacts.describe(d1)["release_sha256"]
    manifest_path = materialize(d1, "bars", tmp_path / "ok", **_args(expected_sha=release))
    doc = _doc(manifest_path)
    assert doc["source_refs"][0]["release_sha256"] == release

    with pytest.raises(ValueError):
        materialize(d1, "bars", tmp_path / "bad-pin", **_args(expected_sha="0" * 64))
    assert not (tmp_path / "bad-pin").exists()

    copied = tmp_path / "tampered"
    shutil.copytree(d1, copied)
    manifest_file = copied / "manifest.json"
    # Release IDs use canonical JSON. Change content rather than whitespace.
    altered = _doc(manifest_file)
    altered["version"] = "2026.12-r9"
    manifest_file.write_text(json.dumps(altered), encoding="utf-8")
    with pytest.raises(ValueError):
        materialize(copied, "bars", tmp_path / "bad-source", **_args())
    assert not (tmp_path / "bad-source").exists()


def test_materialize_source_release_change_rejects_stale_pin_and_preserves_old_plan(tmp_path):
    v1 = _publish_d1(tmp_path, version="2026.12-r1")
    changed = _bars_rows()
    changed[3]["close"] = 999.0
    v2 = _publish_d1(tmp_path, version="2026.12-r2", bars_rows=changed)
    dest = tmp_path / "work"
    manifest_path = materialize(v1, "bars", dest, **_args())
    original_manifest = manifest_path.read_bytes()
    original_doc = json.loads(original_manifest.decode("utf-8"))
    original_parquet = _parquet_path(manifest_path, original_doc).read_bytes()

    with pytest.raises(ValueError):
        materialize(v2, "bars", dest, **_args(expected_sha=artifacts.describe(v1)["release_sha256"]))
    assert manifest_path.read_bytes() == original_manifest
    assert _parquet_path(manifest_path, original_doc).read_bytes() == original_parquet

    other = materialize(v2, "bars", dest, **_args())
    assert other.parent != manifest_path.parent
    assert manifest_path.read_bytes() == original_manifest
    assert _parquet_path(manifest_path, original_doc).read_bytes() == original_parquet
    doc_v1 = original_doc
    doc_v2 = _doc(other)
    assert doc_v1["schema_digest"] == doc_v2["schema_digest"]
    assert doc_v1["dependency_digest"] != doc_v2["dependency_digest"]
    assert doc_v1["logical_digest"] != doc_v2["logical_digest"]
    assert doc_v1["source_refs"][0]["version"] == "2026.12-r1"
    assert doc_v2["source_refs"][0]["version"] == "2026.12-r2"


def test_read_slice_enforces_layer_run_fold_purpose_authorization(d1, tmp_path):
    dest = tmp_path / "work"
    manifest_path = materialize(d1, "bars", dest, **_args())
    assert _read(manifest_path) == _expected_bar_rows()

    for override in (
        {"layer": "L3"},
        {"run": "r2"},
        {"fold": "f1"},
        {"purpose": "score"},
    ):
        with pytest.raises(ValueError) as err:
            _read(manifest_path, **override)
        assert str(err.value)
        assert "101.5" not in str(err.value)

    copy_dir = dest / "L2" / "r1" / "f1" / "fit" / manifest_path.parent.name
    shutil.copytree(manifest_path.parent, copy_dir)
    with pytest.raises(ValueError):
        _read(copy_dir / "slice.json", fold="f1")

    with pytest.raises(ValueError) as err:
        _read(tmp_path / "missing-slice.json")
    assert str(err.value)
    assert str(tmp_path) not in str(err.value)


def test_read_slice_rejects_missing_corrupt_or_tampered_slice(d1, tmp_path):
    base_dest = tmp_path / "base"
    base_manifest = materialize(d1, "bars", base_dest, **_args())
    relative_slice = base_manifest.parent.relative_to(base_dest)

    def fresh(name):
        target = tmp_path / name / relative_slice
        shutil.copytree(base_manifest.parent, target)
        manifest_path = target / "slice.json"
        return manifest_path, _doc(manifest_path)

    def parquet_for(manifest_path, doc):
        return _parquet_path(manifest_path, doc)

    def rewrite(path, doc):
        path.write_text(json.dumps(doc), encoding="utf-8")

    # Missing parquet block.
    m, doc = fresh("missing")
    parquet_for(m, doc).unlink()
    with pytest.raises(ValueError) as err:
        _read(m)
    assert str(err.value)
    assert str(tmp_path) not in str(err.value)

    # Extra bytes break the physical file digest.
    m, doc = fresh("corrupt-bytes")
    parquet = parquet_for(m, doc)
    parquet.write_bytes(parquet.read_bytes() + b"x")
    with pytest.raises(ValueError):
        _read(m)

    # Broken manifest JSON.
    m, _ = fresh("bad-json")
    m.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        _read(m)

    tamper_cases = [
        ("missing-field", lambda doc: doc.pop("schema_digest")),
        ("row-count", lambda doc: doc.update(rows=99)),
        ("logical-digest", lambda doc: doc.update(logical_digest="0" * 64)),
        ("plan-digest", lambda doc: doc.update(plan_digest="0" * 64)),
        ("dependency-digest", lambda doc: doc.update(dependency_digest="0" * 64)),
        ("schema-digest", lambda doc: doc.update(schema_digest="0" * 64)),
        (
            "scope-tamper",
            lambda doc: (
                doc.update(start=JAN06_START),
                doc["scope"].update(start=JAN06_START),
            ),
        ),
        ("file-sha-tamper", lambda doc: doc.update(file_sha256="0" * 64)),
        ("source-refs", lambda doc: doc.update(source_refs=[])),
        ("digest-format", lambda doc: doc.update(file_sha256="../outside.parquet")),
    ]
    if "protocol" in _doc(base_manifest):
        tamper_cases.append(("wrong-protocol", lambda doc: doc.update(protocol="factorlab.slice/999")))
    for name, mutate in tamper_cases:
        m, doc = fresh(f"tamper-{name}")
        mutate(doc)
        rewrite(m, doc)
        with pytest.raises(ValueError) as err:
            _read(m)
        assert str(err.value), name
        assert str(tmp_path) not in str(err.value)

    # A symlinked block pointing outside the slice directory is rejected.
    m, doc = fresh("symlink")
    parquet = parquet_for(m, doc)
    outside = tmp_path / "outside.parquet"
    shutil.copyfile(parquet, outside)
    parquet.unlink()
    parquet.symlink_to(outside)
    with pytest.raises(ValueError):
        _read(m)

    # An escaping file name is rejected if the manifest carries a file field.
    m, doc = fresh("file-outside")
    if "file" in doc["parts"][0]:
        outside = tmp_path / "outside2.parquet"
        shutil.copyfile(parquet_for(m, doc), outside)
        doc["parts"][0]["file"] = "../../../../outside2.parquet"
        rewrite(m, doc)
        with pytest.raises(ValueError):
            _read(m)
