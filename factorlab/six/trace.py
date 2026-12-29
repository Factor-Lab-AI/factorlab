"""Resolve a paper fill against pinned strategy, research and source rows."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from factorlab.io.artifacts import ArtifactError, describe, read_rows

# Limit the public row projection to decision evidence, even if a producer
# stores retrospective evaluation columns in the same SQLite relation.
_FIELDS = {
    "decision": "decision_id strategy_version fold purpose at weights earliest_execution_at reason",
    "strategy_version": "strategy_version selection_id selection_through frozen_at candidate_id rule signal",
    "prediction": "sid model output entity_kind signal_at available_at score fold is_oos fit_through selection_through trial selected state_sha256",
    "feature_binding": "binding_id feature_names trial plugin plugin_version fold output fit_through selection_through preprocessor n_train",
    "model_state": "state_id trial plugin plugin_version fold output state_sha256 state_json fit_through selection_through",
    "factor_def": "name version requires implementation_sha256",
    "factor_value": "sid name signal_at available_at value reason",
    "bars": "sid open_at open_available_at bar_end available_at open execution_open close volume",
    "execution": "sid open_at open_available_at bar_end available_at open execution_open",
    "sessions": "bar_end available_at",
    "membership": "sid start end_excl available_at",
    "reports": "sid period_end available_at net_profit",
}


class _Gap(ValueError):
    """A link could not be uniquely established."""


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise _Gap(code)


def _one(rows, code: str) -> dict:
    found = list(rows)
    _require(len(found) == 1, code)
    return found[0]


def _visible(rows: list[dict], sid: str, key: str, at: str) -> dict:
    latest = {}
    for row in rows:
        if row["sid"] != sid or row[key] > at or row["available_at"] > at:
            continue
        old = latest.get(row[key])
        if old is None or old["available_at"] < row["available_at"]:
            latest[row[key]] = row
        elif old["available_at"] == row["available_at"]:
            _require(old == row, "AMBIGUOUS_REVISION")
    return latest


class _Snapshot:
    """Verify each input reference and load the public projections once per poll."""

    def __init__(self, root: Path, task: dict):
        self.root = root.resolve()
        self.task = task
        self.pins = {}
        strategy = self._load(task["strategy"], task["strategy_sha"], "strategy")
        model = self._input(strategy, "model")
        self.project = task.get("project")
        if self.project:
            _require(self.project["run_id"] == strategy["version"], "PROJECT_MISMATCH")
        parent = model if any(r["kind"] == "factor" for r in model["inputs"]) else strategy
        factor = self._input(parent, "factor")
        quotes = self._input(factor, "dataset", "bars")
        reports = (self._input(factor, "dataset", "reports")
                   if any("reports" in r["tables"] for r in factor["inputs"]) else None)
        for parent, child in ((strategy, factor), (strategy, quotes), (model, quotes)):
            matches = [
                ref
                for ref in parent["inputs"]
                if ref["kind"] == child["kind"] and ref["name"] == child["name"]
            ]
            _require(
                all(ref["release_sha256"] == child["release_sha256"] for ref in matches),
                "ROOT_CONFLICT",
            )
        self.model_sha = model["release_sha256"]
        self.factor_sha = factor["release_sha256"]
        self.datasets = [
            {
                "name": doc["name"],
                "release_sha256": doc["release_sha256"],
                "table": table,
            }
            for doc, table in ((quotes, "bars"), (reports, "reports")) if doc
        ]
        self.decisions = self._rows(strategy, "decision")
        self.versions = self._rows(strategy, "strategy_version")
        self.predictions = self._rows(model, "prediction")
        self.features = self._rows(model, "feature_binding")
        self.states = self._rows(model, "model_state")
        self.values = self._rows(factor, "factor_value")
        self.bars = self._rows(quotes, "bars")
        self.execution = (
            self._rows(quotes, "execution")
            if any(t["name"] == "execution" for t in quotes["tables"])
            else self.bars
        )
        self.sessions = (
            self._rows(quotes, "sessions")
            if any(t["name"] == "sessions" for t in quotes["tables"])
            else self.bars
        )
        self.members = self._rows(quotes, "membership")
        self.reports = self._rows(reports, "reports") if reports else []
        self.definitions = self._rows(factor, "factor_def") if self.project else []

    def _load(self, key: str, sha: str, kind: str) -> dict:
        path = (self.root / key).resolve()
        _require(bool(sha) and path.is_relative_to(self.root), "UNPINNED_INPUT")
        doc = describe(path, expected_sha=sha)
        _require(
            doc["kind"] == kind and key == f"{kind}/{doc['name']}/{doc['version']}",
            "RELEASE_IDENTITY",
        )
        refs = self.task.get("refs", {})
        if isinstance(refs, dict) and doc["name"] in refs:
            _require(refs[doc["name"]] == sha, "TASK_REF_MISMATCH")
        self.pins[sha] = path
        return doc

    def _input(self, parent: dict, kind: str, table: str | None = None) -> dict:
        ref = _one(
            (
                ref
                for ref in parent["inputs"]
                if ref["kind"] == kind and (table is None or table in ref["tables"])
            ),
            "INPUT_NOT_UNIQUE",
        )
        return self._load(f"{kind}/{ref['name']}/{ref['version']}", ref["release_sha256"], kind)

    def _rows(self, doc: dict, table: str) -> list[dict]:
        sha = doc["release_sha256"]
        metadata = _one((t for t in doc["tables"] if t["name"] == table), "MISSING_TABLE")
        available = {c["name"] for c in metadata["columns"]}
        fields = [k for k in _FIELDS[table].split() if k in available]
        return read_rows(self.pins[sha], table, expected_sha=sha, columns=fields)

    def _sources(self, sid: str, signal: str, result: dict) -> None:
        membership = _visible(self.members, sid, "start", signal)
        result["membership"] = _one(
            (r for r in membership.values() if not r["end_excl"] or signal < r["end_excl"]),
            "MEMBERSHIP",
        )
        latest = _visible(self.bars, sid, "bar_end", signal)
        if self.project:
            result["project"] = self.project
            bars = [latest[at] for at in sorted(latest)]
            result["bars"] = [{k: r[k] for k in ("sid", "bar_end", "available_at", "close")}
                              for r in bars]
            reports = _visible(self.reports, sid, "period_end", signal)
            result["reports"] = [reports[at] for at in sorted(reports)]
            self._features(sid, signal, result, latest.get(signal, {}), None)
            return
        self._example(sid, signal, result, latest)

    def _example(self, sid: str, signal: str, result: dict, latest: dict) -> None:
        """Retain the independently calculated reference values of the built-in fixture."""
        dates = sorted(
            {
                r["bar_end"]
                for r in self.sessions
                if r["bar_end"] <= signal and r["available_at"] <= signal
            }
        )[-21:]
        _require(
            len(dates) == 21 and dates[-1] == signal and all(t in latest for t in dates),
            "BAR_WINDOW",
        )
        bars = [latest[t] for t in dates]
        _require(all(r["close"] and r["close"] > 0 for r in bars), "MISSING_CLOSE")
        result["bars"] = [
            {k: r[k] for k in ("sid", "bar_end", "available_at", "close")} for r in bars
        ]
        reports = _visible(self.reports, sid, "period_end", signal)
        _require(bool(reports), "NO_REPORT")
        last = max(reports)
        prior = str(int(last[:4]) - 1) + last[4:]
        _require(prior in reports and reports[prior]["net_profit"] > 0, "NO_PRIOR_REPORT")
        result["reports"] = [reports[prior], reports[last]]
        expected = {
            "MOM_20": bars[-1]["close"] / bars[0]["close"] - 1,
            "REPORT_NP_YOY": reports[last]["net_profit"] / reports[prior]["net_profit"] - 1,
        }
        self._features(sid, signal, result, bars[-1], expected)

    def _features(self, sid: str, signal: str, result: dict, bar: dict, expected: dict | None) -> None:
        result["factors"] = []
        pred = result["prediction"]

        def bound_row(rows: list[dict], code: str) -> dict:
            return _one(
                (
                    r
                    for r in rows
                    if r["trial"] == pred["trial"]
                    and r["fold"] == pred["fold"]
                    and r["plugin"] == pred["model"]
                    and all(r[k] == pred[k] for k in ("output", "fit_through", "selection_through"))
                ),
                code,
            )

        binding = bound_row(self.features, "FEATURE_BINDING")
        state = bound_row(self.states, "MODEL_STATE")
        digest = hashlib.sha256(state["state_json"].encode()).hexdigest()
        frozen = json.loads(state["state_json"])
        tokens = json.loads(binding["feature_names"])
        # Pre-project security_score releases did not yet carry an explicit grain.
        grain = frozen.get("entity_kind", "security" if "entity_kind" not in pred else None)
        _require(
            state["state_sha256"] == digest
            and pred.get("state_sha256", digest) == digest
            and state["plugin_version"] == binding["plugin_version"]
            and frozen["plugin"] == pred["model"]
            and frozen["output"] == pred["output"]
            and grain == "security"
            and frozen["feature_names"] == tokens,
            "MODEL_STATE",
        )
        result["model_state"] = {k: v for k, v in state.items() if k != "state_json"}
        raw = {f"d1:{field}": bar.get(field) for field in ("open", "close", "volume")}
        names = {token for token in tokens if token not in raw}
        if expected is None:
            definitions = {d["name"]: d for d in self.definitions if "factor:" + d["name"] in names}
            result["factor_definitions"] = list(definitions.values())
            expected = dict.fromkeys(definitions)
        _require(
            {f"factor:{name}" for name in expected} == names and len(set(tokens)) == len(tokens),
            "FEATURE_BINDING",
        )
        result["raw_features"] = {k: raw[k] for k in tokens if k in raw}
        result["feature_binding"] = binding
        for name, value in expected.items():
            factor = _one(
                (
                    r
                    for r in self.values
                    if r["sid"] == sid
                    and r["name"] == name
                    and r["signal_at"] == signal
                    and r["available_at"] <= signal
                ),
                "FACTOR_NOT_UNIQUE",
            )
            _require(
                value is None or (factor["value"] is not None
                and math.isclose(factor["value"], value, rel_tol=1e-12, abs_tol=1e-12)),
                "FACTOR_MISMATCH",
            )
            result["factors"].append(factor)

    def _exit(self, fill: dict, prior: list[dict], orders: list[dict] | None, reason: str) -> dict:
        """Prove a liquidation from the actual account's fills and split events."""
        sid = fill["sid"]
        held = 0.0
        seen = set()
        ids = []
        splits = [(e["at"], e["splits"][sid]) for e in self.task["events"]
                  if sid in e.get("splits", {}) and e["at"] <= fill["at"]]
        for previous in prior:
            if previous["sid"] != sid:
                continue
            key, at = previous["fill_id"], previous["at"]
            _require(previous["row_trace"]["complete"] and at < fill["at"]
                     and key not in seen and previous["side"] in ("buy", "sell"), "POSITION_HISTORY")
            seen.add(key)
            ids.append(key)
            quantity = previous["quantity"]
            _require(math.isfinite(quantity) and quantity > 0, "POSITION_HISTORY")
            for event_at, ratio in splits:
                if at < event_at:
                    quantity *= ratio
            held += quantity if previous["side"] == "buy" else -quantity
            _require(held >= -1e-12, "POSITION_HISTORY")
        _require(held > 0 and math.isclose(held, fill["quantity"], rel_tol=0, abs_tol=1e-12),
                 "POSITION_MISMATCH")
        _require(bool(fill["order_id"]), "SELL_ORDER")
        if orders is not None:
            order = _one((o for o in orders if o["order_id"] == fill["order_id"]), "SELL_ORDER")
            _require(all(order[k] == fill[k] for k in ("sid", "side", "at", "target_at", "target_id"))
                     and order["filled_quantity"] == fill["quantity"], "SELL_ORDER")
        return dict(reason=reason, position_before=held, prior_fill_ids=ids, order_id=fill["order_id"])

    def _signal(self, fill: dict, result: dict, model: str, liquidation: bool,
                prior: list[dict], orders: list[dict] | None) -> None:
        sid, when = fill["sid"], fill["target_at"]
        group = [
            p for p in self.predictions if p["model"] == model and p["signal_at"] == when
            and (p["entity_kind"] == "security" if "entity_kind" in p else p["output"] == "security_score")
        ]
        candidates = [p for p in group if p["sid"] == sid]
        if liquidation and not candidates:
            # The pinned model must still explain this decision's cross-section.
            _require(any(p["is_oos"] == 1 and p["available_at"] == when
                         and max(p["fit_through"], p["selection_through"]) < when
                         and p["score"] is not None and math.isfinite(p["score"]) for p in group),
                     "NO_SIGNALS")
            known = _visible(self.members, sid, "start", when)
            _require(bool(known), "MEMBERSHIP")
            active = [r for r in known.values() if not r["end_excl"] or when < r["end_excl"]]
            if active:
                result["membership"] = _one(active, "MEMBERSHIP")
                reason = "NO_PREDICTION"
            else:
                result["membership"] = max(known.values(), key=lambda r: r["end_excl"])
                reason = "NON_MEMBER"
            result["project"] = self.project
            result["exit"] = self._exit(fill, prior, orders, reason)
            return
        pred = _one(candidates, "PREDICTION_NOT_UNIQUE")
        _require(
            pred["is_oos"] == 1
            and (bool(self.project) or pred["selected"] == 1)
            and pred["available_at"] == when
            and max(pred["fit_through"], pred["selection_through"]) < when
            and (liquidation if pred["score"] is None else math.isfinite(pred["score"])),
            "PREDICTION_TIMING",
        )
        result["prediction"] = pred
        self._sources(sid, when, result)
        if pred["score"] is None:
            result["exit"] = self._exit(fill, prior, orders, "MISSING_SCORE")

    def trace(self, fill: dict, result: dict, prior: list[dict], orders: list[dict] | None) -> None:
        sid, at = fill["sid"], fill["at"]
        did = fill.get("target_id")
        _require(bool(did), "NO_DECISION_ID")
        decision = _one(
            (r for r in self.decisions if r["decision_id"] == did),
            "DECISION_NOT_UNIQUE",
        )
        when = decision["at"]
        _require(
            fill["target_at"] == when < at and decision["purpose"] == "decision",
            "DECISION_TIMING",
        )
        earliest = decision.get("earliest_execution_at")
        _require(not earliest or earliest <= at, "EARLY_EXECUTION")
        target = _one((r for r in self.task["targets"] if r.get("target_id") == did), "NO_TARGET")
        weight = target["weights"].get(sid, 0)
        _require(
            target["at"] == when
            and weight == json.loads(decision["weights"]).get(sid, 0)
            and (fill["side"] != "buy" or weight > 0),
            "TARGET_MISMATCH",
        )
        result["decision"] = decision
        version = _one(
            (v for v in self.versions if v["strategy_version"] == decision["strategy_version"]),
            "STRATEGY_VERSION",
        )
        _require(
            version["selection_through"]
            <= version.get("frozen_at", version["selection_through"])
            < when
            and version["signal"].startswith("model:"),
            "STRATEGY_TIMING",
        )
        result["strategy"] = version
        model = version["signal"].split(":", 1)[1]
        result["model_sha"] = self.model_sha
        result["factor_sha"] = self.factor_sha
        result["datasets"] = self.datasets
        liquidation = bool(self.project) and fill["side"] == "sell" and weight == 0
        self._signal(fill, result, model, liquidation, prior, orders)
        prints = [r for r in self.execution if r["sid"] == sid and r["open_at"] == at]
        if self.project and prints:
            _require(len({(r["execution_open"], r["open_available_at"]) for r in prints}) == 1,
                     "EXECUTION_NOT_UNIQUE")
            prints = [min(prints, key=lambda r: r["available_at"])]
        execution = _one(prints, "EXECUTION_NOT_UNIQUE")
        event = _one((e for e in self.task["events"] if e["at"] == at), "NO_EVENT")
        if "open_available_at" in execution or self.sessions is not self.bars:
            _require(
                bool(execution.get("open_available_at")) and execution["open_available_at"] <= at,
                "EXECUTION_CLOCK",
            )
        price = execution.get("execution_open", execution["open"])
        _require(
            event["prices"][sid] == price == fill["price"],
            "EXECUTION_PRICE",
        )
        result["execution"] = {
            k: execution[k]
            for k in (
                "sid",
                "bar_end",
                "available_at",
                "open_at",
                "open",
                "execution_open",
                "open_available_at",
            )
            if k in execution
        }
        result.update(complete=True, reason=None)


def enrich(root: Path, task: dict, status: dict) -> list[dict]:
    """Preserve ledger fills. Missing or ambiguous public evidence yields an explicit gap."""
    fills = status.get("fills", [])
    if not fills:
        return []
    try:
        _require(
            status.get("strategy_sha", task["strategy_sha"]) == task["strategy_sha"],
            "STALE_STRATEGY",
        )
        snapshot = _Snapshot(root, task)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        reason = str(exc) if isinstance(exc, (_Gap, ArtifactError)) else "INVALID_INPUT"
        return [dict(f, row_trace={"complete": False, "reason": reason}) for f in fills]
    results = []
    for fill in fills:
        row = {
            "complete": False,
            "account_id": status.get("account_id"),
            "strategy_sha": task["strategy_sha"],
        }
        try:
            snapshot.trace(fill, row, results, status.get("orders"))
        except _Gap as exc:
            row["reason"] = str(exc)
        except (KeyError, TypeError, ValueError, ZeroDivisionError, AttributeError):
            row["reason"] = "INVALID_ROW"
        results.append(dict(fill, row_trace=row))
    return results
