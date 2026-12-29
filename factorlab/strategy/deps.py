"""D/F/M dependency version, schema, domain and point-in-time checks for L4."""
from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from ._util import format_instant, normalise_instant, parse_instant
from .errors import StrategyError

REQUIRED_COLUMNS: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "dataset": {"bars": ("sid", "bar_end", "available_at", "open", "close")},
    "factor": {"factor_value": ("sid", "signal_at", "available_at", "name", "value")},
    "model": {
        "prediction": (
            "sid",
            "signal_at",
            "available_at",
            "score",
            "fold",
            "fit_through",
            "selection_through",
            "is_oos",
        )
    },
}
OPTIONAL_COLUMNS: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "dataset": {
        "membership": ("sid", "start", "end_excl", "available_at"),
        "execution": ("sid", "bar_end", "available_at", "open_at", "open_available_at",
                      "execution_open", "open", "split_ratio"),
    },
}
DOMAIN_FIELDS = ("market", "id_space", "calendar", "timezone")
_SHA = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class BoundInputs:
    dataset: Path
    factor: Path | None
    model: Path | None
    manifests: Mapping[str, Mapping[str, object]]
    references: tuple[dict, ...]
    releases: Mapping[str, str]
    tables: Mapping[str, Mapping[str, Mapping[str, object]]]


@dataclass(frozen=True, slots=True)
class TimingAudit:
    accepted: tuple[dict, ...]
    excluded: tuple[dict, ...]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for row in self.excluded:
            reason = str(row.get("reason", ""))
            out[reason] = out.get(reason, 0) + 1
        return out


def _artifacts(artifacts):
    if artifacts is not None:
        return artifacts
    from factorlab.io import artifacts as module

    return module


def _table_columns(meta: Mapping[str, object]) -> tuple[str, ...]:
    columns = meta.get("columns") or ()
    return tuple(
        str(column["name"]) for column in columns if isinstance(column, Mapping) and "name" in column
    )


def _check_schema(role: str, tables: Mapping[str, Mapping[str, object]]) -> None:
    for table, required in REQUIRED_COLUMNS[role].items():
        meta = tables.get(table)
        if meta is None:
            raise StrategyError("ARTIFACT_SCHEMA", "required table missing", context={"role": role, "table": table})
        names = set(_table_columns(meta))
        for column in required:
            if column not in names:
                raise StrategyError(
                    "ARTIFACT_SCHEMA",
                    "required column missing",
                    context={"role": role, "table": table, "column": column},
                )
        clock = meta.get("clock")
        if clock is not None:
            if not isinstance(clock, Mapping) or set(("event", "known")) - set(clock):
                raise StrategyError("TIME_META", "clock needs event and known", context={"role": role, "table": table})
            for key in ("event", "known"):
                if clock.get(key) not in names:
                    raise StrategyError(
                        "TIME_META",
                        "clock column missing",
                        context={"role": role, "table": table, "field": key},
                    )
            if clock.get("known") != "available_at":
                raise StrategyError(
                    "TIME_META",
                    "known clock must be available_at",
                    context={"role": role, "table": table},
                )
    for table, required in OPTIONAL_COLUMNS.get(role, {}).items():
        meta = tables.get(table)
        if meta is None:
            continue
        names = set(_table_columns(meta))
        for column in required:
            if column not in names:
                raise StrategyError(
                    "ARTIFACT_SCHEMA",
                    "required column missing",
                    context={"role": role, "table": table, "column": column},
                )
        clock = meta.get("clock")
        if clock is not None:
            if not isinstance(clock, Mapping) or clock.get("known") != "available_at":
                raise StrategyError("TIME_META", "known clock must be available_at", context={"role": role, "table": table})


def _check_domain(role_tables: Mapping[str, Mapping[str, Mapping[str, object]]]) -> None:
    for field in DOMAIN_FIELDS:
        seen: list[tuple[str, str, str]] = []
        for role, tables in role_tables.items():
            for table, meta in tables.items():
                domain = meta.get("domain")
                if not isinstance(domain, Mapping):
                    continue
                value = domain.get(field)
                if value in (None, ""):
                    continue
                seen.append((role, table, str(value)))
        distinct = {value for _, _, value in seen}
        if len(distinct) > 1:
            raise StrategyError(
                "DOMAIN_MISMATCH",
                "inputs disagree on domain field",
                context={
                    "field": field,
                    "values": [{"role": role, "table": table, "value": value} for role, table, value in seen],
                },
            )


