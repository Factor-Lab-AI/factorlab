"""Assemble L1 recipes, calibrated tables and audit tables into a P0 dataset."""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import timedelta
from pathlib import Path

from factorlab.io.artifacts import Table, publish

from .calibrate import calibrate_table, check_calibration
from .errors import ProductionError
from .fields import parse_instant
from .recipe import ColumnSpec, TableRecipe, load_recipe
from .sources import (
    SourceSnapshot, canonical_json, combined_source_sha256, read_source,
)


def _column_meta(spec: ColumnSpec) -> dict:
    meta: dict = {"type": spec.type, "nullable": spec.nullable}
    if spec.semantic is not None:
        meta["semantic"] = spec.semantic
    if spec.unit is not None:
        meta["unit"] = spec.unit
    if spec.basis is not None:
        meta["basis"] = spec.basis
    return meta


def _data_table(table: TableRecipe, rows: Iterable[dict], coverage: dict) -> Table:
    return Table(
        columns={spec.name: _column_meta(spec) for spec in table.columns},
        key=list(table.key),
        rows=rows,
        role=table.role,
        grain=table.grain,
        domain=dict(table.domain),
        frequency=table.frequency,
        clock={
            "event": table.clock.event,
            "known": table.clock.known,
            "rule": table.clock.rule,
        },
        coverage=dict(coverage),
    )


def _source_snapshot_table(recipe, snapshots: dict[str, SourceSnapshot]) -> Table:
    columns = {
        "source": {"type": "text", "nullable": False, "semantic": "source_name"},
        "priority": {"type": "int64", "nullable": True, "semantic": "source_priority"},
        "adapter": {"type": "text", "nullable": False, "semantic": "source_adapter"},
        "rows": {"type": "int64", "nullable": False, "semantic": "source_rows"},
        "fields": {"type": "text", "nullable": False, "semantic": "source_fields"},
        "sha256": {"type": "text", "nullable": False, "semantic": "source_sha256"},
    }
    rows = []
    for name in sorted(snapshots):
        snapshot = snapshots[name]
        declaration = recipe.sources.get(name)
        rows.append({
            "source": name,
            "priority": declaration.priority if declaration is not None else None,
            "adapter": snapshot.adapter,
            "rows": snapshot.row_count,
            "fields": canonical_json(sorted(snapshot.fields)),
            "sha256": snapshot.sha256,
        })
    return Table(
        columns=columns, key=["source"], rows=rows,
        role="provenance", grain="metadata", domain=dict(recipe.product.domain),
        frequency="static", clock=None, coverage={"rows": len(rows)},
    )


def _calibration_table(recipe, results) -> Table:
    columns = {
        "table_name": {"type": "text", "nullable": False, "semantic": "table_name"},
        "source": {"type": "text", "nullable": False, "semantic": "source_name"},
        "frequency": {"type": "text", "nullable": False, "semantic": "frequency"},
        "window_start": {"type": "instant", "nullable": False, "semantic": "start"},
        "window_end_excl": {"type": "instant", "nullable": False, "semantic": "end_excl"},
        "source_rows": {"type": "int64", "nullable": False},
        "out_of_window": {"type": "int64", "nullable": False},
        "in_window": {"type": "int64", "nullable": False},
        "expected": {"type": "int64", "nullable": False},
        "actual": {"type": "int64", "nullable": False},
        "missing": {"type": "int64", "nullable": False},
        "quarantined": {"type": "int64", "nullable": False},
        "status": {"type": "text", "nullable": False},
        "mapping": {"type": "text", "nullable": False},
        "rules": {"type": "text", "nullable": False},
    }
    rows = []
    for table, result in zip(recipe.tables, results):
        summary = result.summary
        if table.warmup_days:
            window_start = (
                parse_instant(recipe.product.start)
                - timedelta(days=table.warmup_days))
            window_start_text = window_start.isoformat(
                timespec="microseconds").replace("+00:00", "Z")
        else:
            window_start_text = recipe.product.start
        rules = canonical_json({
            "policy": recipe.product.quality_policy,
            "calibration": recipe.product.calibration,
            "warmup_days": table.warmup_days,
            "expected_sessions": list(table.expected_sessions) or None,
        })
        rows.append({
            "table_name": summary["table"],
            "source": summary["source"],
            "frequency": summary["frequency"],
            "window_start": window_start_text,
            "window_end_excl": recipe.product.end_excl,
            "source_rows": summary["source_rows"],
            "out_of_window": summary["out_of_window"],
            "in_window": summary["in_window"],
            "expected": summary["expected"],
            "actual": summary["actual"],
            "missing": summary["missing"],
            "quarantined": summary["quarantined"],
            "status": summary["status"],
            "mapping": canonical_json(table.mapping),
            "rules": rules,
        })
    return Table(
        columns=columns, key=["table_name"], rows=rows,
        role="calibration", grain="metadata", domain=dict(recipe.product.domain),
        frequency="static", clock=None, coverage={"rows": len(rows)},
    )


