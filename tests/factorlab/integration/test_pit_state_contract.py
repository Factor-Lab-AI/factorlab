"""Business-project contract for feature-order state binding and traceability.

Review item 5: invalid FrozenModel feature order/subset must fail project
execution without touching artifacts/current, while a valid ordered model
publishes and traces with reloaded-state score reproduction.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from factorlab.io.artifacts import read_rows
from factorlab.project import load_project
from factorlab.runs import execute, verify
from factorlab.scaffold import ProjectError, create
from factorlab.six.trace import enrich
from factorlab.training.plugins import FrozenModel, model_from_json

TOKENS = ["factor:drift", "d1:close"]

_MODEL_SOURCE = '''"""Linear model with an explicitly published feature order."""

from __future__ import annotations

from statistics import fmean

from factorlab.api import FrozenModel, ModelPlugin

FEATURE_NAMES = __ORDER__


def fit(samples: list[dict], features: tuple[str, ...], params: dict, context: dict) -> FrozenModel:
    names = tuple(FEATURE_NAMES)
    means, scales, weights = [], [], []
    for index, name in enumerate(names):
        values = [
            row["features"][name]
            for row in samples
            if row["features"].get(name) is not None and row["label"] is not None
        ]
        means.append(fmean(values) if values else 0.0)
        scales.append(1.0)
        weights.append(0.1 * (index + 1))
    labels = [row["label"] for row in samples if row["label"] is not None]
    intercept = fmean(labels) if labels else 0.0
    return FrozenModel(
        "trend_score", "1.0", "security_score", "security", "forward_open_return",
        names, tuple(means), tuple(scales), tuple(weights), intercept, params,
    )


def predict(model: FrozenModel, rows: list[dict]) -> list[dict]:
    result = []
    for row in rows:
        score = model.intercept
        for index, name in enumerate(model.feature_names):
            value = row["features"].get(name)
            if value is not None:
                score += (
                    model.weights[index]
                    * (value - model.mean[index])
                    / model.scale[index]
                )
        result.append(dict(sid=row["sid"], signal_at=row["signal_at"], score=score, reason="OK"))
    return result


def build() -> ModelPlugin:
    return ModelPlugin(
        "trend_score", "1.0", "security_score", "security", "forward_open_return",
        "Configurable-order regression", {"ridge": 0.0}, fit, predict,
    )
'''


def _snapshot(base):
    return {
        path.relative_to(base).as_posix(): (
            path.stat().st_mtime_ns,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in base.rglob("*")
        if path.is_file()
    }


def _task_and_report(run):
    key, (sha, spec) = next(iter(run.plans().items()))
    task = {**spec, "strategy": key, "strategy_sha": sha}
    replay, = read_rows(run.release("simulation"), "replay")
    return task, json.loads(replay["report"])


def _write_model(root, order):
    path = root / "models/regression.py"
    path.write_text(
        _MODEL_SOURCE.replace("__ORDER__", repr(list(order))),
        encoding="utf-8",
    )


def test_invalid_feature_order_rejected_and_valid_two_feature_run_traces(tmp_path):
    root = tmp_path / "alpha"
    create(root)
    initial_project = load_project(root)
    initial_run = execute(initial_project)
    initial_task, initial_report = _task_and_report(initial_run)

    initial_rows = enrich(
        initial_run.root, initial_task, {"fills": initial_report["fills"]}
    )
    assert initial_rows
    assert all(row["row_trace"]["complete"] for row in initial_rows)
    initial_states = read_rows(initial_run.release("model"), "model_state")
    initial_plugin = initial_project.models["trend_score"]
    for row in initial_rows:
        trace = row["row_trace"]
        prediction = trace["prediction"]
        state = next(
            item for item in initial_states
            if item["fold"] == prediction["fold"]
            and item["trial"] == prediction["trial"]
        )
        reloaded = model_from_json(
            state["state_json"], registry=initial_project.models
        )
        features = dict(trace["raw_features"])
        for factor in trace["factors"]:
            features[f"factor:{factor['name']}"] = factor["value"]
        estimate, = initial_plugin.predict(
            reloaded,
            [{
                "sid": row["sid"],
                "signal_at": prediction["signal_at"],
                "features": features,
            }],
        )
        assert estimate["score"] == pytest.approx(prediction["score"], abs=1e-12)

    artifacts_dir = root / "artifacts"
    before = _snapshot(artifacts_dir)
    current_before = json.loads(
        (artifacts_dir / "current.json").read_text(encoding="utf-8")
    )
    initial_run_id = initial_run.summary["run_id"]
    assert current_before["run_id"] == initial_run_id

    config = root / "configs/research.toml"
    config_text = config.read_text(encoding="utf-8")
    old_line = 'features = ["factor:drift"]'
    new_line = 'features = ["factor:drift", "d1:close"]'
    assert old_line in config_text
    config.write_text(config_text.replace(old_line, new_line), encoding="utf-8")

    # Reordered feature names must be rejected before publishing anything.
    _write_model(root, ["d1:close", "factor:drift"])
    reordered = load_project(root)
    with pytest.raises(ProjectError) as caught:
        execute(reordered)
    code = str(caught.value).split(":", 1)[0]
    assert code in {"TRAINING_FAILED", "INVALID_MODEL_STATE", "MODEL_STATE"}, code
    assert _snapshot(artifacts_dir) == before
    assert json.loads((artifacts_dir / "current.json").read_text(encoding="utf-8")) == current_before
    assert verify(root).summary == initial_run.summary
    assert verify(root, initial_run_id).summary == initial_run.summary
    retraced = enrich(initial_run.root, initial_task, {"fills": initial_report["fills"]})
    assert retraced and all(row["row_trace"]["complete"] for row in retraced)

    # A subset of the published tokens must also be rejected without side effects.
    _write_model(root, ["factor:drift"])
    subset = load_project(root)
    with pytest.raises(ProjectError) as caught:
        execute(subset)
    code = str(caught.value).split(":", 1)[0]
    assert code in {"TRAINING_FAILED", "INVALID_MODEL_STATE", "MODEL_STATE"}, code
    assert _snapshot(artifacts_dir) == before
    assert json.loads((artifacts_dir / "current.json").read_text(encoding="utf-8")) == current_before
    assert verify(root).summary == initial_run.summary

    # The correctly ordered two-feature model publishes and becomes current.
    _write_model(root, TOKENS)
    valid_project = load_project(root)
    new_run = execute(valid_project)
    assert new_run.summary["run_id"] != initial_run_id
    current_new = json.loads(
        (artifacts_dir / "current.json").read_text(encoding="utf-8")
    )
    assert current_new["run_id"] == new_run.summary["run_id"]
    assert current_new["runs"][initial_run_id] == current_before["runs"][initial_run_id]
    assert verify(root).summary == new_run.summary
    assert verify(root, initial_run_id).summary == initial_run.summary

    states = read_rows(new_run.release("model"), "model_state")
    bindings = read_rows(new_run.release("model"), "feature_binding")
    assert states and bindings
    assert all(json.loads(row["feature_names"]) == TOKENS for row in states)
    assert all(json.loads(row["feature_names"]) == TOKENS for row in bindings)

    new_task, new_report = _task_and_report(new_run)
    traced = enrich(new_run.root, new_task, {"fills": new_report["fills"]})
    assert traced
    assert all(row["row_trace"]["complete"] for row in traced)
    plugin = valid_project.models["trend_score"]
    for row in traced:
        trace = row["row_trace"]
        prediction = trace["prediction"]
        state = next(
            item for item in states
            if item["fold"] == prediction["fold"]
            and item["trial"] == prediction["trial"]
        )
        reloaded = model_from_json(state["state_json"], registry=valid_project.models)
        assert isinstance(reloaded, FrozenModel)
        assert list(reloaded.feature_names) == TOKENS
        features = dict(trace["raw_features"])
        for factor in trace["factors"]:
            features[f"factor:{factor['name']}"] = factor["value"]
        estimate, = plugin.predict(
            reloaded,
            [{
                "sid": row["sid"],
                "signal_at": prediction["signal_at"],
                "features": features,
            }],
        )
        assert estimate["score"] == pytest.approx(prediction["score"], abs=1e-12)