def _root_refs(manifest: Mapping[str, object], role: str) -> list[tuple[str, str, str, str]]:
    found: list[tuple[str, str, str, str]] = []
    kind = str(manifest.get("kind", ""))
    name = str(manifest.get("name", ""))
    release = manifest.get("release_sha256")
    if not isinstance(release, str) or not _SHA.fullmatch(release):
        raise StrategyError("ARTIFACT_VERSION", "invalid release sha", context={"role": role})
    found.append((kind, name, "", release))
    for source in manifest.get("roots") or ():
        if not isinstance(source, Mapping):
            raise StrategyError("ARTIFACT_VERSION", "invalid root reference", context={"role": role})
        if set(("kind", "name", "release_sha256")) - set(source):
            raise StrategyError("ARTIFACT_VERSION", "incomplete root reference", context={"role": role})
        src_release = source.get("release_sha256")
        if not isinstance(src_release, str) or not _SHA.fullmatch(src_release):
            raise StrategyError("ARTIFACT_VERSION", "invalid root sha", context={"role": role})
        found.append((str(source["kind"]), str(source["name"]), str(source.get("version", "")), src_release))
    return found


def bind_dependencies(
    dataset: str | Path,
    *,
    factor: str | Path | None = None,
    model: str | Path | None = None,
    artifacts=None,
) -> BoundInputs:
    """Describe D/F/M releases and reject kind, schema, domain or root-version conflicts."""
    art = _artifacts(artifacts)
    requested: list[tuple[str, Path]] = [("dataset", Path(dataset))]
    if factor is not None:
        requested.append(("factor", Path(factor)))
    if model is not None:
        requested.append(("model", Path(model)))

    manifests: dict[str, Mapping[str, object]] = {}
    references: list[dict] = []
    releases: dict[str, str] = {}
    tables: dict[str, Mapping[str, Mapping[str, object]]] = {}
    roots: dict[tuple[str, str], set[str]] = {}

    for role, path in requested:
        manifest = art.describe(path)
        if manifest.get("kind") != role:
            raise StrategyError(
                "ARTIFACT_KIND",
                "artifact kind mismatch",
                context={"role": role, "kind": manifest.get("kind"), "name": manifest.get("name")},
            )
        table_map: dict[str, Mapping[str, object]] = {}
        for meta in manifest.get("tables") or ():
            if isinstance(meta, Mapping) and meta.get("name"):
                table_map[str(meta["name"])] = meta
        _check_schema(role, table_map)
        for kind, name, _version, release in _root_refs(manifest, role):
            roots.setdefault((kind, name), set()).add(release)
        releases[role] = str(manifest["release_sha256"])
        manifests[role] = manifest
        tables[role] = table_map
        references.append(art.reference(path, role))

    for (kind, name), shas in sorted(roots.items()):
        if len(shas) > 1:
            raise StrategyError(
                "ROOT_CONFLICT",
                "same logical root has conflicting releases",
                context={"kind": kind, "name": name, "releases": sorted(shas)},
            )
    _check_domain(tables)
    return BoundInputs(
        dataset=requested[0][1],
        factor=requested[1][1] if len(requested) > 1 and requested[1][0] == "factor" else None,
        model=next((path for role, path in requested if role == "model"), None),
        manifests=manifests,
        references=tuple(references),
        releases=releases,
        tables=tables,
    )


def _row_get(row: Mapping[str, object], field: str, *, time: bool = False) -> object:
    if field not in row:
        raise StrategyError(
            "TIME_META" if time else "ARTIFACT_SCHEMA",
            "row is missing a required field",
            context={"field": field},
        )
    return row[field]


