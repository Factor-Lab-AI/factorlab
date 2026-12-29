"""Adapters from L3 to the shared factorlab.io slice component."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path

from factorlab.io import slices

LAYER = "training"


def materialize_source(
    source: str | Path,
    table: str,
    work_dir: str | Path,
    *,
    run: str,
    fold: str,
    purpose: str,
    start: str,
    end_excl: str,
    as_of: str,
    columns: Sequence[str],
    time_col: str,
    known_col: str = "available_at",
    key: Sequence[str] | None = None,
    interval_end_col: str | None = None,
    expected_sha: str | None = None,
) -> Path:
    """Materialize one bound L3 slice manifest from a published source."""
    return slices.materialize(
        Path(source),
        table,
        Path(work_dir),
        layer=LAYER,
        run=run,
        fold=fold,
        purpose=purpose,
        start=start,
        end_excl=end_excl,
        as_of=as_of,
        columns=list(columns),
        time_col=time_col,
        known_col=known_col,
        key=key,
        interval_end_col=interval_end_col,
        expected_sha=expected_sha,
    )


def read_table(manifest: str | Path, *, run: str, fold: str, purpose: str, expected_digest: str) -> list[dict]:
    """Read a slice manifest back, verifying layer/run/fold/purpose identity."""
    return slices.read_slice(
        Path(manifest), layer=LAYER, run=run, fold=fold, purpose=purpose,
        consumer="research", expected_digest=expected_digest,
    )


def manifest_sha256(manifest: str | Path) -> str:
    """Digest the on-disk slice manifest bytes for artifact lineage."""
    path = Path(manifest)
    return hashlib.sha256(path.read_bytes()).hexdigest()
