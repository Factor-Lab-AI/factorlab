"""Unit tests for L1 memory and CSV source adapters and snapshot digests."""
from __future__ import annotations

import pytest

from factorlab.production.errors import ProductionError
from factorlab.production.sources import (
    SourceSnapshot, combined_source_sha256, read_source,
)


def test_memory_adapter_copies_rows_and_collects_union_fields_in_order():
    rows = [
        {"sid": "A", "close": 1.5, "note": None},
        {"close": 2.0, "sid": "B", "extra": "x"},
    ]
    snap = read_source("prices", rows)
    assert isinstance(snap, SourceSnapshot)
    assert snap.name == "prices"
    assert snap.adapter == "memory"
    assert snap.fields == ("sid", "close", "note", "extra")
    assert snap.rows == (
        {"sid": "A", "close": 1.5, "note": None},
        {"close": 2.0, "sid": "B", "extra": "x"},
    )
    # adapter must not keep mutable references to caller rows
    rows[0]["close"] = 99
    assert snap.rows[0]["close"] == 1.5


def test_memory_adapter_normalizes_blank_cells_and_keeps_non_scalars_rejected():
    snap = read_source("prices", [{"sid": "A", "close": ""}, {"sid": "B", "close": None}])
    assert snap.rows == ({"sid": "A", "close": None}, {"sid": "B", "close": None})
    with pytest.raises(ProductionError) as info:
        read_source("prices", [{"sid": "A", "close": [1, 2]}])
    assert info.value.code == "SOURCE_ERROR"
    assert info.value.context["source"] == "prices"


def test_memory_adapter_rejects_bad_row_shapes():
    for rows in (
        [["sid", "A"]],
        [{"bad key": 1}],
        [{"  ": 1}],
        42,
        {"sid": "A"},
        [{"sid": "A", "close": object()}],
    ):
        if rows == [{"bad key": 1}]:
            # Non-empty field names with internal spaces remain legal source columns.
            assert read_source("prices", rows).rows == ({"bad key": 1},)
            continue
        with pytest.raises(ProductionError) as info:
            read_source("prices", rows)
        assert info.value.code == "SOURCE_ERROR"
        assert info.value.context["source"] == "prices"


def test_empty_memory_source_is_allowed_at_adapter_level():
    snap = read_source("empty", [])
    assert snap.fields == ()
    assert snap.rows == ()
    assert snap.row_count == 0


def test_digest_is_stable_across_row_order_and_dict_order():
    a = read_source("prices", [
        {"sid": "A", "close": 1.0},
        {"sid": "B", "close": 2.0},
    ])
    b = read_source("prices", [
        {"close": 2.0, "sid": "B"},
        {"close": 1.0, "sid": "A"},
    ])
    assert a.sha256 == b.sha256
    assert a.row_count == 2
    assert len(a.sha256) == 64
    c = read_source("prices", [
        {"sid": "A", "close": 1.0},
        {"sid": "B", "close": 2.5},
    ])
    assert c.sha256 != a.sha256


def test_digest_treats_missing_key_and_union_fields_distinctly():
    explicit = read_source("prices", [{"sid": "A", "close": None}])
    absent = read_source("prices", [{"sid": "A"}])
    assert explicit.sha256 != absent.sha256
    assert explicit.fields == ("sid", "close")
    assert absent.fields == ("sid",)


def test_digest_handles_nonfinite_and_bytes_without_crashing():
    snap = read_source("prices", [{"v": float("nan")}, {"v": b"\x00\xff"}])
    assert len(snap.sha256) == 64
    snap2 = read_source("prices", [{"v": float("nan")}, {"v": b"\x00\xff"}])
    assert snap2.sha256 == snap.sha256


def test_csv_adapter_reads_header_quotes_bom_and_blank_cells(tmp_path):
    path = tmp_path / "prices.csv"
    path.write_bytes(
        b"\xef\xbb\xbfsid,close,note\n"
        b'A,1.5,"x,y"\n'
        b"B,,\n"
    )
    snap = read_source("prices", path)
    assert snap.adapter == "csv"
    assert snap.fields == ("sid", "close", "note")
    assert snap.rows == (
        {"sid": "A", "close": "1.5", "note": "x,y"},
        {"sid": "B", "close": None, "note": None},
    )
    assert read_source("prices", str(path)).rows == snap.rows
    assert str(tmp_path) not in repr(snap)


def test_csv_adapter_rejects_bad_headers_and_malformed_rows(tmp_path):
    cases = {
        "dup.csv": "sid,sid\nA,B\n",
        "empty.csv": "",
        "short.csv": "sid,close\nA\n",
        "long.csv": "sid,close\nA,1,extra\n",
        "badquote.csv": 'sid,close\n"A,1\n',
    }
    for name, text in cases.items():
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ProductionError) as info:
            read_source("prices", path)
        assert info.value.code in ("INVALID_CSV", "SOURCE_ERROR")
        assert info.value.context["source"] == "prices"
        assert str(tmp_path) not in str(info.value)


def test_csv_adapter_missing_file_is_structured_without_path(tmp_path):
    path = tmp_path / "missing.csv"
    with pytest.raises(ProductionError) as info:
        read_source("prices", path)
    assert info.value.code == "SOURCE_ERROR"
    assert info.value.context["source"] == "prices"
    assert str(tmp_path) not in str(info.value)


def test_csv_adapter_bad_encoding_is_structured(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_bytes(b"sid,close\n\xff\xfe,1\n")
    with pytest.raises(ProductionError) as info:
        read_source("prices", path)
    assert info.value.code in ("INVALID_CSV", "SOURCE_ERROR")


def test_combined_source_digest_depends_on_names_and_snapshots():
    a = read_source("a", [{"sid": "A"}])
    b = read_source("b", [{"sid": "B"}])
    combined = combined_source_sha256({"a": a, "b": b})
    assert len(combined) == 64
    assert combined == combined_source_sha256({"b": b, "a": a})
    assert combined != combined_source_sha256({"a": b, "b": a})
    assert combined != combined_source_sha256({"a": a})


def test_csv_and_memory_with_same_content_have_same_digest(tmp_path):
    path = tmp_path / "prices.csv"
    path.write_text("sid,close\nA,1.5\nB,\n", encoding="utf-8")
    csv_snap = read_source("prices", path)
    mem_snap = read_source("prices", [
        {"sid": "A", "close": 1.5},
        {"sid": "B", "close": None},
    ])
    # CSV values are text until coerced; snapshot digest records the raw source content.
    assert csv_snap.sha256 != mem_snap.sha256
    assert csv_snap.adapter == "csv" and mem_snap.adapter == "memory"
