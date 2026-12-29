"""Wire separately installable layers together on synthetic data only."""

from __future__ import annotations

from pathlib import Path

from factorlab.io.artifacts import describe, read_rows

from .archive import archive as _archive, bundle as _bundle
from .sample import DOMAIN, scenario


def _spec(name, event, fields, *, frequency="1d"):
    return dict(
        name=name,
        source=name,
        frequency=frequency,
        key=["sid", event, "available_at"],
        columns={k: dict(type=t, nullable=k in ("end_excl", "close")) for k, t in fields.items()},
        clock={"event": event, "known": "available_at"},
    )


def datasets(root: Path, *, version: str = "v1") -> tuple[Path, Path]:
    from factorlab.production import produce

    sample = scenario()

    def product(name):
        return dict(
            name=name,
            version=version,
            start="2023-01-01",
            end_excl="2026-01-01",
            refresh="session_close+4h",
            quality_policy="sample",
            **DOMAIN,
        )

    common = dict(sid="text", available_at="instant")
    bars = _spec(
        "bars",
        "bar_end",
        dict(
            **common,
            bar_end="instant",
            open_at="instant",
            open_available_at="instant",
            open="float64",
            close="float64",
            volume="int64",
            execution_open="float64",
            split_ratio="float64",
        ),
    )
    for name in ("open", "close", "execution_open"):
        bars["columns"][name].update(
            unit="USD/share", basis="raw" if name == "execution_open" else "initial_share"
        )
    bars["expected_sessions"] = [day[:10] for day in sample.days]
    bars["expected_symbols"] = list("ABCD")
    sessions = _spec(
        "sessions",
        "bar_end",
        dict(bar_end="instant", open_at="instant", available_at="instant"),
        frequency="event",
    )
    sessions["key"] = ["bar_end"]
    sessions["grain"] = "session"
    members = _spec(
        "membership",
        "start",
        dict(**common, start="instant", end_excl="instant"),
        frequency="event",
    )
    filings = _spec(
        "reports",
        "period_end",
        dict(**common, period_end="instant", net_profit="float64"),
        frequency="event",
    )
    d1 = produce(
        root,
        {"product": product("demo_quotes"), "tables": [bars, members, sessions]},
        {"bars": sample.bars, "membership": sample.members, "sessions": sample.sessions},
    )
    d2 = produce(
        root, {"product": product("demo_reports"), "tables": [filings]}, {"reports": sample.reports}
    )
    return d1, d2


def research(base: Path) -> tuple[Path, Path, Path, Path]:
    from factorlab.mining.pipeline import MiningFold, run_mining
    from factorlab.training.pipeline import TrainingFold, run_training

    root = base / "published"
    d1, d2 = datasets(root)
    days = scenario().days
    common = dict(
        work_dir=base / "slices",
        out_root=root,
        version="v1",
        domain=DOMAIN,
        horizon=1,
        budget=2,
        seed=7,
    )
    factors = run_mining(
        d1,
        d2,
        run_id="f01",
        name="demo_factors",
        folds=[
            MiningFold("f1", days[0], days[21], days[54], days[57], days[57]),
            MiningFold("f2", days[20], days[54], days[97], days[99], days[99]),
        ],
        **common,
    )
    model = run_training(
        d1,
        factors,
        run_id="m01",
        name="demo_models",
        folds=[
            TrainingFold("m1", days[21], days[56], days[56], days[57], days[77], days[77]),
            TrainingFold("m2", days[21], days[76], days[76], days[77], days[97], days[97]),
        ],
        **common,
    )
    return d1, d2, factors, model


def _pricing(d1: Path) -> tuple[dict, dict]:
    """Independent open prints and corporate actions from the D1 publication."""
    bars = read_rows(d1, "bars", columns=["sid", "open_at", "execution_open", "split_ratio"])
    quotes = {r["open_at"]: r["execution_open"] for r in bars if r["sid"] == "B"}
    first = quotes[min(quotes)]
    splits = {}
    for row in bars:
        if row["split_ratio"] != 1:
            splits.setdefault(row["open_at"], {})[row["sid"]] = row["split_ratio"]
    return {at: price / first for at, price in quotes.items()}, splits


def run(base: Path) -> tuple[Path, ...]:
    """Build two D releases, F, M, S and an auditable paper ledger in order."""
    from factorlab.simulation import replay
    from factorlab.strategy import (
        FoldWindow,
        ReplayConfig,
        StrategyCandidate,
        run_strategy,
    )

    root = base / "published"
    d1, d2, f, m = research(base)
    sample = scenario()
    days = sample.days
    benchmark, splits = _pricing(d1)
    from .checkpoint import ReplayJournal

    binding = {
        key: describe(path)["release_sha256"]
        for key, path in (("data", d1), ("factor", f), ("model", m))
    }
    journal = ReplayJournal(base / "private" / "evaluations.sqlite", binding, replay)
    (model,) = {r["model"] for r in read_rows(m, "prediction") if r["output"] == "security_score"}
    candidates = [
        StrategyCandidate(
            f"top-{n}",
            "rank_top_n",
            signal=f"model:{model}",
            params={"n": n, "max_weight": 0.65},
            parent_id=None if n == 1 else "top-1",
            hypothesis=f"Hold up to {n} highest scores",
            seed=7,
        )
        for n in (1, 2)
    ]
    run_strategy(
        root=root,
        name="demo_strategy",
        version="v1",
        dataset=d1,
        factor=f,
        model=m,
        candidates=candidates,
        work_dir=base / "slices",
        replay=journal,
        search_folds=[FoldWindow("s1", "search", days[57], days[76], days[76], days[0])],
        decision_folds=[FoldWindow("s2", "decision", days[77], days[98], days[98], days[0])],
        config=ReplayConfig(
            initial_cash=100000.0,
            fee_bps=3.0,
            slippage_bps=2.0,
            benchmark="B",
            price_col="execution_open",
            benchmark_nav=benchmark,
            splits_by_at=splits,
        ),
    )
    s = root / "strategy" / "demo_strategy" / "v1"
    request, result = _bundle(s, journal)
    b = archive(root, s, request, result)
    return d1, d2, f, m, s, b


def archive(root: Path, strategy: Path, request: dict, report: dict) -> Path:
    return _archive(root, strategy, request, report, name="demo_ledger", version="v1",
                    capability="synthetic_replay")