def _valid_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def check_prediction_timing(
    rows: Iterable[Mapping[str, object]],
    *,
    eval_start: str,
    require_oos: bool = True,
) -> TimingAudit:
    """Validate prediction timestamps and keep only visible, point-in-time OOS rows."""
    start = parse_instant(eval_start, field="eval_start")
    accepted: list[dict] = []
    excluded: list[dict] = []
    seen: set[tuple[object, str, str]] = set()
    total = 0

    for raw in rows:
        total += 1
        if not isinstance(raw, Mapping):
            raise StrategyError("ARTIFACT_SCHEMA", "row must be a mapping")
        row = dict(raw)
        sid = _row_get(row, "sid")
        if not isinstance(sid, str) or not sid:
            raise StrategyError("ARTIFACT_SCHEMA", "sid must be non-empty text", context={"field": "sid"})
        flag = _row_get(row, "is_oos")
        if type(flag) is not int or flag not in (0, 1):
            raise StrategyError(
                "INVALID_OOS_FLAG",
                "is_oos must be 0 or 1",
                context={"sid": sid, "value": str(flag)},
            )
        signal_dt = parse_instant(_row_get(row, "signal_at", time=True), field="signal_at")
        signal_at = format_instant(signal_dt)
        _available_dt = parse_instant(_row_get(row, "available_at", time=True), field="available_at")
        if flag != 1 and require_oos:
            excluded.append({"sid": sid, "signal_at": signal_at, "reason": "IN_SAMPLE"})
            continue
        fit_dt = parse_instant(_row_get(row, "fit_through", time=True), field="fit_through")
        selection_dt = parse_instant(_row_get(row, "selection_through", time=True), field="selection_through")
        if flag == 1 and fit_dt >= start:
            raise StrategyError(
                "NOT_OOS",
                "fit_through is not strictly before evaluation start",
                context={"sid": sid, "field": "fit_through"},
            )
        if flag == 1 and selection_dt >= start:
            raise StrategyError(
                "NOT_OOS",
                "selection_through is not strictly before evaluation start",
                context={"sid": sid, "field": "selection_through"},
            )
        fold = _row_get(row, "fold")
        if not isinstance(fold, str) or not fold:
            raise StrategyError("ARTIFACT_SCHEMA", "fold must be non-empty text", context={"sid": sid, "field": "fold"})
        model = row.get("model")
        key = (model, sid, signal_at)
        if key in seen:
            raise StrategyError(
                "KEY_AMBIGUOUS",
                "duplicate prediction key",
                context={"sid": sid, "signal_at": key[2]},
            )
        seen.add(key)
        score = row.get("score")
        if not _valid_number(score):
            excluded.append(
                {
                    "sid": sid,
                    "signal_at": key[2],
                    "reason": "MISSING_SCORE",
                }
            )
            continue
        accepted.append(row)

    if total and not accepted and any(item.get("reason") == "IN_SAMPLE" for item in excluded):
        raise StrategyError("NO_OOS_SIGNALS", "no out-of-sample prediction rows")
    return TimingAudit(accepted=tuple(accepted), excluded=tuple(excluded))


def check_factor_timing(rows: Iterable[Mapping[str, object]]) -> TimingAudit:
    """Validate factor row timestamps and logical revision keys."""
    accepted: list[dict] = []
    seen: set[tuple[str, str, str, str]] = set()
    for raw in rows:
        if not isinstance(raw, Mapping):
            raise StrategyError("ARTIFACT_SCHEMA", "row must be a mapping")
        row = dict(raw)
        sid = _row_get(row, "sid")
        name = _row_get(row, "name")
        if not isinstance(sid, str) or not sid or not isinstance(name, str) or not name:
            raise StrategyError("ARTIFACT_SCHEMA", "sid and name must be non-empty text")
        signal_at = normalise_instant(_row_get(row, "signal_at", time=True), field="signal_at")
        available_at = normalise_instant(_row_get(row, "available_at", time=True), field="available_at")
        key = (sid, name, signal_at, available_at)
        if key in seen:
            raise StrategyError(
                "KEY_AMBIGUOUS",
                "duplicate factor revision key",
                context={"sid": sid, "name": name, "signal_at": signal_at},
            )
        seen.add(key)
        accepted.append(row)
    return TimingAudit(accepted=tuple(accepted), excluded=())
