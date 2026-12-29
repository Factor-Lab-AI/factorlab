"""L3 daily training pipeline: independent slices, frozen states and OOS predictions."""

from __future__ import annotations

import copy
import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from factorlab.io import artifacts
from factorlab.io.coverage import joint_coverage
from factorlab.io.session_grid import align_bars, daily_projection, session_specs

from . import slice_io
from .causal import format_instant, members_as_of, parse_instant
from .features import feature_values, parse_feature_tokens
from .labels import forward_label
from .metrics import market_fold_metrics, security_fold_metrics
from .plugins import (
    FrozenModel,
    ModelPlugin,
    model_plugins,
    model_state_json,
)
from .rsi import Candidate, CandidateResult, initial_state, run_rsi, select_candidate

LAYER = "training"
D1_BAR_COLUMNS = ("sid", "bar_end", "available_at", "open", "close", "volume")
D1_MEMBERSHIP_COLUMNS = ("sid", "start", "end_excl", "available_at")
F_VALUE_COLUMNS = ("sid", "signal_at", "available_at", "name", "value")
DOMAIN_KEYS = ("market", "id_space", "universe", "calendar", "timezone")
CANDIDATE_PLAN = (
    {
        "plugin": "linear_rank",
        "parent": None,
        "hypothesis": "Fold-frozen linear ridge model on standardized causal features ranks securities",
        "metric": "mean_rank_ic",
        "preprocessor": "fold_mean_impute+population_stdscale",
    },
    {
        "plugin": "market_timing",
        "parent": "trial_0",
        "hypothesis": "Equal-weight market feature aggregation with a second linear output plugin provides market timing",
        "metric": "market_ic",
        "preprocessor": "per_date_member_mean_then_fold_mean_impute+population_stdscale",
    },
)


@dataclass(frozen=True, slots=True)
class TrainingFold:
    fold: str
    fit_start: str
    fit_through: str
    selection_through: str
    score_start: str
    score_end_excl: str
    as_of: str


@dataclass(frozen=True, slots=True)
class _Fold:
    fold: str
    fit_start: str
    fit_through: str
    selection_through: str
    score_start: str
    score_end_excl: str
    as_of: str


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _next_instant(value: str) -> str:
    return format_instant(parse_instant(value) + timedelta(microseconds=1))


def _validate_domain(domain: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(domain, Mapping):
        raise ValueError("DOMAIN_REQUIRED")
    checked: dict[str, str] = {}
    for key in DOMAIN_KEYS:
        value = domain.get(key)
        if not isinstance(value, str) or not value:
            raise ValueError("DOMAIN_REQUIRED")
        checked[key] = value
    return checked


def _validate_folds(folds: Sequence[TrainingFold]) -> tuple[_Fold, ...]:
    if not folds:
        raise ValueError("EMPTY_FOLDS")
    seen: set[str] = set()
    normalized: list[_Fold] = []
    for spec in folds:
        if not isinstance(spec, TrainingFold):
            raise ValueError("INVALID_FOLD")
        if not spec.fold or spec.fold in seen:
            raise ValueError("DUPLICATE_FOLD")
        seen.add(spec.fold)
        try:
            fit_start = parse_instant(spec.fit_start)
            fit_through = parse_instant(spec.fit_through)
            selection_through = parse_instant(spec.selection_through)
            score_start = parse_instant(spec.score_start)
            score_end = parse_instant(spec.score_end_excl)
            as_of = parse_instant(spec.as_of)
        except ValueError:
            raise ValueError("INVALID_WINDOW") from None
        if not (fit_start < fit_through <= selection_through < score_start < score_end <= as_of):
            raise ValueError("INVALID_WINDOW")
        normalized.append(_Fold(
            fold=spec.fold,
            fit_start=format_instant(fit_start),
            fit_through=format_instant(fit_through),
            selection_through=format_instant(selection_through),
            score_start=format_instant(score_start),
            score_end_excl=format_instant(score_end),
            as_of=format_instant(as_of),
        ))
    return tuple(normalized)


def _require_input(
    doc: Mapping[str, Any],
    *,
    kind: str,
    tables: Mapping[str, Sequence[str]],
    domain: Mapping[str, str],
) -> None:
    if doc.get("kind") != kind:
        raise ValueError("INPUT_KIND")
    by_name = {table["name"]: table for table in doc.get("tables", [])}
    for table, required in tables.items():
        meta = by_name.get(table)
        if meta is None:
            raise ValueError(f"UNKNOWN_TABLE: {table}")
        names = {column["name"] for column in meta["columns"]}
        missing = set(required) - names
        if missing:
            raise ValueError(f"COLUMN_MISSING: {table}:{','.join(sorted(missing))}")
        clock = meta.get("clock")
        if clock and clock.get("known") != "available_at":
            raise ValueError("KNOWN_CLOCK_UNSUPPORTED")
        table_domain = meta.get("domain") or {}
        for key, expected in domain.items():
            if key in table_domain and table_domain[key] != expected:
                raise ValueError(f"DOMAIN_MISMATCH: {table}:{key}")


def _window_sessions(
    rows: Sequence[Mapping[str, Any]],
    start: str,
    end_excl: str,
    *,
    inclusive_end: bool = False,
) -> list[str]:
    lower = parse_instant(start)
    upper = parse_instant(end_excl)
    seen: dict[Any, str] = {}
    for row in rows:
        if "bar_end" not in row:
            raise ValueError("MISSING_FIELD")
        moment = parse_instant(row["bar_end"])
        within = lower <= moment <= upper if inclusive_end else lower <= moment < upper
        if within:
            seen.setdefault(moment, row["bar_end"])
    return [seen[moment] for moment in sorted(seen)]


def _plugin_implementation_sha256(plugin, params: Mapping[str, Any]) -> str:
    payload = {
        "plugin": plugin.name,
        "version": plugin.version,
        "output": plugin.output,
        "entity_kind": plugin.entity_kind,
        "target": plugin.target,
        "preprocessor": plugin.preprocessor,
        "state_format": plugin.state_format,
        "params": dict(params),
    }
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _metric_name_for(plugin: ModelPlugin) -> str:
    return "mean_rank_ic" if plugin.entity_kind == "security" else "market_ic"


def _check_fit_model(
    plugin: ModelPlugin,
    model: Any,
    *,
    tokens: Sequence[str],
    params: Mapping[str, Any],
    context: Mapping[str, Any],
) -> dict[str, Any]:
    if isinstance(model, FrozenModel):
        feature_names = tuple(model.feature_names)
        if feature_names != tuple(tokens):
            raise ValueError("INVALID_MODEL_STATE")
        model_params = dict(model.params)
        entity = model.entity
        state_format = model.state_format
    elif isinstance(model, Mapping):
        feature_names = tuple(tokens)
        model_params = dict(params)
        entity = context.get("market_entity") if plugin.entity_kind == "market" else None
        state_format = plugin.state_format
    else:
        raise ValueError("INVALID_MODEL_STATE")
    state_text = model_state_json(
        model,
        plugin=plugin,
        feature_names=feature_names,
        params=model_params,
        entity=entity,
    )
    return {
        "feature_names": feature_names,
        "params": model_params,
        "entity": entity,
        "state_format": state_format,
        "state_text": state_text,
        "state_sha256": hashlib.sha256(state_text.encode("utf-8")).hexdigest(),
    }


def _validate_predictions(
    plugin: ModelPlugin,
    raw_rows: object,
    *,
    signal_at: str,
    group_sids: set[str],
) -> list[dict[str, Any]]:
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes)):
        raise ValueError("INVALID_PREDICTION: rows")
    signal_dt = parse_instant(signal_at)
    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for row in raw_rows:
        if not isinstance(row, Mapping):
            raise ValueError("INVALID_PREDICTION: row")
        for field in ("sid", "signal_at", "score"):
            if field not in row:
                raise ValueError(f"INVALID_PREDICTION: missing {field}")
        sid = row["sid"]
        if not isinstance(sid, str) or not sid:
            raise ValueError("INVALID_PREDICTION: sid")
        if sid in seen:
            raise ValueError("INVALID_PREDICTION: duplicate key")
        seen.add(sid)
        if parse_instant(row["signal_at"]) != signal_dt:
            raise ValueError("INVALID_PREDICTION: signal_at")
        if plugin.entity_kind == "security" and sid not in group_sids:
            raise ValueError("INVALID_PREDICTION: sid")
        score = row["score"]
        if score is not None:
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                raise ValueError("INVALID_PREDICTION: score")
            number = float(score)
            if not math.isfinite(number):
                raise ValueError("INVALID_PREDICTION: score")
            score = number
        reason = row.get("reason", "")
        if not isinstance(reason, str):
            raise ValueError("INVALID_PREDICTION: reason")
        normalized.append({
            "sid": sid,
            "signal_at": signal_at,
            "score": score,
            "reason": reason,
        })
    if plugin.entity_kind == "market" and len(normalized) > 1:
        raise ValueError("INVALID_PREDICTION: market rows")
    return normalized


