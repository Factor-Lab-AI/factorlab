"""Physical and logical integrity of projected, multi-part, point-in-time slices."""

from __future__ import annotations

import hashlib
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from factorlab.io.artifacts import Table, describe, publish
from factorlab.io.slices import SliceError, iter_slice, materialize, read_slice

SCOPE = {"layer": "L3", "run": "trial", "fold": "1", "purpose": "fit"}
A, B, C, D = (f"2026-01-0{i}T10:00:00.000000Z" for i in range(1, 5))


@pytest.fixture
def source(tmp_path):
    rows = [
        {"sid": "X", "event": A, "known": A, "value": 100.0, "count": 0, "token": b"\x00"},
        {"sid": "X", "event": A, "known": B, "value": None, "count": 2, "token": b"\xff"},
        {"sid": "X", "event": B, "known": B, "value": 101.0, "count": 7, "token": None},
        {"sid": "Y", "event": C, "known": None, "value": 102.0, "count": 9, "token": None},
    ]
    fields = {
        "sid": "text",
        "event": "text",
        "known": "text",
        "value": "float64",
        "count": "int64",
        "token": "blob",
    }
    return publish(
        tmp_path,
        kind="dataset",
        name="demo",
        version="v1",
        tables={
            "b": Table(
                fields, ["sid", "event", "count"], rows, clock={"event": "event", "known": "known"}
            )
        },
    )


def cut(source, **opts):
    config = dict(
        **SCOPE,
        start=A,
        end_excl=D,
        as_of=C,
        time_col="event",
        known_col="known",
        key=("sid", "event"),
        columns=["sid", "value", "count", "token"],
        batch_rows=1,
    )
    return materialize(source, "b", source.parent / "work", **{**config, **opts})


def test_metadata_revisions_hidden_keys_and_batch_equivalence(source):
    m1, m2 = cut(source), cut(source, batch_rows=8)
    one, two = [json.loads(m.read_text()) for m in (m1, m2)]
    assert len(one["parts"]) == 3 and len(two["parts"]) == 1
    assert one["rows"] == 3
    for name in ("plan_digest", "schema_digest", "logical_digest", "dependency_digest"):
        assert len(one[name]) == 64 and one[name] == two[name]
    assert one["source_refs"][0]["release_sha256"] == describe(source)["release_sha256"]
    assert one["source_refs"][0]["projection"] == {"b": ["sid", "value", "count", "token"]}
    assert one["scope"] == {"start": A, "end_excl": D, "as_of": C}
    assert one["key"] == ["sid", "event"]
    assert one["role"] == "b" and not one["warmup"] and not one["settlement"]
    actual = read_slice(m1, **SCOPE)
    assert actual == read_slice(m2, **SCOPE)
    assert [r["value"] for r in actual] == [100.0, None, 101.0]
    assert [r["token"] for r in actual] == [b"\x00", b"\xff", None]
    arrow = pq.ParquetFile(m1.parent / one["parts"][0]["file"]).schema_arrow
    assert arrow == pa.schema(
        [
            pa.field("sid", pa.string(), False),
            pa.field("value", pa.float64()),
            pa.field("count", pa.int64(), False),
            pa.field("token", pa.binary()),
        ]
    )


def test_duplicate_across_chunks_rejected_without_losing_other_plan(source):
    prior = cut(source)
    with pytest.raises(SliceError, match="DUPLICATE"):
        cut(source, key=["sid"], columns=["value"])
    assert len(read_slice(prior, **SCOPE)) == 3
    assert list((source.parent / "work").rglob("slice.json")) == [prior]
    assert read_slice(cut(source, key=["sid"], start=B, columns=["value"]), **SCOPE) == [
        {"value": 101.0}
    ]


def test_typed_empty_scope(source):
    p = cut(source, start=C, purpose="settlement")
    meta = json.loads(p.read_text())
    assert meta["schema"] and meta["settlement"]
    assert read_slice(p, **{**SCOPE, "purpose": "settlement"}) == []


def _reseal(path, doc):
    doc.pop("sha256")
    encoded = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    doc["sha256"] = hashlib.sha256(encoded).hexdigest()
    path.write_text(json.dumps(doc))


@pytest.mark.parametrize(
    "case", ["missing", "symlink", "overlap", "gap", "reordered", "schema", "logical", "typed"]
)
def test_read_rejects_tampered_chunk_set(source, case):
    path = cut(source)
    doc = json.loads(path.read_text())
    part = doc["parts"][0]
    data = path.parent / part["file"]
    if case == "missing":
        data.unlink()
    elif case == "symlink":
        outside = data.rename(path.parent.parent / "foreign.parquet")
        data.symlink_to(outside)
    elif case == "overlap":
        doc["parts"][1] = dict(part)
    elif case == "gap":
        doc["parts"].pop()
        doc["rows"] -= 1
    elif case == "reordered":
        doc["parts"].reverse()
    elif case == "schema":
        doc["schema_digest"] = "0" * 64
    elif case == "logical":
        doc["logical_digest"] = "f" * 64
    else:
        pq.write_table(
            pa.table({"sid": ["X"], "value": ["100"], "count": [0], "token": [b"\x00"]}), data
        )
        part["sha256"] = hashlib.sha256(data.read_bytes()).hexdigest()
        part["file"] = "0-" + part["sha256"] + ".parquet"
        data.rename(path.parent / part["file"])
    _reseal(path, doc)
    with pytest.raises(SliceError):
        list(iter_slice(path, **SCOPE))


