"""L4 strategy S artifact tables and publication."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from ._util import canonical_json
from .decisions import Decision, StrategyCandidate
from .errors import StrategyError

SCHEMAS: dict[str, dict[str, object]] = {
    "strategy_version": {
        "columns": {
            "strategy_version": "text",
            "name": "text",
            "version": "text",
            "candidate_id": "text",
            "parent_id": "text",
            "hypothesis": "text",
            "rule": "text",
            "signal": "text",
            "params": "text",
            "implementation": "text",
            "seed": "int64",
            "config_sha256": "text",
            "selection_id": "text",
            "selection_through": "instant",
            "frozen_at": "instant",
            "independent_evaluated": "int64",
        },
        "key": ["strategy_version"],
        "role": "strategy_version",
        "grain": "metadata",
        "clock": None,
    },
    "decision": {
        "columns": {
            "decision_id": "text",
            "strategy_version": "text",
            "fold": "text",
            "purpose": "text",
            "at": "instant",
            "weights": "text",
            "reason": "text",
            "earliest_execution_at": "instant",
        },
        "key": ["decision_id"],
        "role": "decision",
        "grain": "event",
        "clock": {"event": "at", "known": "at"},
    },
    "trial": {
        "columns": {
            "trial_id": "text",
            "candidate_id": "text",
            "parent_id": "text",
            "hypothesis": "text",
            "rule": "text",
            "signal": "text",
            "params": "text",
            "implementation": "text",
            "seed": "int64",
            "input_digest": "text",
            "folds": "text",
            "status": "text",
            "reason": "text",
            "rank": "int64",
            "fit_through": "instant",
            "selection_through": "instant",
            "frozen_at": "instant",
            "decision_count": "int64",
            "replay_count": "int64",
        },
        "key": ["trial_id"],
        "role": "trial",
        "grain": "metadata",
        "clock": None,
    },
    "fold": {
        "columns": {
            "fold": "text",
            "purpose": "text",
            "start": "instant",
            "end_excl": "instant",
            "as_of": "instant",
            "row_counts": "text",
        },
        "key": ["fold", "purpose"],
        "role": "fold",
        "grain": "metadata",
        "clock": None,
    },
    "metric": {
        "columns": {
            "candidate_id": "text",
            "fold": "text",
            "purpose": "text",
            "name": "text",
            "value": "float64",
            "reason": "text",
            "replay_id": "text",
        },
        "key": ["candidate_id", "fold", "purpose", "name"],
        "role": "metric",
        "grain": "metadata",
        "clock": None,
    },
    "replay_ref": {
        "columns": {
            "replay_id": "text",
            "candidate_id": "text",
            "fold": "text",
            "purpose": "text",
            "request_id": "text",
            "request_sha256": "text",
            "report_sha256": "text",
            "status": "text",
            "error": "text",
            "report": "text",
            "release_sha256": "text",
        },
        "key": ["replay_id"],
        "role": "replay_ref",
        "grain": "metadata",
        "clock": None,
    },
    "selection": {
        "columns": {
            "selection_id": "text",
            "strategy_version": "text",
            "candidate_id": "text",
            "primary_metric": "text",
            "direction": "text",
            "metric_value": "float64",
            "trial_count": "int64",
            "failed_count": "int64",
            "stop_reason": "text",
            "selection_through": "instant",
            "frozen_at": "instant",
            "policy": "text",
            "ranking": "text",
            "independent_evaluated": "int64",
            "independent_folds": "text",
            "note": "text",
        },
        "key": ["selection_id"],
        "role": "selection",
        "grain": "metadata",
        "clock": None,
    },
}


def _normalise_rows(table: str, rows: Sequence[Mapping[str, object]]) -> list[dict]:
    columns = SCHEMAS[table]["columns"]
    assert isinstance(columns, Mapping)
    out: list[dict] = []
    for raw in rows:
        if not isinstance(raw, Mapping):
            raise StrategyError("ARTIFACT_SCHEMA", "table row must be a mapping", context={"table": table})
        extra = set(raw) - set(columns)
        if extra:
            raise StrategyError(
                "ARTIFACT_SCHEMA",
                "unknown column in strategy table row",
                context={"table": table, "column": sorted(extra)[0]},
            )
        out.append({column: raw.get(column) for column in columns})
    return out


def strategy_tables(
    *,
    strategy_version: str,
    name: str,
    version: str,
    winner: StrategyCandidate,
    config_sha256: str,
    selection: Mapping[str, object],
    trials: Sequence[Mapping[str, object]],
    folds: Sequence[Mapping[str, object]],
    decisions: Sequence[Decision],
    metrics: Sequence[Mapping[str, object]],
    replays: Sequence[Mapping[str, object]],
) -> dict[str, dict]:
    """Assemble the public S tables (strategy_version, decision, trial, fold, metric, replay_ref, selection)."""
    if not isinstance(winner, StrategyCandidate):
        raise StrategyError("ARTIFACT_SCHEMA", "winner candidate is required")
    selection_rows = _normalise_rows("selection", [selection])
    selection_row = selection_rows[0]
    decision_rows: list[Mapping[str, object]] = []
    for decision in decisions:
        if not isinstance(decision, Decision):
            raise StrategyError("ARTIFACT_SCHEMA", "decisions must be Decision values")
        decision_rows.append(
            {
                "decision_id": decision.decision_id,
                "strategy_version": strategy_version,
                "fold": decision.fold,
                "purpose": decision.purpose,
                "at": decision.at,
                "weights": canonical_json({sid: float(decision.weights[sid]) for sid in sorted(decision.weights)}),
                "reason": decision.reason,
                "earliest_execution_at": decision.earliest_execution_at,
            }
        )
    version_rows = [
        {
            "strategy_version": strategy_version,
            "name": name,
            "version": version,
            "candidate_id": winner.candidate_id,
            "parent_id": winner.parent_id,
            "hypothesis": winner.hypothesis,
            "rule": winner.rule,
            "signal": winner.signal,
            "params": canonical_json(dict(winner.params)),
            "implementation": winner.implementation,
            "seed": int(winner.seed),
            "config_sha256": config_sha256,
            "selection_id": selection_row.get("selection_id"),
            "selection_through": selection_row.get("selection_through"),
            "frozen_at": selection_row.get("frozen_at"),
            "independent_evaluated": selection_row.get("independent_evaluated"),
        }
    ]
    data = {
        "strategy_version": version_rows,
        "decision": decision_rows,
        "trial": list(trials),
        "fold": list(folds),
        "metric": list(metrics),
        "replay_ref": list(replays),
        "selection": selection_rows,
    }
    out: dict[str, dict] = {}
    for table, rows in data.items():
        spec = SCHEMAS[table]
        out[table] = {
            "columns": dict(spec["columns"]),
            "key": list(spec["key"]),
            "rows": _normalise_rows(table, rows),
            "role": spec["role"],
            "grain": spec["grain"],
            "clock": spec["clock"],
            "frequency": "event" if table == "decision" else "1d",
        }
    return out


def _artifacts(artifacts):
    if artifacts is not None:
        return artifacts
    from factorlab.io import artifacts as module

    return module


def publish_strategy(
    root: str | Path,
    *,
    name: str,
    version: str,
    tables: Mapping[str, Mapping[str, object]],
    inputs: Sequence[Mapping[str, object]],
    artifacts=None,
    producer: Mapping[str, object] | None = None,
    quality: Mapping[str, object] | None = None,
    capabilities: Sequence[str] = (),
) -> tuple[Path, dict]:
    """Publish frozen strategy tables as kind='strategy' and return path plus verified manifest."""
    art = _artifacts(artifacts)
    built = {}
    for table_name, spec in tables.items():
        if table_name not in SCHEMAS:
            raise StrategyError("ARTIFACT_SCHEMA", "unknown strategy table", context={"table": table_name})
        built[table_name] = art.Table(
            columns=spec["columns"],
            key=spec["key"],
            rows=spec["rows"],
            role=str(spec["role"]),
            grain=str(spec["grain"]),
            clock=spec["clock"],
            frequency=str(spec.get("frequency", "1d")),
        )
    producer_doc = producer or {"id": "factorlab.strategy", "version": "1.0"}
    caps = tuple(capabilities) or ("decisions", "targets", "replay_ref", "rsi_selection")
    path = art.publish(
        Path(root),
        kind="strategy",
        name=name,
        version=version,
        tables=built,
        inputs=list(inputs),
        producer=producer_doc,
        quality=quality or {"status": "pass"},
        capabilities=caps,
    )
    manifest = art.describe(path)
    return Path(path), manifest