def _model_metric_rows(
    fold_id: str,
    output: str,
    entity_kind: str,
    result: Mapping[str, Any],
) -> list[dict[str, Any]]:
    known = result["known_at"]
    expected = int(result["expected"])
    signal_days = int(result["signal_days"])
    ic_days = int(result["ic_days"])
    prediction_valid = int(result["prediction_valid"])
    label_valid = int(result["label_valid"])
    paired = int(result["paired"])
    rows: list[dict[str, Any]] = []

    def add(name: str, value: float | None, n_obs: int, n_expected: int, reason: str) -> None:
        rows.append({
            "fold": fold_id,
            "output": output,
            "metric": name,
            "value": None if value is None else float(value),
            "n_obs": int(n_obs),
            "n_expected": int(n_expected),
            "reason": reason,
            "known_at": known,
        })

    if entity_kind == "security":
        primary = result["mean_rank_ic"]
        add("mean_rank_ic", primary, ic_days, signal_days, "OK" if primary is not None else "NO_IC_DAYS")
        add("rank_ic_std", result["rank_ic_std"], ic_days, signal_days,
            "OK" if result["rank_ic_std"] is not None else "NO_IC_DAYS")
    else:
        primary = result["market_ic"]
        add("market_ic", primary, ic_days, signal_days, "OK" if primary is not None else "NO_IC_DAYS")
    add("ic_days", float(ic_days), ic_days, signal_days, "OK")
    add("signal_days", float(signal_days), signal_days, signal_days, "OK")
    add("expected", float(expected), expected, expected, "OK")
    add("prediction_valid", float(prediction_valid), prediction_valid, expected, "OK")
    add("label_valid", float(label_valid), label_valid, expected, "OK")
    add("paired", float(paired), paired, expected, "OK")
    add("prediction_coverage", result["prediction_coverage"], prediction_valid,
        expected if entity_kind == "security" else signal_days,
        "OK" if result["prediction_coverage"] is not None else "NO_EXPECTED")
    add("pair_coverage", result["pair_coverage"], paired,
        expected if entity_kind == "security" else signal_days,
        "OK" if result["pair_coverage"] is not None else "NO_EXPECTED")
    return rows