@pytest.mark.parametrize(
    "opts",
    [
        {"key": []},
        {"key": ["sid", "sid"]},
        {"key": ["count", 42]},
        {"time_col": "known"},
        {"batch_rows": True},
        {"columns": "sid"},
        {"start": A[:10]},
        {"run": None},
    ],
)
def test_invalid_shape_fails_closed(source, opts):
    with pytest.raises(SliceError):
        cut(source, **opts)


def test_text_clock_normalized_before_sql_predicate(tmp_path):
    rows = [
        {"sid": "A", "t": "2026-01-01T08:00:00-04:00", "known": A},
        {"sid": "B", "t": A, "known": "2026-01-01T09:30:00-02:00"},
        {"sid": "C", "t": A, "known": "2026-01-01T11:00:00+01:00"},
    ]
    d = publish(
        tmp_path,
        kind="dataset",
        name="input",
        version="v1",
        tables={"b": Table({"t": "text", "sid": "text", "known": "text"}, ["sid"], rows)},
    )
    path = cut(d, time_col="t", as_of=A, key=["sid"], columns=["sid"])
    assert read_slice(path, **SCOPE) == [{"sid": "C"}]


def test_interval_correction_revoking_previous_open_membership(tmp_path):
    rows = [
        {"sid": "X", "event": A, "known": A, "stop": None},
        {"sid": "X", "event": A, "known": C, "stop": B},
        {"sid": "Y", "event": A, "known": A, "stop": B},
    ]
    fields = {"sid": "text", "event": "instant", "known": "instant", "stop": "instant"}
    d = publish(
        tmp_path,
        kind="dataset",
        name="pool",
        version="v1",
        tables={"b": Table(fields, ["sid", "event", "known"], rows)},
    )
    options = {"start": B, "interval_end_col": "stop", "columns": list(fields)}
    assert read_slice(cut(d, as_of=B, **options), **SCOPE) == rows[:1]
    # Dropping the second version would revive X after C. Y never intersected the window.
    assert read_slice(cut(d, as_of=C, **options), **SCOPE) == rows[:2]


def test_invalid_text_clock_does_not_publish(tmp_path):
    d = publish(
        tmp_path,
        kind="dataset",
        name="pool",
        version="v1",
        tables={
            "b": Table(
                {"sid": "text", "event": "text", "known": "text"},
                ["sid"],
                [{"sid": "X", "event": "invalid", "known": A}],
            )
        },
    )
    with pytest.raises(SliceError):
        cut(d, columns=["sid"])
    assert not list((d.parent / "work").rglob("slice.json"))


@pytest.mark.parametrize(
    "storage_key",
    [
        ["sid", "event", "revision_id"],
        ["sid", "event", "known", "revision_id"],
        ["sid", "known", "revision_id"],
    ],
)
def test_revision_sequence_does_not_hide_membership_correction(tmp_path, storage_key):
    rows = [
        {"sid": "X", "event": A, "known": A, "stop": None, "revision_id": 1},
        {"sid": "X", "event": A, "known": C, "stop": B, "revision_id": 2},
        {"sid": "Y", "event": A, "known": A, "stop": B, "revision_id": 1},
    ]
    fields = {
        "sid": "text",
        "event": "instant",
        "known": "instant",
        "stop": "instant",
        "revision_id": "int64",
    }
    d = publish(
        tmp_path,
        kind="dataset",
        name="members",
        version="v1",
        tables={"b": Table(fields, storage_key, rows)},
    )
    options = {"start": B, "interval_end_col": "stop", "columns": list(fields)}
    assert read_slice(cut(d, as_of=B, **options), **SCOPE) == rows[:1]
    assert read_slice(cut(d, as_of=C, **options), **SCOPE) == rows[:2]
    with pytest.raises(SliceError, match="INTERVAL_KEY"):
        cut(d, key=None, **options)
    with pytest.raises(SliceError, match="INTERVAL_KEY"):
        cut(d, key=["sid", "event", "stop"], **options)


def test_text_clocks_are_utc_in_order_projection_and_logical_digest(tmp_path):
    fields = {"sid": "text", "event": "text", "known": "text", "stop": "text"}
    utc_rows = [
        {"sid": "X", "event": A, "known": A, "stop": B},
        {"sid": "X", "event": "2026-01-01T15:00:00.000000Z", "known": B, "stop": None},
    ]
    offsets = [
        {
            "sid": "X",
            "event": "2026-01-01T10:00:00-05:00",
            "known": "2026-01-02T11:00:00+01:00",
            "stop": None,
        },
        {
            "sid": "X",
            "event": "2026-01-01T13:00:00+03:00",
            "known": "2026-01-01T05:00:00-05:00",
            "stop": "2026-01-02T05:00:00-05:00",
        },
    ]
    digests = []
    for tag, rows in [("utc", utc_rows), ("raw", offsets)]:
        d = publish(
            tmp_path,
            kind="dataset",
            name="clocks",
            version=tag,
            tables={"b": Table(fields, ["sid", "event", "known"], rows)},
        )
        path = cut(d, columns=list(fields), interval_end_col="stop")
        assert read_slice(path, **SCOPE) == utc_rows
        digests.append(json.loads(path.read_text())["logical_digest"])
    assert digests[0] == digests[1]


