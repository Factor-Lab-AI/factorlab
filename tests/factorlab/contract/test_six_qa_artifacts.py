"""Independently check portable releases and frozen ancestry."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import shutil
import sqlite3

import pytest


AT = "2025-01-06T21:00:00.000000Z"


def _publish(root: Path, version: str = "r1", close: float = 100.0) -> Path:
    from factorlab.io.artifacts import Table, publish

    bars = Table(
        {"sid": "text", "bar_end": "instant", "available_at": "instant", "close": "float64"},
        ("sid", "bar_end", "available_at"),
        [{"sid": "A", "bar_end": AT, "available_at": AT, "close": close}],
        role="market_bar",
        domain={"market": "US", "id_space": "qa.sid.v1", "universe": "QA",
                "calendar": "XNYS", "timezone": "America/New_York"},
        clock={"event": "bar_end", "known": "available_at"},
    )
    return publish(root, kind="dataset", name="prices", version=version, tables={"bars": bars})


def test_two_file_copy_of_derived_release_reads_without_ancestors(tmp_path: Path) -> None:
    from factorlab.io.artifacts import Table, describe, open_db, publish, read_rows, reference

    root = tmp_path / "original"
    prices = _publish(root)
    prices_sha = describe(prices)["release_sha256"]
    values = Table({"sid": "text", "value": "float64"}, ("sid",), [{"sid": "A", "value": 0.1}])
    factor = publish(root, kind="factor", name="momentum", version="r1",
                     tables={"values_public": values}, inputs=[reference(prices, "prices")])
    expected_sha = describe(factor)["release_sha256"]
    detached = tmp_path / "moved"
    detached.mkdir()
    for filename in ("artifact.sqlite", "manifest.json"):
        shutil.copyfile(factor / filename, detached / filename)
    shutil.rmtree(root)

    desc = describe(detached, expected_sha=expected_sha)
    assert desc["file_sha256"] == sha256((detached / "artifact.sqlite").read_bytes()).hexdigest()
    assert desc["inputs"][0]["release_sha256"] == prices_sha
    assert read_rows(detached, "values_public") == [{"sid": "A", "value": 0.1}]
    db = open_db(detached)
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("CREATE TABLE qa_write_attempt (id INTEGER)")
    finally:
        db.close()


@pytest.mark.parametrize("filename", ["artifact.sqlite", "manifest.json"])
def test_tampered_release_rejected(tmp_path: Path, filename: str) -> None:
    from factorlab.io.artifacts import ArtifactError, describe, read_rows

    release = _publish(tmp_path)
    expected_sha = describe(release)["release_sha256"]
    target = release / filename
    original = target.read_bytes()
    if filename == "artifact.sqlite":
        target.write_bytes(original + b"qa-corruption")
    else:
        assert b'"prices"' in original
        target.write_bytes(original.replace(b'"prices"', b'"other!"', 1))
    with pytest.raises(ArtifactError):
        describe(release, expected_sha=expected_sha)
    with pytest.raises(ArtifactError):
        read_rows(release, "bars")


def test_conflicting_release_keeps_original_bytes(tmp_path: Path) -> None:
    from factorlab.io.artifacts import ArtifactError, describe, read_rows

    old = _publish(tmp_path)
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in old.iterdir()}
    assert _publish(tmp_path) == old
    with pytest.raises(ArtifactError):
        _publish(tmp_path, close=120.0)
    newer = _publish(tmp_path, version="r2", close=120.0)

    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in old.iterdir()} == before
    assert read_rows(old, "bars")[0]["close"] == 100.0
    assert read_rows(newer, "bars")[0]["close"] == 120.0
    assert describe(old)["release_sha256"] != describe(newer)["release_sha256"]


def test_pinned_sha_rejects_substitution_by_valid_version(tmp_path: Path) -> None:
    from factorlab.io.artifacts import ArtifactError, describe

    old = _publish(tmp_path)
    newer = _publish(tmp_path, version="r2", close=120.0)
    with pytest.raises(ArtifactError):
        describe(newer, expected_sha=describe(old)["release_sha256"])
