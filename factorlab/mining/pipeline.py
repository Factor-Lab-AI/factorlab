"""L2 daily factor research pipeline over pinned releases and per-fold slices."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from factorlab.io import artifacts
from factorlab.io.session_grid import align_bars, daily_projection, session_specs

from . import slice_io
from .causal import format_instant, members_as_of, parse_instant
from .factors import FactorPlugin, factor_plugins, implementation_sha256, is_builtin_momentum
from .labels import forward_label
from .metrics import fold_factor_metrics
from .rsi import Candidate, CandidateResult, initial_state, run_rsi

LAYER = "mining"
HISTORY_FLOOR = "1970-01-01T00:00:00.000000Z"
BARS_COLUMNS = ("sid", "bar_end", "available_at", "open", "close")
MEMBERSHIP_COLUMNS = ("sid", "start", "end_excl", "available_at")
REPORT_COLUMNS = ("sid", "period_end", "available_at", "net_profit")
DOMAIN_KEYS = ("market", "id_space", "universe", "calendar", "timezone")
CANDIDATE_PLAN = (
    {
        "name": "MOM_20",
        "parent": None,
        "hypothesis": "20-session price momentum persists in the cross-section",
    },
    {
        "name": "REPORT_NP_YOY",
        "parent": "trial_0",
        "hypothesis": "Visibly known prior-year net-profit growth adds fundamental signal",
    },
)


@dataclass(frozen=True, slots=True)
class MiningFold:
    fold: str
    warmup_start: str
    signal_start: str
    signal_end_excl: str
    settlement_end_excl: str
    as_of: str


@dataclass(frozen=True, slots=True)
class _Fold:
    fold: str
    warmup_start: str
    signal_start: str
    signal_end_excl: str
    settlement_end_excl: str
    as_of: str


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


D1_SOURCES = ("bars", "membership", "sessions")
D2_SOURCES = ("reports",)
SOURCE_DATA_KEYS = {
    "bars": "factor_bars",
    "membership": "membership",
    "reports": "reports",
    "sessions": "factor_sessions",
}


def _next_instant(value: str) -> str:
    return format_instant(parse_instant(value) + timedelta(microseconds=1))


def _event_not_after(value: object, signal: Any) -> bool:
    """Compare an event time (instant or date-only) against a decision instant."""
    if isinstance(value, str) and len(value) == 10:
        try:
            day = date.fromisoformat(value)
        except ValueError:
            raise ValueError("MISSING_FIELD") from None
        return day <= signal.date()
    return parse_instant(value) <= signal


def _visible_source(token: str, data: Mapping[str, Any], signal_at: str) -> list[dict]:
    """Rows of one source that were knowable at the signal instant."""
    rows = data.get(SOURCE_DATA_KEYS[token], ())
    signal = parse_instant(signal_at)
    visible: list[dict] = []
    for row in rows:
        if "available_at" not in row:
            raise ValueError("MISSING_FIELD")
        if parse_instant(row["available_at"]) > signal:
            continue
        if token in ("bars", "sessions"):
            if "bar_end" not in row:
                raise ValueError("MISSING_FIELD")
            if parse_instant(row["bar_end"]) > signal:
                continue
        elif token == "reports":
            if "period_end" not in row:
                raise ValueError("MISSING_FIELD")
            if not _event_not_after(row["period_end"], signal):
                continue
        elif token == "membership":
            if "start" not in row:
                raise ValueError("MISSING_FIELD")
            if not _event_not_after(row["start"], signal):
                continue
        visible.append(dict(row))
    return visible


def _validate_factor_rows(
    plugin: FactorPlugin,
    raw_rows: object,
    *,
    signal_at: str,
    expected_sids: set[str],
) -> list[dict[str, Any]]:
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes)):
        raise ValueError("INVALID_FACTOR_OUTPUT: rows")
    signal_dt = parse_instant(signal_at)
    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for row in raw_rows:
        if not isinstance(row, Mapping):
            raise ValueError("INVALID_FACTOR_OUTPUT: row")
        for field in ("name", "sid", "signal_at", "available_at", "value", "reason"):
            if field not in row:
                raise ValueError(f"INVALID_FACTOR_OUTPUT: missing {field}")
        if row["name"] != plugin.name:
            raise ValueError("INVALID_FACTOR_OUTPUT: name")
        sid = row["sid"]
        if not isinstance(sid, str) or not sid or sid not in expected_sids:
            raise ValueError("INVALID_FACTOR_OUTPUT: sid")
        if sid in seen:
            raise ValueError("INVALID_FACTOR_OUTPUT: duplicate key")
        seen.add(sid)
        if parse_instant(row["signal_at"]) != signal_dt:
            raise ValueError("INVALID_FACTOR_OUTPUT: signal_at")
        if parse_instant(row["available_at"]) != signal_dt:
            raise ValueError("INVALID_FACTOR_OUTPUT: available_at")
        value = row["value"]
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("INVALID_FACTOR_OUTPUT: value")
            number = float(value)
            if not math.isfinite(number):
                raise ValueError("INVALID_FACTOR_OUTPUT: value")
            value = number
        reason = row["reason"]
        if not isinstance(reason, str) or not reason:
            raise ValueError("INVALID_FACTOR_OUTPUT: reason")
        normalized.append({
            "name": plugin.name,
            "sid": sid,
            "signal_at": signal_at,
            "available_at": signal_at,
            "value": value,
            "reason": reason,
        })
    return normalized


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


def _validate_folds(folds: Sequence[MiningFold]) -> tuple[_Fold, ...]:
    if not folds:
        raise ValueError("EMPTY_FOLDS")
    seen: set[str] = set()
    normalized: list[_Fold] = []
    for spec in folds:
        if not isinstance(spec, MiningFold):
            raise ValueError("INVALID_FOLD")
        if not spec.fold or spec.fold in seen:
            raise ValueError("DUPLICATE_FOLD")
        seen.add(spec.fold)
        try:
            warmup = parse_instant(spec.warmup_start)
            signal_start = parse_instant(spec.signal_start)
            signal_end = parse_instant(spec.signal_end_excl)
            settlement_end = parse_instant(spec.settlement_end_excl)
            as_of = parse_instant(spec.as_of)
        except ValueError:
            raise ValueError("INVALID_WINDOW") from None
        # The exclusive edge may be one clock tick beyond the inclusive cutoff.
        if not (warmup < signal_start < signal_end < settlement_end
                and settlement_end - as_of <= timedelta(microseconds=1)):
            raise ValueError("INVALID_WINDOW")
        normalized.append(_Fold(
            fold=spec.fold,
            warmup_start=format_instant(warmup),
            signal_start=format_instant(signal_start),
            signal_end_excl=format_instant(signal_end),
            settlement_end_excl=format_instant(settlement_end),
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


def _signal_grid(rows: Sequence[Mapping[str, Any]], start: str, end_excl: str) -> list[str]:
    lower = parse_instant(start)
    upper = parse_instant(end_excl)
    seen: dict[Any, str] = {}
    for row in rows:
        if "bar_end" not in row:
            raise ValueError("MISSING_FIELD")
        moment = parse_instant(row["bar_end"])
        if lower <= moment < upper:
            seen.setdefault(moment, row["bar_end"])
    return [seen[moment] for moment in sorted(seen)]


def _extract_fold(
    d1: Path,
    d2: Path | None,
    work_dir: Path,
    *,
    run_id: str,
    d1_sha: str,
    has_sessions: bool,
    bar_columns: Sequence[str],
    d2_sha: str | None,
    fold: _Fold,
) -> tuple[dict[str, list[dict]], list[dict]]:
    """Materialize and read all L2 slices for one fold, recording lineage rows."""
    manifests: dict[tuple[str, str], tuple[Path, str]] = {}
    specs: list[tuple[Path, str, str, str, str, str, str | None, Sequence[str], str]] = [
        (d1, "bars", "warmup", fold.warmup_start, fold.signal_start, "bar_end", None, bar_columns, d1_sha),
        (d1, "bars", "signal", fold.signal_start, fold.signal_end_excl, "bar_end", None, bar_columns, d1_sha),
        (d1, "bars", "settlement", fold.signal_end_excl, fold.settlement_end_excl, "bar_end", None,
         bar_columns, d1_sha),
        (d1, "membership", "signal", fold.signal_start, fold.signal_end_excl, "start", "end_excl",
         MEMBERSHIP_COLUMNS, d1_sha),
    ]
    if d2 is not None and d2_sha is not None:
        specs.extend([
            (d2, "reports", "warmup", HISTORY_FLOOR, fold.signal_start, "period_end", None,
             REPORT_COLUMNS, d2_sha),
            (d2, "reports", "signal", fold.signal_start, _next_instant(fold.as_of), "period_end", None,
             REPORT_COLUMNS, d2_sha),
        ])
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
            as_of=fold.as_of,
            columns=columns,
            time_col=time_col,
            known_col="available_at",
            interval_end_col=interval_end_col,
            expected_sha=pin,
        )
        manifests[(table, purpose)] = (manifest, manifest.parent.name)
    data: dict[str, list[dict]] = {}
    slice_rows: list[dict] = []
    for (table, purpose), (manifest, pin) in manifests.items():
        rows = slice_io.read_table(manifest, run=run_id, fold=fold.fold, purpose=purpose, expected_digest=pin)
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
        for purpose in ("warmup", "signal", "settlement"):
            data[f"bars:{purpose}"] = align_bars(
                data[f"bars:{purpose}"], data[f"sessions:{purpose}"], data["membership:signal"]
            )
    data["bars"] = [
        *data["bars:warmup"], *data["bars:signal"], *data["bars:settlement"]
    ]
    data["factor_bars"] = [*data["bars:warmup"], *data["bars:signal"]]
    if has_sessions:
        data["factor_sessions"] = [
            *data.get("sessions:warmup", []), *data.get("sessions:signal", [])
        ]
    data["reports"] = [
        *data.get("reports:warmup", []), *data.get("reports:signal", [])
    ]
    data["membership"] = data["membership:signal"]
    return data, slice_rows


def _metric_rows(fold_id: str, result: Mapping[str, Any]) -> list[dict[str, Any]]:
    known = result["known_at"]
    expected = int(result["expected"])
    signal_days = int(result["signal_days"])
    ic_days = int(result["ic_days"])
    rows: list[dict[str, Any]] = []

    def add(name: str, value: float | None, n_obs: int, n_expected: int, reason: str) -> None:
        rows.append({
            "fold": fold_id,
            "metric": name,
            "value": None if value is None else float(value),
            "n_obs": int(n_obs),
            "n_expected": int(n_expected),
            "reason": reason,
            "known_at": known,
        })

    add("mean_rank_ic", result["mean_rank_ic"], ic_days, signal_days,
        "OK" if result["mean_rank_ic"] is not None else "NO_IC_DAYS")
    add("rank_ic_std", result["rank_ic_std"], ic_days, signal_days,
        "OK" if result["rank_ic_std"] is not None else "NO_IC_DAYS")
    add("ic_days", float(ic_days), ic_days, signal_days, "OK")
    add("signal_days", float(signal_days), signal_days, signal_days, "OK")
    add("expected", float(expected), expected, expected, "OK")
    add("factor_valid", float(result["factor_valid"]), int(result["factor_valid"]), expected, "OK")
    add("label_valid", float(result["label_valid"]), int(result["label_valid"]), expected, "OK")
    add("paired", float(result["paired"]), int(result["paired"]), expected, "OK")
    add("factor_coverage", result["factor_coverage"], int(result["factor_valid"]), expected,
        "OK" if result["factor_coverage"] is not None else "NO_EXPECTED")
    add("pair_coverage", result["pair_coverage"], int(result["paired"]), expected,
        "OK" if result["pair_coverage"] is not None else "NO_EXPECTED")
    return rows


def run_mining(
    d1: str | Path,
    d2: str | Path | None = None,
    *,
    registry: Mapping[str, FactorPlugin] | None = None,
    work_dir: str | Path,
    out_root: str | Path,
    name: str,
    version: str,
    domain: Mapping[str, str],
    folds: Sequence[MiningFold],
    run_id: str,
    horizon: int = 1,
    budget: int = 2,
    seed: int = 0,
) -> Path:
    """Run the L2 daily factor study and publish a factor release."""
    if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon < 1:
        raise ValueError("INVALID_HORIZON")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
        raise ValueError("INVALID_BUDGET")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("INVALID_SEED")
    checked_domain = _validate_domain(domain)
    checked_folds = _validate_folds(folds)
    plugins = factor_plugins(registry)
    if registry is None:
        candidate_plan = [
            {
                "name": entry["name"],
                "parent": entry.get("parent"),
                "hypothesis": entry["hypothesis"],
            }
            for entry in CANDIDATE_PLAN
        ]
    else:
        candidate_plan = [
            {
                "name": name,
                "parent": None,
                "hypothesis": plugin.description or plugin.name,
            }
            for name, plugin in plugins.items()
        ]
    active = [plugins[entry["name"]] for entry in candidate_plan[:budget]]
    required_tokens = sorted({token for plugin in active for token in plugin.requires})
    for token in required_tokens:
        if token not in (*D1_SOURCES, *D2_SOURCES):
            raise ValueError(f"MISSING_REQUIRED_INPUT: {token}")
    needs_reports = "reports" in required_tokens
    if needs_reports and d2 is None:
        raise ValueError("MISSING_REQUIRED_INPUT: reports")
    d1_path = Path(d1)
    d2_path = Path(d2) if d2 is not None else None
    work_path, out_path = Path(work_dir), Path(out_root)
    d1_doc = artifacts.describe(d1_path)
    bar_columns = BARS_COLUMNS
    if any("bars" in plugin.requires and not is_builtin_momentum(plugin) for plugin in active):
        available = {c["name"] for t in d1_doc["tables"] if t["name"] == "bars" for c in t["columns"]}
        if "volume" in available:
            bar_columns = (*bar_columns, "volume")
    projection = daily_projection(d1_doc, bar_columns, MEMBERSHIP_COLUMNS)
    has_sessions = "sessions" in projection
    if has_sessions:
        # A registry can select a native operator or replace it under the same name.
        for key, plugin in plugins.items():
            if is_builtin_momentum(plugin) and "sessions" not in plugin.requires:
                plugins[key] = replace(plugin, requires=(*plugin.requires, "sessions"))
    if "sessions" in required_tokens and not has_sessions:
        raise ValueError("MISSING_REQUIRED_INPUT: sessions")
    _require_input(
        d1_doc,
        kind="dataset",
        tables=projection,
        domain=checked_domain,
    )
    d1_sha = d1_doc["release_sha256"]
    d2_sha: str | None = None
    if needs_reports:
        assert d2_path is not None
        d2_doc = artifacts.describe(d2_path)
        _require_input(
            d2_doc,
            kind="dataset",
            tables={"reports": REPORT_COLUMNS},
            domain=checked_domain,
        )
        d2_sha = d2_doc["release_sha256"]
    else:
        d2_path = None
    work_path.mkdir(parents=True, exist_ok=True)
    used_inputs = tuple(
        [f"d1:{d1_sha}"] + ([f"d2:{d2_sha}"] if needs_reports and d2_sha else [])
    )

    fold_data: dict[str, dict[str, list[dict]]] = {}
    slice_rows: list[dict] = []
    labels_by_fold: dict[str, list[dict]] = {}
    expected_by_fold: dict[str, list[tuple[str, str]]] = {}
    signals_by_fold: dict[str, list[str]] = {}
    label_rows_all: list[dict] = []
    for fold in checked_folds:
        data, refs = _extract_fold(
            d1_path, d2_path, work_path,
            has_sessions=has_sessions, bar_columns=bar_columns,
            run_id=run_id, d1_sha=d1_sha, d2_sha=d2_sha, fold=fold,
        )
        fold_data[fold.fold] = data
        slice_rows.extend(refs)
        signals = _signal_grid(
            data.get("sessions:signal", data["factor_bars"]), fold.signal_start, fold.signal_end_excl
        )
        if not signals:
            raise ValueError("EMPTY_SIGNAL_WINDOW")
        signals_by_fold[fold.fold] = signals
        label_sessions = None
        if has_sessions:
            label_sessions = [
                *data.get("sessions:warmup", []),
                *data.get("sessions:signal", []),
                *data.get("sessions:settlement", []),
            ]
        expected: list[tuple[str, str]] = []
        labels: list[dict] = []
        for signal in signals:
            for sid in sorted(members_as_of(data["membership"], signal)):
                expected.append((sid, signal))
                outcome = forward_label(
                    sid, signal, data["bars"], data["membership"],
                    horizon=horizon, known_as_of=fold.as_of,
                    sessions=label_sessions,
                )
                row = {
                    "fold": fold.fold,
                    "sid": sid,
                    "signal_at": signal,
                    "entry_at": outcome.entry_at,
                    "exit_at": outcome.exit_at,
                    "label_known_at": outcome.label_known_at,
                    "value": outcome.value,
                    "reason": outcome.reason,
                }
                labels.append(row)
                label_rows_all.append(row)
        expected_by_fold[fold.fold] = expected
        labels_by_fold[fold.fold] = labels

    factor_cache: dict[tuple[str, str, str], list[dict]] = {}
    labels_cache = labels_by_fold
    expected_cache = expected_by_fold

    def _factor_rows(plugin_name: str, params: Mapping[str, Any], fold_id: str) -> list[dict]:
        cache_key = (plugin_name, _canonical(dict(params)), fold_id)
        if cache_key in factor_cache:
            return factor_cache[cache_key]
        plugin = plugins[plugin_name]
        data = fold_data[fold_id]
        rows: list[dict[str, Any]] = []
        for signal in signals_by_fold[fold_id]:
            available = {
                token: _visible_source(token, data, signal)
                for token in plugin.requires
            }
            produced = plugin.compute(available, [signal], dict(params))
            expected_sids = members_as_of(data["membership"], signal)
            rows.extend(_validate_factor_rows(
                plugin, produced, signal_at=signal, expected_sids=expected_sids
            ))
        factor_cache[cache_key] = rows
        return rows

    def proposer(used: int, history: list[dict[str, Any]]) -> Candidate | None:
        if used >= len(candidate_plan):
            return None
        entry = candidate_plan[used]
        plugin = plugins[entry["name"]]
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
            implementation_sha256=implementation_sha256(plugin, params),
            seed=seed,
            inputs=used_inputs,
        )

    def evaluator(candidate: Candidate, history: list[dict[str, Any]]) -> CandidateResult:
        rows: list[dict[str, Any]] = []
        for fold in checked_folds:
            factor_rows = _factor_rows(candidate.plugin, candidate.params, fold.fold)
            result = fold_factor_metrics(
                factor_rows,
                labels_cache[fold.fold],
                expected_keys=expected_cache[fold.fold],
            )
            rows.extend(_metric_rows(fold.fold, result))
        return CandidateResult(candidate_id=candidate.candidate_id, metrics=tuple(rows))

    def selector(round_index: int, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        summary: dict[str, tuple[float | None, str | None, bool]] = {}
        best_id: str | None = None
        best_value: float | None = None
        for row in history:
            cid = row["candidate"]["candidate_id"]
            ics = [
                metric for metric in row["metrics"]
                if metric.get("metric") == "mean_rank_ic" and metric.get("value") is not None
            ]
            mean = sum(float(metric["value"]) for metric in ics) / len(ics) if ics else None
            known = [metric.get("known_at") for metric in ics if metric.get("known_at")]
            through = max(known) if known else None
            failed = bool(row.get("failure"))
            summary[cid] = (None if failed else mean, through, failed)
            if not failed and mean is not None and (best_value is None or mean > best_value):
                best_id, best_value = cid, mean
        rows: list[dict[str, Any]] = []
        for row in history:
            cid = row["candidate"]["candidate_id"]
            mean, through, failed = summary[cid]
            selected = int(cid == best_id and not failed)
            if selected:
                reason = "SELECTED_BEST"
            elif failed:
                reason = "FAILED"
            elif mean is None:
                reason = "NO_METRIC"
            else:
                reason = "NO_IMPROVEMENT"
            rows.append({
                "candidate_id": cid,
                "parent": row["candidate"]["parent"] or "",
                "selected": selected,
                "reason": reason,
                "metric_name": "mean_rank_ic",
                "metric_value": mean,
                "selection_through": through,
                "output": "factor",
            })
        return rows

    config_candidates = []
    for entry in candidate_plan:
        plugin = plugins[entry["name"]]
        params = dict(plugin.default_params)
        config_candidates.append({
            "name": plugin.name,
            "version": plugin.version,
            "params": params,
            "requires": list(plugin.requires),
            "parent": entry.get("parent"),
            "hypothesis": entry["hypothesis"],
            "implementation_sha256": implementation_sha256(plugin, params),
        })
    state_dir = work_path / LAYER / run_id
    state_dir.mkdir(parents=True, exist_ok=True)
    state_path = state_dir / "rsi_state.json"
    binding = _canonical({
        "sources": [d1_sha] + ([d2_sha] if needs_reports and d2_sha else []),
        "domain": checked_domain,
        "horizon": horizon,
        "folds": [asdict(f) for f in checked_folds],
        "candidates": config_candidates,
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
    successful_plugins = {
        entry["candidate"]["plugin"] for entry in successful
    }
    last_round = max((row.get("round", -1) for row in state["selection"]), default=-1)
    selected_ids = {
        row["candidate_id"]
        for row in state["selection"]
        if row.get("round") == last_round and row.get("selected") == 1
    }

    trial_rows: list[dict[str, Any]] = []
    metric_rows: list[dict[str, Any]] = []
    factor_values: dict[tuple[str, str, str], dict[str, Any]] = {}
    for entry in history:
        candidate = entry["candidate"]
        cid = candidate["candidate_id"]
        failed = bool(entry.get("failure"))
        elimination = entry.get("elimination_reason") or ("FAILED" if failed else "")
        trial_rows.append({
            "trial_id": cid,
            "round": int(entry["round"]),
            "parent": candidate.get("parent") or "",
            "hypothesis": candidate["hypothesis"],
            "plugin": candidate["plugin"],
            "plugin_version": candidate["plugin_version"],
            "params": _canonical(candidate["params"]),
            "implementation_sha256": candidate["implementation_sha256"],
            "seed": int(candidate["seed"]),
            "inputs": _canonical(candidate["inputs"]),
            "status": "failed" if failed else "completed",
            "failure": entry.get("failure") or "",
            "elimination_reason": elimination,
            "selected": int(cid in selected_ids),
        })
        for metric in entry.get("metrics", []):
            value = metric.get("value")
            value = None if value is None else float(value)
            metric_rows.append({
                "trial": cid,
                "fold": metric["fold"],
                "metric": metric["metric"],
                "value": value,
                "n_obs": int(metric.get("n_obs", 0)),
                "n_expected": int(metric.get("n_expected", 0)),
                "reason": metric.get("reason") or "",
                "known_at": metric.get("known_at"),
            })
        if failed:
            continue
        plugin_name = candidate["plugin"]
        if plugin_name not in plugins:
            continue
        for fold in checked_folds:
            rows = _factor_rows(plugin_name, candidate["params"], fold.fold)
            for row in rows:
                key = (row["name"], row["sid"], row["signal_at"])
                normalized = {
                    "name": row["name"],
                    "sid": row["sid"],
                    "signal_at": row["signal_at"],
                    "available_at": row["available_at"],
                    "value": None if row.get("value") is None else float(row["value"]),
                    "reason": row.get("reason") or "",
                }
                if key in factor_values and factor_values[key] != normalized:
                    raise ValueError("FACTOR_VALUE_CONFLICT")
                factor_values[key] = normalized

    factor_def_rows = []
    for plugin_name, plugin in plugins.items():
        if plugin_name not in successful_plugins:
            continue
        params = dict(plugin.default_params)
        factor_def_rows.append({
            "name": plugin.name,
            "version": plugin.version,
            "kind": plugin.kind,
            "code_version": plugin.code_version,
            "description": plugin.description,
            "requires": _canonical(list(plugin.requires)),
            "params": _canonical(params),
            "implementation_sha256": implementation_sha256(plugin, params),
            "causal_raw": 1,
        })

    selection_rows: list[dict[str, Any]] = []
    for index, row in enumerate(state["selection"]):
        through = row.get("selection_through")
        selection_rows.append({
            "selection_id": f"{int(row.get('round', 0)):03d}:{row['candidate_id']}:{index}",
            "round": int(row.get("round", 0)),
            "candidate_id": row["candidate_id"],
            "parent": row.get("parent") or "",
            "selected": int(bool(row.get("selected"))),
            "reason": row.get("reason") or "",
            "metric_name": row.get("metric_name") or "",
            "metric_value": None if row.get("metric_value") is None else float(row["metric_value"]),
            "selection_through": through if through else None,
            "output": row.get("output") or "",
        })

    fold_rows = [
        {
            "fold": fold.fold,
            "warmup_start": fold.warmup_start,
            "signal_start": fold.signal_start,
            "signal_end_excl": fold.signal_end_excl,
            "settlement_end_excl": fold.settlement_end_excl,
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
        "candidates": config_candidates,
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
        "d2_sha256": d2_sha if needs_reports and d2_sha else "",
    }]

    def _opt_float_column() -> dict[str, Any]:
        return {"type": "float64", "nullable": True}

    def _opt_instant_column() -> dict[str, Any]:
        return {"type": "instant", "nullable": True}

    scope = {
        "run_id": run_id,
        "folds": [
            {"fold": fold.fold, "signal_start": fold.signal_start,
             "signal_end_excl": fold.signal_end_excl, "as_of": fold.as_of}
            for fold in checked_folds
        ],
    }
    d1_ref = artifacts.reference(
        d1_path, "d1",
        tables=list(projection),
        projection=projection,
        scope=scope,
        expected_sha=d1_sha,
    )
    inputs: list[dict[str, Any]] = [d1_ref]
    if d2_path is not None and d2_sha is not None:
        inputs.append(artifacts.reference(
            d2_path, "d2",
            tables=["reports"],
            projection={"reports": list(REPORT_COLUMNS)},
            scope=scope,
            expected_sha=d2_sha,
        ))
    tables = {
        "factor_def": artifacts.Table(
            columns={
                "name": "text",
                "version": "text",
                "kind": "text",
                "code_version": "text",
                "description": "text",
                "requires": "text",
                "params": "text",
                "implementation_sha256": "text",
                "causal_raw": "int64",
            },
            key=("name",),
            rows=factor_def_rows,
            role="factor_definition",
            grain="metadata",
            frequency="event",
        ),
        "factor_value": artifacts.Table(
            columns={
                "name": "text",
                "sid": "text",
                "signal_at": "instant",
                "available_at": "instant",
                "value": _opt_float_column(),
                "reason": "text",
            },
            key=("name", "sid", "signal_at"),
            rows=[factor_values[key] for key in sorted(factor_values)],
            role="factor_value",
            grain="security_time",
            domain=checked_domain,
            frequency="1d",
            clock={"event": "signal_at", "known": "available_at"},
        ),
        "label_spec": artifacts.Table(
            columns={
                "name": "text",
                "version": "text",
                "horizon": "int64",
                "entry_rule": "text",
                "exit_rule": "text",
                "adjustment": "text",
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
                "sid": "text",
                "signal_at": "instant",
                "entry_at": {"type": "instant", "nullable": True},
                "exit_at": {"type": "instant", "nullable": True},
                "label_known_at": _opt_instant_column(),
                "value": _opt_float_column(),
                "reason": "text",
            },
            key=("fold", "sid", "signal_at"),
            rows=label_rows_all,
            role="label_value",
            grain="security_time",
            domain=checked_domain,
            frequency="1d",
        ),
        "metric": artifacts.Table(
            columns={
                "trial": "text",
                "fold": "text",
                "metric": "text",
                "value": _opt_float_column(),
                "n_obs": "int64",
                "n_expected": "int64",
                "reason": "text",
                "known_at": _opt_instant_column(),
            },
            key=("trial", "fold", "metric"),
            rows=metric_rows,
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
                "round": "int64",
                "candidate_id": "text",
                "parent": "text",
                "selected": "int64",
                "reason": "text",
                "metric_name": "text",
                "metric_value": _opt_float_column(),
                "selection_through": _opt_instant_column(),
                "output": "text",
            },
            key=("selection_id",),
            rows=selection_rows,
            role="rsi_selection",
            grain="trial_round",
            frequency="event",
        ),
        "fold": artifacts.Table(
            columns={
                "fold": "text",
                "warmup_start": "instant",
                "signal_start": "instant",
                "signal_end_excl": "instant",
                "settlement_end_excl": "instant",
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
                "d2_sha256": "text",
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
        kind="factor",
        name=name,
        version=version,
        tables=tables,
        inputs=tuple(inputs),
        producer={
            "id": "factorlab.mining",
            "version": "1.0",
            "run_id": run_id,
            "config_sha256": config_sha,
        },
        quality={
            "status": "pass",
            "policy": "l2_daily_research_v1",
            "limits": ["close_momentum_without_corporate_actions", "research_folds_only"],
        },
        capabilities=(
            "causal_raw_factor_values",
            "per_fold_rank_ic",
            "two_round_rsi_trials",
            "pit_membership_slices",
        ),
    )
