"""L4 independent per-fold slice planning and materialization."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ._util import format_instant, parse_instant
from .deps import BoundInputs
from .errors import StrategyError

MIN_INSTANT = "0001-01-01T00:00:00.000000Z"


@dataclass(frozen=True, slots=True)
class FoldWindow:
    fold: str
    purpose: str
    start: str
    end_excl: str
    as_of: str | None = None
    lookback_start: str | None = None

    def normalised(self) -> tuple[str, str, str, str | None]:
        if not isinstance(self.fold, str) or not self.fold:
            raise StrategyError("FOLD_WINDOW", "fold must be non-empty text", context={"field": "fold"})
        if not isinstance(self.purpose, str) or not self.purpose:
            raise StrategyError("FOLD_WINDOW", "purpose must be non-empty text", context={"field": "purpose"})
        start = parse_instant(self.start, field="start", code="FOLD_WINDOW")
        end_excl = parse_instant(self.end_excl, field="end_excl", code="FOLD_WINDOW")
        if start >= end_excl:
            raise StrategyError("FOLD_WINDOW", "window must satisfy start < end_excl", context={"fold": self.fold})
        as_of_dt = end_excl if self.as_of is None else parse_instant(self.as_of, field="as_of", code="FOLD_WINDOW")
        if as_of_dt < start:
            raise StrategyError("FOLD_WINDOW", "as_of must not precede start", context={"fold": self.fold})
        lookback = None
        if self.lookback_start is not None:
            lookback = format_instant(parse_instant(self.lookback_start, field="lookback_start", code="FOLD_WINDOW"))
        return (format_instant(start), format_instant(end_excl), format_instant(as_of_dt), lookback)


@dataclass(frozen=True, slots=True)
class FoldSlices:
    fold: str
    purpose: str
    start: str
    end_excl: str
    as_of: str
    rows: Mapping[str, tuple[dict, ...]]
    columns: Mapping[str, tuple[str, ...]]
    manifests: Mapping[str, Path]


def _slices(slices):
    if slices is not None:
        return slices
    try:
        from factorlab.io import slices as module
    except ImportError as exc:
        raise StrategyError("SLICE_UNAVAILABLE", "slice component is not available") from exc
    return module


def _columns(meta: Mapping[str, object]) -> tuple[str, ...]:
    columns = meta.get("columns") or ()
    return tuple(str(c["name"]) for c in columns if isinstance(c, Mapping) and "name" in c)


def materialize_fold_slices(
    bound: BoundInputs,
    window: FoldWindow,
    *,
    dest: str | Path,
    run: str,
    layer: str = "strategy",
    slices=None,
) -> FoldSlices:
    """Materialize one L4 fold/purpose slice per required public table."""
    if not isinstance(bound, BoundInputs):
        raise StrategyError("ARTIFACT_SCHEMA", "bound inputs are required")
    if not isinstance(run, str) or not run:
        raise StrategyError("SLICE_ERROR", "run must be non-empty text")
    port = _slices(slices)
    if not callable(getattr(port, "materialize", None)) or not callable(getattr(port, "read_slice", None)):
        raise StrategyError("SLICE_UNAVAILABLE", "slice port requires materialize and read_slice")
    start, end_excl, as_of, lookback = window.normalised()

    plans: list[tuple[str, Path, str, str, str, str | None]] = [
        ("dataset", bound.dataset, "bars", "bar_end", start, None)
    ]
    dataset_tables = bound.tables["dataset"]
    if "execution" in dataset_tables:
        plans.append(("dataset", bound.dataset, "execution", "bar_end", start, None))
    if "membership" in dataset_tables:
        plans.append(("dataset", bound.dataset, "membership", "start", lookback or start, "end_excl"))
    if bound.factor is not None:
        plans.append(("factor", bound.factor, "factor_value", "signal_at", start, None))
    if bound.model is not None:
        plans.append(("model", bound.model, "prediction", "signal_at", start, None))

    rows: dict[str, tuple[dict, ...]] = {}
    columns: dict[str, tuple[str, ...]] = {}
    manifests: dict[str, Path] = {}
    for role, source, table, time_col, slice_start, interval_end_col in plans:
        names = _columns(bound.tables[role][table])
        try:
            manifest = port.materialize(
                source,
                table,
                Path(dest) / table,
                layer=layer,
                run=run,
                fold=window.fold,
                purpose=window.purpose,
                start=slice_start,
                end_excl=end_excl,
                as_of=as_of,
                columns=list(names),
                time_col=time_col,
                known_col="available_at",
                key=None,
                interval_end_col=interval_end_col,
                expected_sha=bound.releases[role],
            )
            pin = Path(manifest).parent.name
            data = port.read_slice(manifest, layer=layer, run=run, fold=window.fold, purpose=window.purpose,
                                   consumer="research", expected_digest=pin)
        except StrategyError:
            raise
        except Exception as exc:
            raise StrategyError(
                "SLICE_ERROR",
                "slice materialization failed",
                context={"table": table, "fold": window.fold, "purpose": window.purpose},
            ) from exc
        rows[table] = tuple(dict(row) for row in data)
        columns[table] = names
        manifests[table] = Path(manifest)
    return FoldSlices(
        fold=window.fold,
        purpose=window.purpose,
        start=start,
        end_excl=end_excl,
        as_of=as_of,
        rows=rows,
        columns=columns,
        manifests=manifests,
    )
