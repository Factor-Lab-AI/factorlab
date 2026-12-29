"""Regression tests for L3 model state feature-order binding.

Review item 5: a plugin's FrozenModel feature_names must match the published
feature tokens in order; reordered or subset states must fail the candidate
before any model release is published.
"""

from __future__ import annotations

import json

import pytest

from factorlab.io import artifacts
from factorlab.mining.pipeline import run_mining
from factorlab.training.features import feature_values
from factorlab.training.pipeline import run_training
from factorlab.training.plugins import (
    FrozenModel,
    ModelPlugin,
    model_from_json,
    model_plugins,
)
from tests.factorlab.unit.mining.synthetic import (
    DOMAIN,
    mining_folds,
    publish_demo,
    training_folds,
)

FEATURES = ["d1:close", "d1:volume"]


def _binding_model(name: str, *, mode: str) -> ModelPlugin:
    def fit(samples, feature_names, params, context=None):
        tokens = tuple(feature_names)
        if mode == "identity":
            names = tokens
        elif mode == "reordered":
            names = tuple(reversed(tokens))
        elif mode == "subset":
            names = tokens[:1]
        else:
            raise AssertionError(mode)
        weights = tuple(
            (0.25 * (index + 1)) * (-1.0 if index % 2 else 1.0)
            for index in range(len(names))
        )
        return FrozenModel(
            plugin=name,
            plugin_version="1.0",
            output="security_score",
            entity_kind="security",
            target="forward_open_return",
            feature_names=names,
            mean=tuple(0.0 for _ in names),
            scale=tuple(1.0 for _ in names),
            weights=weights,
            intercept=0.125,
            params=dict(params),
        )

    def predict(model, rows):
        result = []
        for row in rows:
            score = model.intercept
            for index, token in enumerate(model.feature_names):
                value = row["features"].get(token)
                if value is not None:
                    score += model.weights[index] * (value - model.mean[index]) / model.scale[index]
            result.append({
                "sid": row["sid"],
                "signal_at": row["signal_at"],
                "score": float(score),
                "reason": "OK",
            })
        return result

    return ModelPlugin(
        name=name,
        version="1.0",
        output="security_score",
        entity_kind="security",
        target="forward_open_return",
        description=f"{mode} feature-binding model",
        default_params={"ridge": 0.0},
        fit=fit,
        predict=predict,
    )


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return publish_demo(tmp_path_factory.mktemp("binding-demo") / "releases")


def _run(demo, tmp_path, *, registry, run_id: str, budget: int = 1, features=None):
    return run_training(
        demo.d1,
        None,
        registry=registry,
        work_dir=tmp_path / f"{run_id}-work",
        out_root=tmp_path / f"{run_id}-out",
        name="binding_models",
        version="1.0",
        domain=DOMAIN,
        folds=training_folds(demo.days),
        run_id=run_id,
        horizon=1,
        budget=budget,
        seed=11,
        features=FEATURES if features is None else features,
    )


def test_legal_order_frozen_model_publishes_with_matching_binding_and_reloads(
    demo, tmp_path
):
    plugin = _binding_model("ORDER_OK", mode="identity")
    registry = {plugin.name: plugin}
    release = _run(demo, tmp_path, registry=registry, run_id="order-ok")
    states = artifacts.read_rows(release, "model_state")
    bindings = artifacts.read_rows(release, "feature_binding")
    trials = artifacts.read_rows(release, "trial")
    assert states and bindings
    assert all(json.loads(row["feature_names"]) == FEATURES for row in states)
    assert all(json.loads(row["feature_names"]) == FEATURES for row in bindings)
    assert [(row["trial_id"], row["status"]) for row in trials] == [("trial_0", "completed")]
    bars = artifacts.read_rows(demo.d1, "bars")
    predictions = artifacts.read_rows(release, "prediction")
    checked = 0
    for state in states:
        reloaded = model_from_json(state["state_json"], registry=registry)
        assert isinstance(reloaded, FrozenModel)
        assert list(reloaded.feature_names) == FEATURES
        prediction = next(
            row for row in predictions
            if row["trial"] == state["trial"]
            and row["fold"] == state["fold"]
            and row["model"] == plugin.name
            and row["score"] is not None
        )
        features = feature_values(
            FEATURES,
            sid=prediction["sid"],
            signal_at=prediction["signal_at"],
            factor_rows=[],
            bar_rows=bars,
        )
        estimate, = plugin.predict(
            reloaded,
            [{
                "sid": prediction["sid"],
                "signal_at": prediction["signal_at"],
                "features": features,
            }],
        )
        assert estimate["score"] == pytest.approx(prediction["score"], abs=1e-12)
        checked += 1
    assert checked == len(states) >= 2


