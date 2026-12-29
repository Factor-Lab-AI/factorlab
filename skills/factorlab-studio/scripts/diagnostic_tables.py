"""Derive evidence only from the pinned public tables of an isolated Studio."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
import json
import math

from verify_project import Failure, SHA256, Studio, require


def _pin(api: Studio, prefix: str) -> str:
    pins = [value for key, value in api.options["releases"].items() if key.startswith(prefix + "/")]
    require(len(pins) == 1 and bool(SHA256.fullmatch(pins[0])), "WRONG_RELEASE", "diagnosis")
    return pins[0]


def _number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def maturity(api: Studio, model: str | None) -> tuple[dict, dict]:
    """Count only fit labels. Scores and plugin-specific post-filtering are not fit inputs."""
    registered = api.options["plugins"]["models"]
    if model is None:
        require(len(registered) == 1, "AMBIGUOUS_MODEL", "maturity")
        model = registered[0]
    require(model in registered, "UNKNOWN_MODEL", "maturity")
    pin = _pin(api, "model")
    specs = api.table(pin, "label_spec")
    require(len(specs) == 1 and specs[0]["name"] == "forward_open", "LABEL_SPEC_MISMATCH", "maturity")
    horizon = specs[0]["horizon"]
    require(type(horizon) is int and horizon > 0, "INVALID_HORIZON", "maturity")
    bindings = api.table(pin, "feature_binding")
    labels = api.table(pin, "label_value")
    counts, folds = {}, {}
    # One missing opening may invalidate both an entry and an exit in several folds.
    gaps: dict[tuple[str, str], list[str]] = {}
    for fold in ("search", "decision"):
        matches = [b for b in bindings if b["plugin"] == model and b["fold"] == fold]
        require(len(matches) == 1 and matches[0]["entity_kind"] == "security", "MODEL_BINDING", "maturity")
        binding = matches[0]
        fit = [r for r in labels if r["fold"] == fold and r["stage"] == "fit"]
        require(len({(r["signal_at"], r["sid"]) for r in fit}) == len(fit) > 0, "FIT_LABELS", "maturity")
        reasons = Counter()
        examples = {}
        for row in sorted(fit, key=lambda r: (r["signal_at"], r["sid"])):
            reason = row["reason"]
            require(reason in ("OK", "MISSING_ENTRY", "MISSING_EXIT", "UNMATURED")
                    and row["usable"] == int(reason == "OK"), "LABEL_MISMATCH", "maturity")
            if reason == "OK":
                require(_number(row["value"]) and row["signal_at"] < row["entry_at"] < row["exit_at"]
                        <= row["label_known_at"] <= binding["fit_through"], "LABEL_TIMING", "maturity")
            else:
                require(row["value"] is None, "LABEL_MISMATCH", "maturity")
                examples.setdefault(reason, {k: row[k] for k in ("sid", "signal_at", "entry_at", "exit_at")})
                if reason != "UNMATURED":
                    opening = row["entry_at" if reason == "MISSING_ENTRY" else "exit_at"]
                    require(isinstance(opening, str) and bool(opening), "LABEL_TIMING", "maturity")
                    involved = gaps.setdefault((opening, row["sid"]), [])
                    if fold not in involved:
                        involved.append(fold)
            reasons[reason] += 1
        require(binding["n_train"] == reasons["OK"], "TRAIN_COUNT_MISMATCH", "maturity")
        counts[fold] = dict(n_train=reasons["OK"], missing_entry=reasons["MISSING_ENTRY"],
                            missing_exit=reasons["MISSING_EXIT"], unmatured=reasons["UNMATURED"])
        folds[fold] = dict(fit_through=binding["fit_through"], fit_rows=len(fit), examples=examples)
    gap_opens = [dict(sid=sid, open_at=at, folds=affected) for (at, sid), affected in sorted(gaps.items())]
    return counts, dict(model=model, horizon=horizon, folds=folds, model_release=pin, gap_opens=gap_opens)


def _exclusion(sessions: list[dict], rows: list[dict], selected: str | None) -> tuple[str, str]:
    """Resolve membership revisions as of each close, including adjacent re-entry intervals."""
    try:
        instant = datetime.fromisoformat(selected) if selected is not None else None
    except ValueError:
        raise Failure("INVALID_EXCLUSION_TIME", "exit") from None
    require(instant is None or instant.tzinfo is not None, "INVALID_EXCLUSION_TIME", "exit")
    # Studio publishes instants in the same fixed-width UTC format. Only the caller's filter may use an offset.
    history = sorted(rows, key=lambda row: row["available_at"])
    previous = set()
    events = []
    for session in sessions:
        at = session["bar_end"]
        visible = {r["start"]: r["end_excl"] for r in history if r["available_at"] <= at and r["start"] <= at}
        active = {start for start, end in visible.items() if end is None or at < end}
        if previous and not active and (instant is None or datetime.fromisoformat(at) == instant):
            events.append((at, max(visible[k] for k in previous)))
        previous = active
    require(bool(events), "EXIT_NOT_FOUND", "exit")
    require(len(events) == 1, "AMBIGUOUS_EXIT", "exit")
    return events[0]


def _liquidation(rows: list[dict], prints: list[dict], sid: str, opening: str, decision: dict) -> tuple[dict, dict]:
    """Rebuild quantities in event order. Splits take effect before executions at the same open."""
    trades = {}
    seen = set()
    for row in rows:
        if row["sid"] != sid or row["at"] > opening:
            continue
        trade = json.loads(row["detail"])
        at = row["at"]
        require(trade["sid"] == sid and trade["at"] == at and trade["target_id"] == row["decision_id"]
                and trade["side"] in ("buy", "sell") and _number(trade["quantity"]) and trade["quantity"] > 0
                and at not in trades and trade["fill_id"] not in seen, "FILL_MISMATCH", "exit")
        trades[at] = trade
        seen.add(trade["fill_id"])
    require(opening in trades, "EXIT_FILL_MISSING", "exit")
    sale = trades[opening]
    require(sale["side"] == "sell" and sale["target_id"] == decision["decision_id"]
            and sale["target_at"] == decision["at"], "EXIT_DECISION_MISMATCH", "exit")
    quotes = [p for p in prints if p["sid"] == sid and p["open_at"] <= opening]
    by_open = {p["open_at"]: p for p in quotes}
    require(len(by_open) == len(quotes) and trades.keys() <= by_open.keys(), "EXECUTION_MISSING", "exit")
    held = 0.0
    prior, splits = [], []
    for at, event in sorted(by_open.items()):
        ratio = event["split_ratio"]
        require(_number(ratio) and ratio > 0, "INVALID_SPLIT", "exit")
        if held and ratio != 1:
            splits.append(dict(at=at, ratio=ratio, before=held, after=held * ratio))
            held *= ratio
        if at not in trades:
            continue
        fill = trades[at]
        require(_number(fill["price"]) and fill["price"] == event["execution_open"] > 0
                and _number(fill["fill_price"]) and fill["fill_price"] > 0
                and _number(fill["fee"]) and fill["fee"] >= 0, "EXECUTION_MISMATCH", "exit")
        if at != opening:
            held += fill["quantity"] if fill["side"] == "buy" else -fill["quantity"]
            require(held >= 0, "POSITION_HISTORY", "exit")
            prior.append(dict(at=at, side=fill["side"], quantity=fill["quantity"], fill_id=fill["fill_id"],
                              decision_id=fill["target_id"], position_after=held))
    require(held > 0 and abs(sale["quantity"] - held) <= 1e-12, "POSITION_HISTORY", "exit")
    details = dict(prior_quantity=held, prior_fills=prior, splits=splits, remaining_quantity=held - sale["quantity"],
                   execution_open=sale["price"], fill_price=sale["fill_price"], fee=sale["fee"])
    return sale, details


def member_exit(api: Studio, sid: str, excluded_at: str | None) -> tuple[dict, dict]:
    """Link a first excluded close to its decision and full sale at the following session open."""
    sources = api.options["plugins"]["source"]
    require(len(sources) == 1, "WRONG_RELEASE", "exit")
    data = _pin(api, "dataset/" + sources[0])
    strategy, simulation = _pin(api, "strategy"), _pin(api, "simulation")
    sessions = sorted(api.table(data, "sessions"), key=lambda row: row["bar_end"])
    membership = [r for r in api.table(data, "membership") if r["sid"] == sid]
    signal, end = _exclusion(sessions, membership, excluded_at)
    opening = next((r["open_at"] for r in sessions if r["open_at"] > signal), None)
    require(opening is not None, "NO_FOLLOWING_OPEN", "exit")
    targets = [r for r in api.table(strategy, "decision") if r["purpose"] == "decision" and r["at"] == signal]
    require(len(targets) == 1, "EXIT_DECISION_MISSING", "exit")
    decision = targets[0]
    require(decision["earliest_execution_at"] == opening and json.loads(decision["weights"]).get(sid, 0) == 0,
            "EXIT_DECISION_MISMATCH", "exit")
    sale, details = _liquidation(api.table(simulation, "fill"), api.table(data, "execution"), sid, opening, decision)
    details.update(end_excl=end, dataset_release=data, strategy_release=strategy, simulation_release=simulation)
    return dict(sid=sid, excluded_at=signal, decision_id=decision["decision_id"], sold_at=opening,
                quantity=sale["quantity"], fill_id=sale["fill_id"]), details