def _quality_issue_table(recipe, results) -> Table:
    columns = {
        "issue_seq": {"type": "int64", "nullable": False},
        "table_name": {"type": "text", "nullable": False},
        "row_index": {"type": "int64", "nullable": False},
        "reason": {"type": "text", "nullable": False},
        "field": {"type": "text", "nullable": False},
        "key": {"type": "text", "nullable": False},
        "value": {"type": "text", "nullable": True},
        "detail": {"type": "text", "nullable": True},
    }
    rows = []
    sequence = 0
    for result in results:
        for issue in result.issues:
            rows.append({
                "issue_seq": sequence,
                "table_name": issue["table_name"],
                "row_index": issue["row_index"],
                "reason": issue["reason"],
                "field": issue["field"],
                "key": issue["key"],
                "value": issue["value"],
                "detail": issue["detail"],
            })
            sequence += 1
    return Table(
        columns=columns, key=["table_name", "issue_seq"], rows=rows,
        role="quality", grain="metadata", domain=dict(recipe.product.domain),
        frequency="static", clock=None, coverage={"rows": len(rows)},
    )


def produce(root, recipe, sources) -> Path:
    """Produce and publish a versioned L1 dataset from a recipe and sources."""
    parsed = load_recipe(recipe)
    if not isinstance(sources, Mapping):
        raise ProductionError(
            "SOURCE_ERROR", "runtime sources must be a mapping of source name to data",
            field="sources")
    used: dict[str, SourceSnapshot] = {}
    for table in parsed.tables:
        if table.source not in sources:
            raise ProductionError(
                "SOURCE_MISSING", "recipe table references an absent runtime source",
                table=table.name, source=table.source)
        if table.source not in used:
            used[table.source] = read_source(table.source, sources[table.source])

    results = [
        calibrate_table(table, used[table.source], parsed.product)
        for table in parsed.tables
    ]
    return _publish_calibrated(root, parsed, used, results)


def _publish_calibrated(root, parsed, used, results, *, provenance=None, limits=None) -> Path:
    """Shared L1 policy, audit tables and immutable publication for calibrated adapters."""
    if [r.summary["table"] for r in results] != [t.name for t in parsed.tables]:
        raise ProductionError("CALIBRATION_TABLE_MISMATCH")
    check_calibration(results, parsed.product.calibration)

    tables: dict[str, Table] = {}
    for table, result in zip(parsed.tables, results):
        tables[table.name] = _data_table(table, result.rows, result.coverage)
    tables["source_snapshot"] = _source_snapshot_table(parsed, used)
    tables["calibration"] = _calibration_table(parsed, results)
    tables["quality_issue"] = _quality_issue_table(parsed, results)

    issue_counts = Counter()
    for result in results:
        for issue in result.issues:
            issue_counts[issue["reason"]] += 1
    quality = {
        "policy": parsed.product.quality_policy,
        "status": "pass",
        "tables": {
            result.summary["table"]: {
                "expected": result.summary["expected"],
                "valid": result.summary["actual"],
                "missing": result.summary["missing"],
                "quarantined": result.summary["quarantined"],
                "source_rows": result.summary["source_rows"],
                "in_window": result.summary["in_window"],
                "out_of_window": result.summary["out_of_window"],
            }
            for result in results
        },
        "issues": {reason: issue_counts[reason] for reason in sorted(issue_counts)},
    }
    if parsed.product.retention is not None:
        quality["retention"] = parsed.product.retention
    producer = {
        "id": parsed.product.producer["id"],
        "version": parsed.product.producer["version"],
        "recipe_sha256": parsed.sha256,
        "source_sha256": combined_source_sha256(used),
    }
    if provenance:
        producer.update(provenance)
    if limits:
        quality.update(status="warning", limits=limits)
    return publish(
        root,
        kind="dataset",
        name=parsed.product.name,
        version=parsed.product.version,
        tables=tables,
        inputs=(),
        producer=producer,
        quality=quality,
        capabilities=parsed.product.capabilities,
        refresh=parsed.product.refresh,
    )
