"""Run a Studio candidate in a private search workspace, with no decision evaluation."""

from __future__ import annotations

import contextlib
import io
import json
import math
import tempfile
from dataclasses import replace
from pathlib import Path

from factorlab.io.artifacts import describe, read_rows
from factorlab.jobs.registry import digest
from factorlab.project import Project, safe
from factorlab.runs import Run
from factorlab.workflow import Research

from .assistant import scope
from .hypotheses import spec, store


def candidate(options: dict, config: dict, context: dict) -> tuple[str, dict]:
    """Enumerate unpinned parameter choices without touching process-global random state."""
    plugin = config["params"]["plugin"]
    catalog = options["catalog"][config["layer"]]
    spec = next(item for item in catalog if item["id"] == plugin)
    values = {}
    index = context["index"]
    for key, domain in sorted(spec["choices"].items()):
        if key in context["proposal"] or key in config["params"]:
            given = context["proposal"].get(key, config["params"].get(key))
            values[key] = next(v for v in domain if v == given)
        else:
            default = spec["params"][key]
            others = [v for v in domain if v != default]
            others.sort(key=lambda v: digest([config["seed"], key, v]))
            index, offset = divmod(index, len(domain))
            values[key] = [default, *others][offset]
    return plugin, values


def _evaluate(flow: Research, run: Run, layer: str, name: str, params: dict) -> Path:
    project = flow.project
    if layer == "L2":
        factor = project.factors[name]
        selected = replace(factor, default_params={**factor.default_params, **params})
        return flow.mine({name: selected})
    factors = run.release("factor")
    if layer == "L3":
        model = project.models[name]
        selected = replace(model, default_params={**model.default_params, **params})
        return flow.train(factors, {name: selected})
    rule = project.rules[name]
    selected = replace(rule, params={**rule.params, **params})
    strategy, _ = flow.strategy(factors, run.release("model"), {name: selected})
    return strategy


def _neg_mse(path: Path, doc: dict, name: str) -> tuple[float, dict]:
    """Score selected search predictions with labels known by the fold cutoff."""

    def rows(table):
        return read_rows(path, table, expected_sha=doc["release_sha256"])

    def finite(v):
        return type(v) in (int, float) and math.isfinite(v)

    ends = [r["as_of"] for r in rows("fold") if r["fold"] == "search"]
    if len(ends) != 1:
        raise ValueError("NO_SCORE")
    actual = {
        (r["sid"], r["signal_at"]): r["value"]
        for r in rows("label_value")
        if r["fold"] == "search"
        and r["stage"] == "score"
        and r["usable"] == 1
        and r["label_known_at"]
        and r["label_known_at"] <= ends[0]
        and finite(r["value"])
    }
    residuals = []
    for r in rows("prediction"):
        if (
            r["model"] != name
            or r["selected"] != 1
            or r["fold"] != "search"
            or not finite(r["score"])
        ):
            continue
        y = actual.get((r["sid"], r["signal_at"]))
        if y is not None:
            residuals.append((r["score"] - y) ** 2)
    if not residuals:
        raise ValueError("NO_SCORE")
    return -math.fsum(residuals) / len(residuals), dict(
        kind="neg_mse",
        definition="-mean((score-label)^2) on search fold score labels",
        fold="search",
        stage="score",
        n_obs=len(residuals),
    )


def _result(
    path: Path,
    artifact: str,
    options: dict,
    config: dict,
    name: str,
    params: dict,
    metric: str,
    design: dict | None = None,
) -> dict:
    """Recover scores from the verified release, never solely from a worker receipt."""
    doc = describe(path)
    if tuple(Path(artifact).parts[-3:]) != (doc["kind"], doc["name"], doc["version"]) or any(
        options["releases"].get("{kind}/{name}/{version}".format(**ref)) != ref["release_sha256"]
        for ref in doc["inputs"] + doc["roots"]
    ):
        raise ValueError("TRIAL_MISMATCH")
    metrics = dict(
        scope="search",
        params=params,
        plugin=name,
        metric=metric,
        inputs=options["releases"],
        config_sha256=digest(config),
        release_sha256=doc["release_sha256"],
    )
    if design:
        metrics.update(
            plugin_version=design["plugin"]["version"], spec_sha256=digest(design["spec"])
        )
    if metric == "neg_mse":
        score, metrics["metric_detail"] = _neg_mse(path, doc, name)
    else:
        rows = read_rows(path, "metric", expected_sha=doc["release_sha256"])
        (score,) = [m["value"] for m in rows if m.get("name", m.get("metric")) == metric]
    if score is None or not math.isfinite(score):
        raise ValueError("NO_SCORE")
    return dict(score=score, metrics=metrics, label=name, artifact=artifact)


def evaluate(
    state: Path, project: Project, run: Run, options: dict, config: dict, context: dict
) -> dict:
    name, params = candidate(options, config, context)
    version = digest([run.summary["run_id"], config, context["run_id"], context["index"], params])
    layer = config["layer"]
    kind, collection, metric = {
        "L2": ("factor", "factors", "mean_rank_ic"),
        "L3": ("model", "models", "mean_rank_ic"),
        "L4": ("strategy", "strategies", "total_return"),
    }[layer]
    group = {"L2": "factors", "L3": "models", "L4": "rules"}[layer]
    design = None
    if name not in getattr(project, group):
        design = store.resolve_plugin(
            state,
            layer,
            name,
            available_features=project.research["features"],
            project_id=options["project_id"],
        )
        entry = next((item for item in options["catalog"][layer] if item["id"] == name), None)
        if (
            design is None
            or design["input_sha256"] != spec.inputs(project, options, layer)[1]
            or design["skill_sha256"] != scope.skill(layer)["sha256"]
            or design["plugin"] != entry
        ):
            raise ValueError("INVALID_PLUGIN")
        plugin = spec.build_plugin(layer, name, entry["version"], design["spec"])
        project = replace(project, **{group: {**getattr(project, group), name: plugin}})
        metric = design["metric"]
    elif layer == "L3" and project.models[name].entity_kind == "market":
        metric = "market_ic"
    relative = ("published", kind, collection, version)
    artifact = Path("search", version, *relative).as_posix()
    root = safe(state, "search")
    root.mkdir(exist_ok=True)
    final = safe(root, version)
    if not final.exists():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            base = Path(tmp)
            source = project.config["source"]["id"]
            reports = next(
                (
                    run.root / key
                    for key in run.summary["releases"]
                    if key.startswith(f"dataset/{source}_reports/")
                ),
                None,
            )
            bound = replace(project, research={**project.research, "seed": config["seed"]})
            flow = Research(
                bound, base, version, run.release("dataset", source), reports, search_only=True
            )
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                result = _evaluate(flow, run, layer, name, params)
            record = _result(result, artifact, options, config, name, params, metric, design)
            (base / "result.json").write_text(json.dumps(record, allow_nan=False), encoding="utf-8")
            base.rename(final)
    record = json.loads(safe(final, "result.json").read_bytes())
    path = safe(final, *relative)
    verified = _result(path, artifact, options, config, name, params, metric, design)
    if digest(record) != digest(verified):
        raise ValueError("TRIAL_MISMATCH")
    return verified