@pytest.mark.parametrize("missing", ["sid", "event", "known"])
def test_unsafe_projection_is_audit_only(source, missing):
    columns = ["sid", "event", "known", "value"]
    columns.remove(missing)
    path = cut(source, columns=columns)
    pin = path.parent.name
    assert len(read_slice(path, **SCOPE, consumer="audit", expected_digest=pin)) == 3
    with pytest.raises(SliceError, match="PROJECTION"):
        read_slice(path, **SCOPE, consumer="research", expected_digest=pin)
    with pytest.raises(SliceError, match="PROJECTION"):
        next(iter_slice(path, **SCOPE, consumer="research", expected_digest=pin))


def test_research_reader_requires_external_plan_identity(source):
    columns = ["sid", "event", "known", "value"]
    path = cut(source, columns=columns)
    pin = path.parent.name
    assert len(read_slice(path, **SCOPE, consumer="research", expected_digest=pin)) == 3
    with pytest.raises(SliceError, match="DIGEST"):
        read_slice(path, **SCOPE, consumer="research")
    with pytest.raises(SliceError, match="CONSUMER"):
        read_slice(path, **SCOPE, consumer="reseaarch", expected_digest=pin)
    for plan in [{"start": B}, {"as_of": A}, {"columns": columns + ["count"]}]:
        other = cut(source, **{"columns": columns, **plan})
        with pytest.raises(SliceError, match="DIGEST"):
            next(iter_slice(other, **SCOPE, consumer="research", expected_digest=pin))
        with pytest.raises(SliceError, match="DIGEST"):
            read_slice(other, **SCOPE, consumer="audit", expected_digest=pin)


def test_research_reader_rejects_replaced_version_and_role(tmp_path):
    rows = [{"sid": "X", "event": A, "known": A, "stop": B}]
    fields = {"sid": "text", "event": "instant", "known": "instant", "stop": "instant"}
    pin = None
    for role, version in [("membership", "v1"), ("membership", "v2"), ("settlement", "v3")]:
        d = publish(
            tmp_path,
            kind="dataset",
            name="pool",
            version=version,
            tables={"b": Table(fields, ["sid", "event", "known"], rows, role=role)},
        )
        manifest = cut(d, columns=list(fields), interval_end_col="stop")
        if pin is None:
            pin = manifest.parent.name
            assert read_slice(manifest, **SCOPE, consumer="research", expected_digest=pin) == rows
        else:
            with pytest.raises(SliceError, match="DIGEST"):
                read_slice(manifest, **SCOPE, consumer="research", expected_digest=pin)
        hidden = cut(d, columns=["sid", "event", "known"], interval_end_col="stop")
        with pytest.raises(SliceError, match="PROJECTION"):
            read_slice(hidden, **SCOPE, consumer="research", expected_digest=hidden.parent.name)


def test_standard_interval_infers_stable_key_even_when_storage_order_differs(tmp_path):
    rows = [
        {"sid": "X", "event": A, "known": A, "stop": None},
        {"sid": "X", "event": A, "known": C, "stop": B},
    ]
    fields = {"sid": "text", "event": "instant", "known": "instant", "stop": "instant"}
    storage_key = ["known", "sid", "event"]
    d = publish(
        tmp_path,
        kind="dataset",
        name="standard",
        version="v1",
        tables={"b": Table(fields, storage_key, rows)},
    )
    path = cut(d, start=B, columns=list(fields), interval_end_col="stop", key=None)
    manifest = json.loads(path.read_text())
    assert manifest["storage_key"] == storage_key
    assert manifest["key"] == ["sid", "event"]
    assert read_slice(path, **SCOPE, consumer="research", expected_digest=path.parent.name) == rows

    # A prior revision of the extraction algorithm allowed ambiguous interval defaults.
    def digest(obj):
        return hashlib.sha256(
            json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    manifest["extraction_revision"] = manifest["plan"]["extraction_revision"] = 2
    manifest["key"] = manifest["plan"]["key"] = storage_key
    manifest["plan_digest"] = digest({k: v for k, v in manifest["plan"].items() if k != "batch_rows"})
    _reseal(path, manifest)
    prior_name = digest(manifest["plan"])
    moved = path.parent.rename(path.parent.with_name(prior_name)) / path.name
    assert read_slice(moved, **SCOPE, consumer="audit", expected_digest=prior_name) == rows
    with pytest.raises(SliceError, match="PROJECTION"):
        read_slice(moved, **SCOPE, consumer="research", expected_digest=prior_name)
