"""Independent synthetic checks for P2 multi-source slice visibility."""
from __future__ import annotations

import pytest

from factorlab.io.artifacts import ArtifactError, Table, publish, reference
from factorlab.io.slices import materialize, read_slice

T0 = "2025-01-06T00:00:00.000000Z"
T1 = "2025-01-07T00:00:00.000000Z"
T2 = "2025-01-08T00:00:00.000000Z"


def _table(known=T1, value=100):
    return Table(
        {"sid": "text", "at": "instant", "available_at": "instant", "value": "int64"},
        ("sid", "at", "available_at"),
        [dict(sid="A", at=T0, available_at=known, value=value)],
        clock={"event": "at", "known": "available_at"},
    )


def test_two_sources_keep_independent_visibility_under_future_perturbation(tmp_path):
    prices = publish(tmp_path, kind="dataset", name="prices", version="r1",
                     tables={"observations": _table()})

    def extract(source):
        identity = dict(layer="L2", run="qa", fold="first", purpose="score")
        manifest = materialize(source, "observations", tmp_path / "work", **identity,
                               start=T0, end_excl=T2, as_of=T1, columns=["sid", "at", "available_at", "value"],
                               time_col="at")
        rows = read_slice(manifest, **identity, consumer="research", expected_digest=manifest.parent.name)
        return [(row["sid"], row["value"]) for row in rows]

    assert extract(prices) == [("A", 100)]
    for version, value in [("r1", 40), ("r2", 999999)]:
        filings = publish(tmp_path, kind="dataset", name="filings", version=version,
                          tables={"observations": _table(T2, value)})
        assert extract(filings) == []
        assert extract(prices) == [("A", 100)]


def test_incompatible_roots_cannot_be_published_as_one_factor(tmp_path):
    refs = []
    for version, value in [("r1", 100), ("r2", 900)]:
        source = publish(tmp_path, kind="dataset", name="prices", version=version,
                         tables={"observations": _table(value=value)})
        refs.append(reference(source, version))
    with pytest.raises(ArtifactError, match="ROOT_CONFLICT"):
        publish(tmp_path, kind="factor", name="combined", version="r1",
                tables={"observations": _table()}, inputs=refs)
    assert not list(tmp_path.rglob("combined"))