@pytest.mark.parametrize("mode", ["reordered", "subset"])
def test_reordered_or_subset_frozen_model_candidate_is_rejected(demo, tmp_path, mode):
    plugin = _binding_model(f"BAD_{mode.upper()}", mode=mode)
    work = tmp_path / "work"
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="NO_SUCCESSFUL_CANDIDATES"):
        run_training(
            demo.d1,
            None,
            registry={plugin.name: plugin},
            work_dir=work,
            out_root=out,
            name="bad_binding",
            version="1.0",
            domain=DOMAIN,
            folds=training_folds(demo.days),
            run_id=f"bad-{mode}",
            horizon=1,
            budget=1,
            seed=11,
            features=FEATURES,
        )
    published = sorted(out.rglob("*")) if out.exists() else []
    assert published == [], published
    state_path = work / "training" / f"bad-{mode}" / "rsi_state.json"
    assert state_path.exists()
    history = json.loads(state_path.read_text(encoding="utf-8"))["history"]
    assert len(history) == 1
    assert "INVALID_MODEL_STATE" in history[0]["failure"]


@pytest.mark.parametrize("mode", ["reordered", "subset"])
def test_mixed_registry_isolates_invalid_state_candidate_and_publishes_legal(
    demo, tmp_path, mode
):
    bad = _binding_model(f"BAD_{mode.upper()}", mode=mode)
    good = _binding_model("GOOD_MODEL", mode="identity")
    release = _run(
        demo,
        tmp_path,
        registry={bad.name: bad, good.name: good},
        run_id=f"mixed-{mode}",
        budget=2,
    )
    trials = artifacts.read_rows(release, "trial")
    assert [(row["trial_id"], row["plugin"], row["status"]) for row in trials] == [
        ("trial_0", bad.name, "failed"),
        ("trial_1", good.name, "completed"),
    ]
    assert "INVALID_MODEL_STATE" in trials[0]["failure"]
    predictions = artifacts.read_rows(release, "prediction")
    states = artifacts.read_rows(release, "model_state")
    bindings = artifacts.read_rows(release, "feature_binding")
    assert predictions and {row["model"] for row in predictions} == {good.name}
    assert {row["plugin"] for row in states} == {good.name}
    assert {row["plugin"] for row in bindings} == {good.name}
    assert all(json.loads(row["feature_names"]) == FEATURES for row in states)
    assert all(json.loads(row["feature_names"]) == FEATURES for row in bindings)


def test_default_plugins_preserve_token_order_and_reload_predictions(demo, tmp_path):
    factors = run_mining(
        demo.d1,
        demo.d2,
        work_dir=tmp_path / "mining-work",
        out_root=tmp_path / "mining-out",
        name="default_factors",
        version="1.0",
        domain=DOMAIN,
        folds=mining_folds(demo.days),
        run_id="default-mining",
        horizon=1,
        budget=2,
        seed=7,
    )
    tokens = ["factor:REPORT_NP_YOY", "factor:MOM_20"]
    release = run_training(
        demo.d1,
        factors,
        registry=None,
        work_dir=tmp_path / "training-work",
        out_root=tmp_path / "training-out",
        name="default_models",
        version="1.0",
        domain=DOMAIN,
        folds=training_folds(demo.days),
        run_id="default-training",
        horizon=1,
        budget=2,
        seed=7,
        features=tokens,
    )
    states = artifacts.read_rows(release, "model_state")
    bindings = artifacts.read_rows(release, "feature_binding")
    assert states and bindings
    assert all(json.loads(row["feature_names"]) == tokens for row in states)
    assert all(json.loads(row["feature_names"]) == tokens for row in bindings)
    predictions = artifacts.read_rows(release, "prediction")
    factor_rows = artifacts.read_rows(factors, "factor_value")
    bars = artifacts.read_rows(demo.d1, "bars")
    plugin = model_plugins()["linear_rank"]
    checked = 0
    for state in states:
        reloaded = model_from_json(state["state_json"])
        assert isinstance(reloaded, FrozenModel)
        assert list(reloaded.feature_names) == tokens
        if state["plugin"] != "linear_rank":
            continue
        prediction = next(
            row for row in predictions
            if row["trial"] == state["trial"]
            and row["fold"] == state["fold"]
            and row["model"] == "linear_rank"
            and row["score"] is not None
        )
        features = feature_values(
            tokens,
            sid=prediction["sid"],
            signal_at=prediction["signal_at"],
            factor_rows=factor_rows,
            bar_rows=bars,
        )
        estimate, = plugin.predict(
            reloaded,
            [{
                "sid": prediction["sid"],
                "signal_at": prediction["signal_at"],
                "features": features,
            }],
        )
        assert estimate["score"] == pytest.approx(prediction["score"], abs=1e-12)
        checked += 1
    assert checked >= 1