def _extract_fold(
    d1: Path,
    f_path: Path | None,
    work_dir: Path,
    *,
    run_id: str,
    d1_sha: str,
    has_sessions: bool,
    f_sha: str | None,
    fold: _Fold,
    needs_f: bool,
) -> tuple[dict[str, list[dict]], list[dict]]:
    """Materialize and read all L3 slices for one fold."""
    specs: list[tuple[Path, str, str, str, str, str, str | None, Sequence[str], str]] = [
        (d1, "bars", "fit", fold.fit_start, _next_instant(fold.fit_through), "bar_end", None,
         D1_BAR_COLUMNS, d1_sha),
        (d1, "bars", "score", fold.score_start, _next_instant(fold.as_of), "bar_end", None,
         D1_BAR_COLUMNS, d1_sha),
        (d1, "membership", "fit", fold.fit_start, _next_instant(fold.fit_through), "start", "end_excl",
         D1_MEMBERSHIP_COLUMNS, d1_sha),
        (d1, "membership", "score", fold.score_start, _next_instant(fold.as_of), "start", "end_excl",
         D1_MEMBERSHIP_COLUMNS, d1_sha),
    ]
    if needs_f and f_path is not None and f_sha is not None:
        specs.extend([
            (f_path, "factor_value", "fit", fold.fit_start, _next_instant(fold.fit_through),
             "signal_at", None, F_VALUE_COLUMNS, f_sha),
            (f_path, "factor_value", "score", fold.score_start, fold.score_end_excl,
             "signal_at", None, F_VALUE_COLUMNS, f_sha),
        ])
    manifests: dict[tuple[str, str], tuple[Path, str]] = {}
    if has_sessions:
        specs = [*specs, *session_specs(specs)]
    for source, table, purpose, start, end_excl, time_col, interval_end_col, columns, pin in specs:
        manifest = slice_io.materialize_source(
            source,
            table,
            work_dir,
            run=run_id,
            fold=fold.fold,
            purpose=purpose,
            start=start,
            end_excl=end_excl,
            as_of=fold.as_of if purpose == "score" else fold.fit_through,
            columns=columns,
            time_col=time_col,
            known_col="available_at",
            interval_end_col=interval_end_col,
            expected_sha=pin,
        )
        manifests[(table, purpose)] = (manifest, manifest.parent.name)
    data: dict[str, list[dict]] = {
        "factor_value:fit": [],
        "factor_value:score": [],
    }
    slice_rows: list[dict] = []
    for (table, purpose), (manifest, plan_digest) in manifests.items():
        rows = slice_io.read_table(manifest, run=run_id, fold=fold.fold, purpose=purpose, expected_digest=plan_digest)
        slice_rows.append({
            "slice_id": f"{run_id}:{fold.fold}:{purpose}:{table}",
            "layer": LAYER,
            "run_id": run_id,
            "fold": fold.fold,
            "purpose": purpose,
            "table_name": table,
            "rows": len(rows),
            "manifest_sha256": slice_io.manifest_sha256(manifest),
        })
        data[f"{table}:{purpose}"] = rows
    if has_sessions:
        for purpose in ("fit", "score"):
            data[f"bars:{purpose}"] = align_bars(
                data[f"bars:{purpose}"], data[f"sessions:{purpose}"], data[f"membership:{purpose}"]
            )
    return data, slice_rows


