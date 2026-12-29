"""Project composition root. Every research layer starts with frozen public inputs."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Iterator

from .io.artifacts import describe, read_rows
from .io.causal import format_instant, parse_instant
from .production import publish_daily
from .api import DailyData
from .project import Project
from .scaffold import ProjectError
from .six.archive import archive, bundle
from .six.checkpoint import ReplayJournal


@contextmanager
def _stage(failure: str) -> Iterator[None]:
    # Do not pass through exceptions, tracebacks or arbitrary messages from business code.
    try:
        yield
    except ImportError:
        raise ProjectError("DEPENDENCY_MISSING") from None
    except (Exception, SystemExit):
        raise ProjectError(failure) from None


def _complete(path: Path, count: int) -> None:
    rows = read_rows(path, "trial", columns=["status"])
    if len(rows) != count or any(r["status"] != "completed" for r in rows):
        raise ValueError("INCOMPLETE_TRIALS")


def _pricing(data: Path, benchmark: str, before: str | None = None) -> tuple[dict, dict]:
    """Use the execution print at each open, adjusted for splits only as they occur."""
    quotes, splits = {}, {}
    for r in read_rows(data, "execution", columns=["sid", "open_at", "execution_open", "split_ratio"]):
        at, sid = r["open_at"], r["sid"]
        if before is not None and at >= before:
            continue
        if sid == benchmark:
            quotes[at] = r["execution_open"]
        if r["split_ratio"] != 1:
            splits.setdefault(at, {})[sid] = r["split_ratio"]
    if not quotes:
        raise ProjectError("INVALID_BENCHMARK")
    opening = min(quotes)
    nav = {}
    shares = 1.0
    for at in sorted(quotes):
        if at != opening:
            shares *= splits.get(at, {}).get(benchmark, 1.0)
        nav[at] = quotes[at] * shares / quotes[opening]
    return nav, splits


@dataclass(frozen=True, slots=True)
class Research:
    """A workspace for one run or one isolated Studio trial."""

    project: Project
    base: Path
    version: str
    prices: Path
    reports: Path | None
    search_only: bool = False
    days: tuple[str, ...] = field(init=False)
    domain: dict = field(init=False)

    def __post_init__(self) -> None:
        grid = read_rows(self.prices, "sessions", columns=["bar_end"])
        days = sorted(r["bar_end"] for r in grid)
        config = self.project.research
        if config["decision_end"] + config["horizon"] >= len(days):
            raise ProjectError("INSUFFICIENT_SESSIONS")
        meta = next(t for t in describe(self.prices)["tables"] if t["name"] == "bars")
        object.__setattr__(self, "domain", meta["domain"])
        object.__setattr__(self, "days", tuple(days))

    @property
    def output(self) -> Path:
        return self.base / "published"

    def _common(self, budget: int) -> dict:
        return dict(work_dir=self.base / "slices", out_root=self.output, version=self.version,
                    domain=self.domain, horizon=self.project.research["horizon"],
                    budget=budget, seed=self.project.research["seed"])

    def mine(self, plugins: dict) -> Path:
        if self.reports is None and any("reports" in p.requires for p in plugins.values()):
            raise ProjectError("MISSING_REQUIRED_INPUT")
        with _stage("MINING_FAILED"):
            from .mining.pipeline import MiningFold, run_mining

            days, config = self.days, self.project.research
            end = config["search_end" if self.search_only else "decision_end"]
            as_of = days[end] if self.search_only else days[-1]
            # Include the last eligible session without accepting later revisions.
            end_excl = format_instant(parse_instant(as_of) + timedelta(microseconds=1))
            fold = MiningFold("signals", days[0], days[config["warmup"]], days[end], end_excl, as_of)
            factors = run_mining(self.prices, self.reports, name="factors", registry=plugins,
                                 run_id="factors", folds=[fold], **self._common(len(plugins)))
            _complete(factors, len(plugins))
            return factors

    def train(self, factors: Path, plugins: dict) -> Path:
        with _stage("TRAINING_FAILED"):
            from .training.pipeline import TrainingFold, run_training
            from .training.plugins import model_from_json

            days, config = self.days, self.project.research
            start, end = config["search_start"], config["search_end"]
            first, last = config["decision_start"], config["decision_end"]
            warmup = days[config["warmup"]]
            folds = [TrainingFold("search", warmup, days[start - 1], days[start - 1],
                                  days[start], days[end], days[end])]
            if not self.search_only:
                folds.append(TrainingFold("decision", warmup, days[end], days[end],
                                          days[first], days[last], days[-1]))
            models = run_training(self.prices, factors, name="models", registry=plugins,
                                  run_id="models", features=config["features"], folds=folds,
                                  **self._common(len(plugins)))
            _complete(models, len(plugins))
            predictions = read_rows(models, "prediction", columns=["model", "fold", "score"])
            scored = {(r["model"], r["fold"]) for r in predictions if r["score"] is not None}
            if scored != {(model, fold.fold) for model in plugins for fold in folds}:
                raise ValueError("MISSING_PREDICTIONS")
            states = read_rows(models, "model_state", columns=["state_json"])
            if len(states) != len(folds) * len(plugins):
                raise ValueError("MISSING_STATE")
            for row in states:
                model_from_json(row["state_json"], registry=plugins)
            return models

    def strategy(self, factors: Path, models: Path, rules: dict) -> tuple[Path, Path | None]:
        cutoff = self.days[self.project.research["search_end"]] if self.search_only else None
        prices, splits = _pricing(self.prices, self.project.replay["benchmark"], cutoff)
        with _stage("STRATEGY_FAILED"):
            from .simulation import replay
            from .strategy import FoldWindow, ReplayConfig, StrategyCandidate, run_strategy

            days, config = self.days, self.project.research
            binding = {name: describe(path)["release_sha256"] for name, path in
                       (("prices", self.prices), ("factors", factors), ("models", models))}
            journal = ReplayJournal(self.base / "private" / "evaluations.sqlite", binding, replay)
            candidates = [
                StrategyCandidate(name, name, signal=config["signal"], params=rule.params,
                                  hypothesis=name, seed=config["seed"],
                                  implementation=self.project.project_sha256 + "@" + rule.version)
                for name, rule in rules.items()
            ]

            def window(label: str) -> FoldWindow:
                start, end = days[config[label + "_start"]], days[config[label + "_end"]]
                return FoldWindow(label, label, start, end, end, days[0])

            result = run_strategy(
                root=self.output, name="strategies", version=self.version, dataset=self.prices,
                factor=factors, model=models, candidates=candidates, work_dir=self.base / "slices",
                replay=journal, search_folds=[window("search")],
                decision_folds=[] if self.search_only else [window("decision")],
                config=ReplayConfig(**self.project.replay, price_col="execution_open",
                                    benchmark_nav=prices, splits_by_at=splits),
                registry={name: rule.decide for name, rule in rules.items()},
            )
            if any(t["status"] == "failed" for t in result.trials):
                raise ValueError("FAILED_STRATEGY")
            if self.search_only:
                return result.path, None
            request, report = bundle(result.path, journal)
            book = archive(self.output, result.path, request, report, name="ledger",
                           version=self.version, capability="paper_replay")
            return result.path, book


def publish_run(base: Path, project: Project, source: DailyData, run_id: str) -> dict:
    """Run the explicitly registered plugins and return their exact public release pins."""
    root = base / "published"
    d1, d2 = publish_daily(root, source)
    flow = Research(project, base, run_id, d1, d2)
    factors = flow.mine(project.factors)
    models = flow.train(factors, project.models)
    strategy, ledger = flow.strategy(factors, models, project.rules)
    releases = {path.relative_to(root).as_posix(): describe(path)["release_sha256"]
                for path in (d1, d2, factors, models, strategy, ledger) if path is not None}
    return dict(releases=releases, fills=len(read_rows(ledger, "fill", columns=["seq"])))
