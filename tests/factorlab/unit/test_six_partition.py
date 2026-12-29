"""Contract examples for bounded extracts and quarantined manifests."""
from __future__ import annotations

import pytest
from factorlab.io.artifacts import Table, publish
from factorlab.io.slices import materialize, read_slice, SliceError

SCOPE = dict(layer="L2",run="r1",fold="f1",purpose="fit")
A, B, C, D = [f"2025-01-0{i}T00:00:00.000000Z" for i in range(1,5)]


@pytest.fixture
def product(tmp_path):
    rows = [dict(sid=x,start=start,end_excl=end,available_at=known,price=i)
            for i,(x,start,end,known) in enumerate([
                ("A",A,B,A), ("B",A,None,A), ("C",B,D,B), ("D",C,None,D), ("E",D,None,C)])]
    cols = {"sid":"text","start":"instant","end_excl":"instant","available_at":"instant","price":"int64"}
    return publish(tmp_path,name="pool",version="1",kind="dataset",
                   tables={"members":Table(cols,["sid","start","available_at"],rows,
                                           clock={"event":"start","known":"available_at"})})


def extract(product, **overrides):
    config = dict(**SCOPE,start=B,end_excl=D,as_of=C,time_col="start",columns=["sid","price"])
    return materialize(product,"members",product.parent/"slices",**{**config,**overrides})


def test_rolling_interval_and_context(product):
    path = extract(product,interval_end_col="end_excl",batch_rows=1)
    assert read_slice(path,**SCOPE) == [{"sid":"B","price":1},{"sid":"C","price":2}]
    assert len(list(path.parent.glob("*.parquet")))==2
    stamp = path.stat().st_mtime_ns
    assert extract(product,interval_end_col="end_excl",batch_rows=1).stat().st_mtime_ns==stamp
    for k in SCOPE:
        with pytest.raises(SliceError):
            read_slice(path,**{**SCOPE,k:"wrong"})
    day = extract(product)
    assert read_slice(day,**SCOPE) == [{"sid":"C","price":2}]


def test_scope_and_corruption(product):
    for invalid in [dict(columns=["secret"]),dict(start=D),dict(run="../x"),
                    dict(columns=[]),dict(known_col="price"),dict(expected_sha="0"*64)]:
        with pytest.raises(SliceError):
            extract(product,**invalid)
    path = extract(product)
    chunk, = path.parent.glob("*.parquet")
    chunk.write_bytes(b"bad")
    with pytest.raises(SliceError):
        read_slice(path,**SCOPE)
    with pytest.raises(SliceError):
        extract(product)
    path.write_text("{}")
    with pytest.raises(SliceError):
        read_slice(path,**SCOPE)