def run_training(
    d1: str | Path,
    f_release: str | Path | None,
    *,
    registry: Mapping[str, ModelPlugin] | None = None,
    work_dir: str | Path,
    out_root: str | Path,
    name: str,
    version: str,
    domain: Mapping[str, str],
    folds: Sequence[TrainingFold],
    run_id: str,
    horizon: int = 1,
    budget: int = 2,
    seed: int = 0,
    features: Sequence[str] | None = None,
) -> Path:
    """Run the L3 daily training study and publish a model release."""
    if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon < 1:
        raise ValueError("INVALID_HORIZON")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
        raise ValueError("INVALID_BUDGET")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("INVALID_SEED")
    checked_domain = _validate_domain(domain)
    checked_folds = _validate_folds(folds)
    plugins = model_plugins(registry)
    if registry is None:
        candidate_plan = [dict(entry) for entry in CANDIDATE_PLAN]
    else:
        candidate_plan = [
            {
                "plugin": name,
                "parent": None,
                "hypothesis": plugin.description or plugin.name,
                "preprocessor": plugin.preprocessor,
                "metric": _metric_name_for(plugin),
            }
            for name, plugin in plugins.items()
        ]
    provided_tokens: tuple[str, ...] | None = None
    if features is not None:
        provided_tokens = parse_feature_tokens(features)
        if any(token.startswith("factor:") for token in provided_tokens) and f_release is None:
            raise ValueError("F_REQUIRED")
    elif f_release is None:
        raise ValueError("FEATURES_REQUIRED")
    needs_f = f_release is not None and (
        provided_tokens is None or any(token.startswith("factor:") for token in provided_tokens)
    )
    d1_path = Path(d1)
    f_path = Path(f_release) if f_release is not None else None
    work_path, out_path = Path(work_dir), Path(out_root)
    work_path.mkdir(parents=True, exist_ok=True)
    d1_doc = artifacts.describe(d1_path)
    projection = daily_projection(d1_doc, D1_BAR_COLUMNS, D1_MEMBERSHIP_COLUMNS)
    _require_input(
        d1_doc,
        kind="dataset",
        tables=projection,
        domain=checked_domain,
    )
    d1_sha = d1_doc["release_sha256"]
    f_doc = None
    f_sha: str | None = None
    tokens = provided_tokens
    if needs_f:
        assert f_path is not None
        f_doc = artifacts.describe(f_path)
        _require_input(
            f_doc,
            kind="factor",
            tables={"factor_value": F_VALUE_COLUMNS},
            domain=checked_domain,
        )
        f_sha = f_doc["release_sha256"]
        if tokens is None and any(t["name"] == "factor_def" for t in f_doc["tables"]):
            names = sorted({
                row["name"] for row in artifacts.read_rows(
                    f_path, "factor_def", columns=["name"], expected_sha=f_sha
                )
            })
            if names:
                tokens = parse_feature_tokens([f"factor:{factor_name}" for factor_name in names])

    fold_data: dict[str, dict[str, list[dict]]] = {}
    slice_rows: list[dict] = []
    for fold in checked_folds:
        data, refs = _extract_fold(
            d1_path, f_path, work_path,
            has_sessions="sessions" in projection,
            run_id=run_id, d1_sha=d1_sha, f_sha=f_sha, fold=fold, needs_f=needs_f,
        )
        fold_data[fold.fold] = data
        slice_rows.extend(refs)
    if tokens is None:
        names = sorted({
            row["name"]
            for fold in checked_folds
            for row in fold_data[fold.fold]["factor_value:fit"]
            if row.get("name")
        })
        if not names:
            raise ValueError("FEATURES_REQUIRED")
        tokens = parse_feature_tokens([f"factor:{factor_name}" for factor_name in names])

    coverage_rows = []
    def measure(fold_name, stage, expected, available):
        inputs = {token: [(r["sid"],r["signal_at"]) for r in available
                          if r["features"][token] is not None] for token in tokens}
        detail = joint_coverage(expected,inputs)
        if stage == "fit":
            for token, info in detail["sources"].items():
                if not info["valid"]:
                    raise ValueError(f"FEATURE_UNAVAILABLE: {token}")
        coverage_rows.append({"fold":fold_name,"stage":stage,"expected":detail["expected"],
                              "valid":detail["valid"],"details":_canonical(detail)})

    fit_samples_by_fold: dict[str, list[dict]] = {}
    labels_fit_by_fold: dict[str, list[dict]] = {}
    labels_score_by_fold: dict[str, list[dict]] = {}
    expected_by_fold: dict[str, list[tuple[str, str]]] = {}
    scoring_rows_by_fold: dict[str, list[dict]] = {}
    for fold in checked_folds:
        data = fold_data[fold.fold]
        fit_signals = _window_sessions(
            data.get("sessions:fit", data["bars:fit"]), fold.fit_start, fold.fit_through, inclusive_end=True
        )
        fit_samples: list[dict] = []
        fit_labels: list[dict] = []
        fit_features = []
        for signal in fit_signals:
            for sid in sorted(members_as_of(data["membership:fit"], signal)):
                outcome = forward_label(
                    sid, signal, data["bars:fit"], data["membership:fit"],
                    horizon=horizon, known_as_of=fold.fit_through,
                    sessions=data.get("sessions:fit"),
                )
                known_ok = (
                    outcome.label_known_at is not None
                    and parse_instant(outcome.label_known_at) <= parse_instant(fold.fit_through)
                )
                usable = int(outcome.value is not None and known_ok)
                fit_labels.append({
                    "fold": fold.fold,
                    "stage": "fit",
                    "sid": sid,
                    "signal_at": signal,
                    "entry_at": outcome.entry_at,
                    "exit_at": outcome.exit_at,
                    "label_known_at": outcome.label_known_at,
                    "value": outcome.value,
                    "reason": outcome.reason,
                    "usable": usable,
                })
                features_map = feature_values(
                    tokens, sid=sid, signal_at=signal,
                    factor_rows=data["factor_value:fit"], bar_rows=data["bars:fit"],
                )
                fit_features.append(dict(sid=sid, signal_at=signal, features=features_map))
                if usable:
                    fit_samples.append({
                        "sid": sid,
                        "signal_at": signal,
                        "features": features_map,
                        "label": outcome.value,
                    })
        if not fit_samples:
            raise ValueError("EMPTY_TRAIN_SAMPLES")
        measure(fold.fold,"fit",[(r["sid"],r["signal_at"]) for r in fit_labels],fit_features)
        fit_samples_by_fold[fold.fold] = fit_samples
        labels_fit_by_fold[fold.fold] = fit_labels

        score_signals = _window_sessions(
            data.get("sessions:score", data["bars:score"]), fold.score_start, fold.score_end_excl
        )
        if not score_signals:
            raise ValueError("EMPTY_SCORE_WINDOW")
        expected: list[tuple[str, str]] = []
        scoring_rows: list[dict] = []
        score_labels: list[dict] = []
        for signal in score_signals:
            for sid in sorted(members_as_of(data["membership:score"], signal)):
                expected.append((sid, signal))
                features_map = feature_values(
                    tokens, sid=sid, signal_at=signal,
                    factor_rows=data["factor_value:score"], bar_rows=data["bars:score"],
                )
                scoring_rows.append({"sid": sid, "signal_at": signal, "features": features_map})
                outcome = forward_label(
                    sid, signal, data["bars:score"], data["membership:score"],
                    horizon=horizon, known_as_of=fold.as_of,
                    sessions=data.get("sessions:score"),
                )
                known_ok = (
                    outcome.label_known_at is not None
                    and parse_instant(outcome.label_known_at) <= parse_instant(fold.as_of)
                )
                usable = int(outcome.value is not None and known_ok)
                score_labels.append({
                    "fold": fold.fold,
                    "stage": "score",
                    "sid": sid,
                    "signal_at": signal,
                    "entry_at": outcome.entry_at,
                    "exit_at": outcome.exit_at,
                    "label_known_at": outcome.label_known_at,
                    "value": outcome.value,
                    "reason": outcome.reason,
                    "usable": usable,
                })
        expected_by_fold[fold.fold] = expected
        measure(fold.fold,"score",expected,scoring_rows)
        scoring_rows_by_fold[fold.fold] = scoring_rows
        labels_score_by_fold[fold.fold] = score_labels

    context = {"market_entity": checked_domain["universe"]}
    cache: dict[tuple[str, str, str], tuple[Any, ...]] = {}
    scoring_groups: dict[str, dict[str, list[dict]]] = {}
    for fold in checked_folds:
        grouped: dict[str, list[dict]] = {}
        for row in scoring_rows_by_fold[fold.fold]:
            grouped.setdefault(row["signal_at"], []).append(row)
        scoring_groups[fold.fold] = grouped

    def _evaluate_fold(plugin_name: str, params: Mapping[str, Any], fold_id: str):
        key = (plugin_name, _canonical(dict(params)), fold_id)
        if key in cache:
            return cache[key]
        if plugin_name not in plugins:
            raise ValueError("UNKNOWN_PLUGIN")
        plugin = plugins[plugin_name]
        fit_samples = [
            {
                "sid": sample["sid"],
                "signal_at": sample["signal_at"],
                "features": dict(sample["features"]),
                "label": sample["label"],
            }
            for sample in fit_samples_by_fold[fold_id]
        ]
        model = plugin.fit(fit_samples, tokens, dict(params), dict(context))
        meta = _check_fit_model(
            plugin, model, tokens=tokens, params=params, context=context
        )
        predictions: list[dict[str, Any]] = []
        for signal in sorted(scoring_groups[fold_id], key=parse_instant):
            group = scoring_groups[fold_id][signal]
            input_rows = [
                {
                    "sid": row["sid"],
                    "signal_at": row["signal_at"],
                    "features": dict(row["features"]),
                }
                for row in group
            ]
            predict_model = (
                model if isinstance(model, FrozenModel) else copy.deepcopy(model)
            )
            produced = plugin.predict(predict_model, input_rows)
            predictions.extend(_validate_predictions(
                plugin,
                produced,
                signal_at=signal,
                group_sids={row["sid"] for row in input_rows},
            ))
        if plugin.entity_kind == "security":
            result = security_fold_metrics(
                predictions, labels_score_by_fold[fold_id],
                expected_keys=expected_by_fold[fold_id],
            )
        else:
            result = market_fold_metrics(
                predictions, labels_score_by_fold[fold_id],
                expected_keys=expected_by_fold[fold_id],
            )
        metric_rows = _model_metric_rows(fold_id, plugin.output, plugin.entity_kind, result)
        value = (model, predictions, result, metric_rows, meta)
        cache[key] = value
        return value

    input_tokens = [f"d1:{d1_sha}"]
    if needs_f and f_sha is not None:
        input_tokens.append(f"f:{f_sha}")

    def proposer(used: int, history: list[dict[str, Any]]) -> Candidate | None:
        if used >= len(candidate_plan):
            return None
        entry = candidate_plan[used]
        plugin = plugins[entry["plugin"]]
        params = dict(plugin.default_params)
        history_ids = {row["candidate"]["candidate_id"] for row in history}
        parent = entry["parent"]
        if parent is not None and parent not in history_ids:
            parent = None
        return Candidate(
            candidate_id=f"trial_{used}",
            parent=parent,
            hypothesis=entry["hypothesis"],
            params=params,
            plugin=plugin.name,
            plugin_version=plugin.version,
            implementation_sha256=_plugin_implementation_sha256(plugin, params),
            seed=seed,
            inputs=tuple(input_tokens),
        )

    def evaluator(candidate: Candidate, history: list[dict[str, Any]]) -> CandidateResult:
        rows: list[dict[str, Any]] = []
        for fold in checked_folds:
            _, _, _, metric_rows, _ = _evaluate_fold(candidate.plugin, candidate.params, fold.fold)
            rows.extend(metric_rows)
        return CandidateResult(candidate_id=candidate.candidate_id, metrics=tuple(rows))

    def selector(round_index: int, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        summary: dict[str, dict[str, Any]] = {}
        outputs: dict[str, list[str]] = {}
        for row in history:
            cid = row["candidate"]["candidate_id"]
            plugin = plugins.get(row["candidate"]["plugin"])
            output = plugin.output if plugin is not None else "unknown"
            metric_name = (
                _metric_name_for(plugin)
                if plugin is not None
                else ("mean_rank_ic" if output == "security_score" else "market_ic")
            )
            metrics = [
                metric for metric in row["metrics"]
                if metric.get("metric") == metric_name and metric.get("value") is not None
            ]
            mean = sum(float(metric["value"]) for metric in metrics) / len(metrics) if metrics else None
            known = [metric.get("known_at") for metric in metrics if metric.get("known_at")]
            summary[cid] = {
                "output": output,
                "parent": row["candidate"].get("parent") or "",
                "metric_name": metric_name,
                "mean": mean,
                "through": max(known) if known else None,
                "failed": bool(row.get("failure")),
            }
            outputs.setdefault(output, []).append(cid)
        rows: list[dict[str, Any]] = []
        for output in sorted(outputs):
            cids = outputs[output]
            best_id: str | None = None
            best_mean: float | None = None
            for cid in cids:
                info = summary[cid]
                if info["failed"] or info["mean"] is None:
                    continue
                if best_mean is None or info["mean"] > best_mean:
                    best_id, best_mean = cid, info["mean"]
            for cid in cids:
                info = summary[cid]
                selected = int(cid == best_id and not info["failed"])
                if selected:
                    reason = "SELECTED_BEST"
                elif info["failed"]:
                    reason = "FAILED"
                elif info["mean"] is None:
                    reason = "NO_METRIC"
                else:
                    reason = "NO_IMPROVEMENT"
                rows.append({
                    "candidate_id": cid,
                    "parent": info["parent"],
                    "selected": selected,
                    "reason": reason,
                    "metric_name": info["metric_name"],
                    "metric_value": info["mean"],
                    "selection_through": info["through"] if info["mean"] is not None else None,
                    "output": output,
                })
        return rows

    state_dir = work_path / LAYER / run_id
    state_dir.mkdir(parents=True, exist_ok=True)
    state_path = state_dir / "rsi_state.json"
    candidate_declarations = []
    for entry in candidate_plan:
        plugin = plugins[entry["plugin"]]
        params = dict(plugin.default_params)
        candidate_declarations.append({
            "plugin": plugin.name,
            "version": plugin.version,
            "output": plugin.output,
            "entity_kind": plugin.entity_kind,
            "target": plugin.target,
            "preprocessor": entry["preprocessor"],
            "state_format": plugin.state_format,
            "params": params,
            "parent": entry.get("parent"),
            "hypothesis": entry["hypothesis"],
            "implementation_sha256": _plugin_implementation_sha256(plugin, params),
        })
    binding = _canonical({
        "sources": [d1_sha, f_sha],
        "domain": checked_domain,
        "horizon": horizon,
        "folds": [asdict(f) for f in checked_folds],
        "candidates": candidate_declarations,
        "features": tokens,
    })
    binding_sha = hashlib.sha256(binding.encode("utf-8")).hexdigest()
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if (
            state.get("run_id") != run_id
            or state.get("binding_sha256") != binding_sha
            or state.get("budget") != budget
            or state.get("seed") != seed
        ):
            raise ValueError("RSI_STATE_MISMATCH")
    else:
        state = initial_state(run_id=run_id, budget=budget, seed=seed)
        state["binding_sha256"] = binding_sha
    state = run_rsi(
        state,
        proposer=proposer,
        evaluator=evaluator,
        selector=selector,
        state_path=state_path,
    )

    history = state["history"]
    successful = [entry for entry in history if not entry.get("failure")]
    if not successful:
        raise ValueError("NO_SUCCESSFUL_CANDIDATES")
    trial_outputs: dict[tuple[str, str], tuple[Any, list[dict], dict[str, Any]]] = {}
    for entry in successful:
        candidate = entry["candidate"]
        cid = candidate["candidate_id"]
        for fold in checked_folds:
            model, predictions, _, _, meta = _evaluate_fold(
                candidate["plugin"], candidate["params"], fold.fold
            )
            trial_outputs[(cid, fold.fold)] = (model, predictions, meta)

    artifact_metric_rows: list[dict[str, Any]] = []
    selection_metrics_input: list[dict[str, Any]] = []
    for entry in history:
        candidate = entry["candidate"]
        cid = candidate["candidate_id"]
        plugin = plugins.get(candidate["plugin"])
        output = plugin.output if plugin is not None else "unknown"
        for metric in entry.get("metrics", []):
            value = metric.get("value")
            value = None if value is None else float(value)
            known_at = metric.get("known_at") or None
            metric_output = metric.get("output") or output
            artifact_metric_rows.append({
                "trial": cid,
                "fold": metric["fold"],
                "output": metric_output,
                "metric": metric["metric"],
                "value": value,
                "n_obs": int(metric.get("n_obs", 0)),
                "n_expected": int(metric.get("n_expected", 0)),
                "reason": metric.get("reason") or "",
                "known_at": known_at,
            })
            selection_metrics_input.append({
                "trial": cid,
                "fold": metric["fold"],
                "output": metric_output,
                "metric": metric["metric"],
                "value": value,
                "known_at": known_at,
            })

    selection_candidates = [
        {
            "trial_id": entry["candidate"]["candidate_id"],
            "output": plugins[entry["candidate"]["plugin"]].output,
            "metric_name": _metric_name_for(plugins[entry["candidate"]["plugin"]]),
        }
        for entry in successful
    ]
    output_metric_names = {
        candidate["output"]: candidate["metric_name"]
        for candidate in selection_candidates
    }
    fold_selection: dict[tuple[str, str], str] = {}
    fold_selection_rows: list[dict[str, Any]] = []
    for fold in checked_folds:
        for output in sorted({candidate["output"] for candidate in selection_candidates}):
            track = [
                {"trial_id": candidate["trial_id"], "output": candidate["output"]}
                for candidate in selection_candidates
                if candidate["output"] == output
            ]
            metric_name = output_metric_names[output]
            chosen = select_candidate(
                selection_metrics_input,
                candidates=track,
                output=output,
                metric_name=metric_name,
                selection_through=fold.selection_through,
                default=track[0]["trial_id"],
            )
            fold_selection[(fold.fold, output)] = chosen["trial_id"]
            fold_selection_rows.append({
                "stage": "fold",
                "fold": fold.fold,
                "round": 0,
                "output": output,
                "candidate_id": chosen["trial_id"],
                "parent": "",
                "selected": 1,
                "reason": chosen["reason"],
                "metric_name": chosen["metric_name"],
                "metric_value": chosen["metric_value"],
                "selection_through": chosen["observed_through"],
            })

    prediction_rows: list[dict[str, Any]] = []
    state_rows: list[dict[str, Any]] = []
    binding_rows: list[dict[str, Any]] = []
    preprocessor_by_plugin = {
        entry["plugin"]: entry["preprocessor"] for entry in candidate_plan
    }
    for entry in successful:
        candidate = entry["candidate"]
        cid = candidate["candidate_id"]
        plugin = plugins[candidate["plugin"]]
        preprocessor = preprocessor_by_plugin[plugin.name]
        for fold in checked_folds:
            model, predictions, meta = trial_outputs[(cid, fold.fold)]
            selected = int(fold_selection.get((fold.fold, plugin.output)) == cid)
            for row in predictions:
                score = row.get("score")
                score = None if score is None else float(score)
                prediction_rows.append({
                    "trial": cid,
                    "model": plugin.name,
                    "model_version": plugin.version,
                    "output": plugin.output,
                    "entity_kind": plugin.entity_kind,
                    "state_sha256": meta["state_sha256"],
                    "sid": row["sid"],
                    "signal_at": row["signal_at"],
                    "available_at": row["signal_at"],
                    "score": score,
                    "fold": fold.fold,
                    "fit_through": fold.fit_through,
                    "selection_through": fold.selection_through,
                    "is_oos": 1,
                    "selected": selected,
                    "reason": row.get("reason") or "",
                })
            feature_names = list(meta["feature_names"])
            state_rows.append({
                "state_id": f"{cid}:{fold.fold}",
                "trial": cid,
                "fold": fold.fold,
                "plugin": plugin.name,
                "plugin_version": plugin.version,
                "output": plugin.output,
                "state_format": meta["state_format"],
                "state_sha256": meta["state_sha256"],
                "state_json": meta["state_text"],
                "feature_names": _canonical(feature_names),
                "fit_through": fold.fit_through,
                "selection_through": fold.selection_through,
                "n_train": len(fit_samples_by_fold[fold.fold]),
                "n_features": len(feature_names),
            })
            binding_rows.append({
                "binding_id": f"{cid}:{fold.fold}",
                "trial": cid,
                "fold": fold.fold,
                "plugin": plugin.name,
                "plugin_version": plugin.version,
                "output": plugin.output,
                "entity_kind": plugin.entity_kind,
                "target": plugin.target,
                "feature_names": _canonical(list(tokens)),
                "preprocessor": preprocessor,
                "params": _canonical(dict(meta["params"])),
                "fit_through": fold.fit_through,
                "selection_through": fold.selection_through,
                "n_train": len(fit_samples_by_fold[fold.fold]),
                "market_entity": meta["entity"] or "",
            })

    last_round = max((row.get("round", -1) for row in state["selection"]), default=-1)
    selected_trials = {
        row["candidate_id"]
        for row in state["selection"]
        if row.get("round") == last_round and row.get("selected") == 1
    }
    trial_rows: list[dict[str, Any]] = []
    for entry in history:
        candidate = entry["candidate"]
        cid = candidate["candidate_id"]
        failed = bool(entry.get("failure"))
        plugin = plugins.get(candidate["plugin"])
        trial_rows.append({
            "trial_id": cid,
            "round": int(entry["round"]),
            "parent": candidate.get("parent") or "",
            "hypothesis": candidate["hypothesis"],
            "plugin": candidate["plugin"],
            "plugin_version": candidate["plugin_version"],
            "output": plugin.output if plugin is not None else "",
            "params": _canonical(candidate["params"]),
            "implementation_sha256": candidate["implementation_sha256"],
            "seed": int(candidate["seed"]),
            "inputs": _canonical(candidate["inputs"]),
            "status": "failed" if failed else "completed",
            "failure": entry.get("failure") or "",
            "elimination_reason": entry.get("elimination_reason") or ("FAILED" if failed else ""),
            "selected": int(cid in selected_trials),
        })

    selection_rows: list[dict[str, Any]] = []
    for index, row in enumerate(state["selection"]):
        through = row.get("selection_through")
        selection_rows.append({
            "selection_id": f"rsi:{int(row.get('round', 0)):03d}:{row.get('output') or 'unknown'}:{row['candidate_id']}:{index}",
            "stage": "rsi",
            "round": int(row.get("round", 0)),
            "fold": "",
            "output": row.get("output") or "",
            "candidate_id": row["candidate_id"],
            "parent": row.get("parent") or "",
            "selected": int(bool(row.get("selected"))),
            "reason": row.get("reason") or "",
            "metric_name": row.get("metric_name") or "",
            "metric_value": None if row.get("metric_value") is None else float(row["metric_value"]),
            "selection_through": through if through else None,
        })
    for row in fold_selection_rows:
        selection_rows.append({
            "selection_id": f"fold:{row['fold']}:{row['output']}",
            "stage": row["stage"],
            "round": row["round"],
            "fold": row["fold"],
            "output": row["output"],
            "candidate_id": row["candidate_id"],
            "parent": row["parent"],
            "selected": row["selected"],
            "reason": row["reason"],
            "metric_name": row["metric_name"],
            "metric_value": row["metric_value"],
            "selection_through": row["selection_through"],
        })

    label_rows: list[dict[str, Any]] = []
    for fold in checked_folds:
        label_rows.extend(labels_fit_by_fold[fold.fold])
        label_rows.extend(labels_score_by_fold[fold.fold])
    fold_rows = [
        {
            "fold": fold.fold,
            "fit_start": fold.fit_start,
            "fit_through": fold.fit_through,
            "selection_through": fold.selection_through,
            "score_start": fold.score_start,
            "score_end_excl": fold.score_end_excl,
            "as_of": fold.as_of,
        }
        for fold in checked_folds
    ]
    label_spec_rows = [{
        "name": "forward_open",
        "version": "1.0",
        "horizon": horizon,
        "entry_rule": "next_session_open_after_signal",
        "exit_rule": "entry_plus_h_sessions_open",
        "adjustment": "none_in_d1_bars",
        "maturity_rule": "label_known_at <= fit_through_for_fit_or_as_of_for_score",
    }]
    config = {
        "name": name,
        "version": version,
        "domain": checked_domain,
        "run_id": run_id,
        "horizon": horizon,
        "budget": budget,
        "seed": seed,
        "folds": fold_rows,
        "features": list(tokens),
        "market_entity": checked_domain["universe"],
        "candidates": candidate_declarations,
    }
    config_json = _canonical(config)
    config_sha = hashlib.sha256(config_json.encode("utf-8")).hexdigest()
    status = "stopped" if state.get("stopped") else "completed"
    run_rows = [{
        "run_id": run_id,
        "config_json": config_json,
        "config_sha256": config_sha,
        "horizon": horizon,
        "budget": budget,
        "seed": seed,
        "used": int(state["used"]),
        "stopped": int(bool(state.get("stopped"))),
        "stop_reason": state.get("stop_reason") or "",
        "status": status,
        "d1_sha256": d1_sha,
        "f_sha256": f_sha or "",
        "features_json": _canonical(list(tokens)),
    }]

    def _opt_float() -> dict[str, Any]:
        return {"type": "float64", "nullable": True}

    def _opt_instant() -> dict[str, Any]:
        return {"type": "instant", "nullable": True}

    scope = {
        "run_id": run_id,
        "folds": [
            {"fold": fold.fold, "fit_through": fold.fit_through,
             "score_start": fold.score_start, "score_end_excl": fold.score_end_excl,
             "as_of": fold.as_of}
            for fold in checked_folds
        ],
    }
    inputs: list[dict[str, Any]] = [
        artifacts.reference(
            d1_path, "d1",
            tables=list(projection),
            projection=projection,
            scope=scope,
            expected_sha=d1_sha,
        )
    ]
    if needs_f and f_path is not None and f_sha is not None and f_doc is not None:
        f_tables = ["factor_value"]
        f_projection = {"factor_value": list(F_VALUE_COLUMNS)}
        if any(t["name"] == "factor_def" for t in f_doc["tables"]):
            f_tables.append("factor_def")
            f_projection["factor_def"] = ["name"]
        inputs.append(artifacts.reference(
            f_path, "f",
            tables=f_tables,
            projection=f_projection,
            scope=scope,
            expected_sha=f_sha,
        ))

    tables = {
        "joint_coverage": artifacts.Table(
            columns={"fold":"text","stage":"text","expected":"int64","valid":"int64","details":"text"},
            key=("fold","stage"),rows=coverage_rows,role="joint_coverage",grain="fold",frequency="event",
        ),
        "prediction": artifacts.Table(
            columns={
                "trial": "text",
                "model": "text",
                "model_version": "text",
                "output": "text",
                "entity_kind": "text",
                "state_sha256": "text",
                "sid": "text",
                "signal_at": "instant",
                "available_at": "instant",
                "score": _opt_float(),
                "fold": "text",
                "fit_through": "instant",
                "selection_through": "instant",
                "is_oos": "int64",
                "selected": "int64",
                "reason": "text",
            },
            key=("trial", "sid", "signal_at", "fold"),
            rows=prediction_rows,
            role="prediction",
            grain="entity_time",
            domain=checked_domain,
            frequency="1d",
            clock={"event": "signal_at", "known": "available_at"},
        ),
        "model_state": artifacts.Table(
            columns={
                "state_id": "text",
                "trial": "text",
                "fold": "text",
                "plugin": "text",
                "plugin_version": "text",
                "output": "text",
                "state_format": "text",
                "state_sha256": "text",
                "state_json": "text",
                "feature_names": "text",
                "fit_through": "instant",
                "selection_through": "instant",
                "n_train": "int64",
                "n_features": "int64",
            },
            key=("state_id",),
            rows=state_rows,
            role="model_state",
            grain="trial_fold",
            frequency="event",
        ),
        "feature_binding": artifacts.Table(
            columns={
                "binding_id": "text",
                "trial": "text",
                "fold": "text",
                "plugin": "text",
                "plugin_version": "text",
                "output": "text",
                "entity_kind": "text",
                "target": "text",
                "feature_names": "text",
                "preprocessor": "text",
                "params": "text",
                "fit_through": "instant",
                "selection_through": "instant",
                "n_train": "int64",
                "market_entity": "text",
            },
            key=("binding_id",),
            rows=binding_rows,
            role="feature_binding",
            grain="trial_fold",
            frequency="event",
        ),
        "metric": artifacts.Table(
            columns={
                "trial": "text",
                "fold": "text",
                "output": "text",
                "metric": "text",
                "value": _opt_float(),
                "n_obs": "int64",
                "n_expected": "int64",
                "reason": "text",
                "known_at": _opt_instant(),
            },
            key=("trial", "fold", "metric"),
            rows=artifact_metric_rows,
            role="metric",
            grain="trial_fold_metric",
            frequency="event",
        ),
        "trial": artifacts.Table(
            columns={
                "trial_id": "text",
                "round": "int64",
                "parent": "text",
                "hypothesis": "text",
                "plugin": "text",
                "plugin_version": "text",
                "output": "text",
                "params": "text",
                "implementation_sha256": "text",
                "seed": "int64",
                "inputs": "text",
                "status": "text",
                "failure": "text",
                "elimination_reason": "text",
                "selected": "int64",
            },
            key=("trial_id",),
            rows=trial_rows,
            role="rsi_trial",
            grain="trial",
            frequency="event",
        ),
        "selection": artifacts.Table(
            columns={
                "selection_id": "text",
                "stage": "text",
                "round": "int64",
                "fold": "text",
                "output": "text",
                "candidate_id": "text",
                "parent": "text",
                "selected": "int64",
                "reason": "text",
                "metric_name": "text",
                "metric_value": _opt_float(),
                "selection_through": _opt_instant(),
            },
            key=("selection_id",),
            rows=selection_rows,
            role="rsi_selection",
            grain="trial_round_or_fold",
            frequency="event",
        ),
        "label_spec": artifacts.Table(
            columns={
                "name": "text",
                "version": "text",
                "horizon": "int64",
                "entry_rule": "text",
                "exit_rule": "text",
                "adjustment": "text",
                "maturity_rule": "text",
            },
            key=("name",),
            rows=label_spec_rows,
            role="label_spec",
            grain="metadata",
            frequency="event",
        ),
        "label_value": artifacts.Table(
            columns={
                "fold": "text",
                "stage": "text",
                "sid": "text",
                "signal_at": "instant",
                "entry_at": {"type": "instant", "nullable": True},
                "exit_at": {"type": "instant", "nullable": True},
                "label_known_at": _opt_instant(),
                "value": _opt_float(),
                "reason": "text",
                "usable": "int64",
            },
            key=("fold", "stage", "sid", "signal_at"),
            rows=label_rows,
            role="label_value",
            grain="security_time",
            domain=checked_domain,
            frequency="1d",
        ),
        "fold": artifacts.Table(
            columns={
                "fold": "text",
                "fit_start": "instant",
                "fit_through": "instant",
                "selection_through": "instant",
                "score_start": "instant",
                "score_end_excl": "instant",
                "as_of": "instant",
            },
            key=("fold",),
            rows=fold_rows,
            role="fold",
            grain="fold",
            frequency="event",
        ),
        "slice_ref": artifacts.Table(
            columns={
                "slice_id": "text",
                "layer": "text",
                "run_id": "text",
                "fold": "text",
                "purpose": "text",
                "table_name": "text",
                "rows": "int64",
                "manifest_sha256": "text",
            },
            key=("slice_id",),
            rows=slice_rows,
            role="slice_reference",
            grain="slice",
            frequency="event",
        ),
        "run": artifacts.Table(
            columns={
                "run_id": "text",
                "config_json": "text",
                "config_sha256": "text",
                "horizon": "int64",
                "budget": "int64",
                "seed": "int64",
                "used": "int64",
                "stopped": "int64",
                "stop_reason": "text",
                "status": "text",
                "d1_sha256": "text",
                "f_sha256": "text",
                "features_json": "text",
            },
            key=("run_id",),
            rows=run_rows,
            role="run",
            grain="run",
            frequency="event",
        ),
    }
    return artifacts.publish(
        out_path,
        kind="model",
        name=name,
        version=version,
        tables=tables,
        inputs=tuple(inputs),
        producer={
            "id": "factorlab.training",
            "version": "1.0",
            "run_id": run_id,
            "config_sha256": config_sha,
        },
        quality={
            "status": "pass",
            "policy": "l3_daily_research_v1",
            "limits": ["research_folds_only", "open_to_open_label_without_corporate_actions"],
        },
        capabilities=(
            "per_fold_oos_predictions",
            "frozen_model_state",
            "maturity_isolated_fit",
            "two_round_rsi_trials",
            "security_score_output",
            "market_timing_output",
        ),
    )
