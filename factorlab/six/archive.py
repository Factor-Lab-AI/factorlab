"""Bind a paper replay and its decision identifiers to a strategy release."""

from __future__ import annotations

from pathlib import Path

from factorlab.io.artifacts import describe


def bundle(strategy: Path, journal) -> tuple[dict, dict]:
    """Verify the selected decisions and archived replay against the strategy publication."""
    from .binding import evaluation_ref, verify_replay

    pin = describe(strategy)["release_sha256"]
    evaluation = evaluation_ref(strategy, pin)
    request, report = journal.completed(evaluation["request_id"])
    verify_replay(strategy, pin, evaluation, request, report)
    return request, report


def archive(root: Path, strategy: Path, request: dict, report: dict, *,
            name: str, version: str, capability: str) -> Path:
    """Persist the full response plus public series with exact decision identifiers."""
    import json

    from factorlab.io.artifacts import Table, publish, reference

    def encode(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)

    def link(fill):
        prior = [
            t
            for t in request["targets"]
            if t["at"] < fill["at"]
            and t.get("target_id") is not None
            and ("target_id" not in fill or t["target_id"] == fill["target_id"])
            and ("target_at" not in fill or t["at"] == fill["target_at"])
        ]
        if len(prior) != 1:
            raise ValueError("UNRESOLVED_DECISION")
        return prior[0]["target_id"]

    summary = {
        k: report.get(k)
        for k in ("total_return", "max_drawdown", "sharpe", "alpha", "excess_return")
    }
    tables = {
        "fill": Table(
            {"seq": "int64", "sid": "text", "at": "text", "decision_id": "text", "detail": "text"},
            ["seq"],
            [
                dict(seq=i, sid=r["sid"], at=r["at"], decision_id=link(r), detail=encode(r))
                for i, r in enumerate(report["fills"])
            ],
        ),
        "nav": Table(
            {"seq": "int64", "at": "text", "nav": "float64", "cash": "float64"},
            ["seq"],
            [{k: r[k] for k in ("seq", "at", "nav", "cash")} for r in report["nav"]],
        ),
        "metric": Table(
            {"name": "text", "value": "float64"},
            ["name"],
            [dict(name=k, value=v) for k, v in summary.items()],
        ),
        "replay": Table(
            {"id": "int64", "request": "text", "report": "text"},
            ["id"],
            [dict(id=1, request=encode(request), report=encode(report))],
        ),
    }
    return publish(
        root,
        kind="simulation",
        name=name,
        version=version,
        tables=tables,
        inputs=[reference(strategy, "strategy")],
        capabilities=[capability],
    )
