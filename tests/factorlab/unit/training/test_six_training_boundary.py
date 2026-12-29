"""Public L3 contracts for frozen states, fit inputs and causal folds."""

import json
from dataclasses import replace

import pytest

from factorlab.training.pipeline import TrainingFold, run_training
from factorlab.training.plugins import model_from_json, model_plugins, model_state_json

FOLD = TrainingFold(
    fold="first",
    fit_start="2025-01-02T21:00:00Z",
    fit_through="2025-02-03T21:00:00Z",
    selection_through="2025-02-04T21:00:00Z",
    score_start="2025-02-05T21:00:00Z",
    score_end_excl="2025-02-07T21:00:00Z",
    as_of="2025-02-07T21:00:00Z",
)
SAMPLE = {
    "sid": "A",
    "signal_at": FOLD.fit_start,
    "features": {"x": 1.0},
    "label": 0.01,
}
MARKET = {"market_entity": "TEST"}


@pytest.mark.parametrize("text", ['{"plugin":', "[]"])
def test_reload_requires_a_complete_json_object(text):
    with pytest.raises(ValueError, match="^INVALID_MODEL_STATE$"):
        model_from_json(text)


@pytest.mark.parametrize(
    "field, value",
    [
        ("state_format", "future"),
        ("plugin_version", "unknown"),
        ("output", "security_score"),
        ("entity_kind", "security"),
        ("target", "forward_open_return"),
        ("feature_names", ["x", "x"]),
        ("mean", []),
        ("weights", [True, 1]),
        ("scale", [float("inf"), 1]),
        ("weights", [1]),
        ("scale", [0, 1]),
        ("intercept", False),
        ("intercept", float("nan")),
        ("params", []),
        ("entity", ""),
        ("entity", None),
    ],
)
def test_corrupt_frozen_market_state_cannot_be_scored(field, value):
    plugin = model_plugins()["market_timing"]
    rows = [{**SAMPLE, "features": {"x": 1, "y": 2}}]
    model = plugin.fit(rows, ("x", "y"), {}, MARKET)
    text = model_state_json(model)
    assert model_from_json(text) == model
    state = json.loads(text)
    state[field] = value
    with pytest.raises(ValueError, match="^INVALID_MODEL_STATE$"):
        model_from_json(json.dumps(state))


@pytest.mark.parametrize("name", ["linear_rank", "market_timing"])
def test_plugins_require_samples_and_finite_labels(name):
    plugin = model_plugins()[name]
    with pytest.raises(ValueError, match="^NO_TRAIN_SAMPLES$"):
        plugin.fit([], ("x",), {}, MARKET)
    with pytest.raises(ValueError, match="^INVALID_LABEL$"):
        plugin.fit(
            [SAMPLE, {**SAMPLE, "sid": "B", "label": float("nan")}], ("x",), {}, MARKET
        )


@pytest.mark.parametrize("ridge_lambda", [True, -0.01, float("inf")])
def test_rank_rejects_invalid_penalty(ridge_lambda):
    with pytest.raises(ValueError, match="^INVALID_LAMBDA$"):
        model_plugins()["linear_rank"].fit(
            [SAMPLE], ("x",), {"ridge_lambda": ridge_lambda}
        )


def test_plugins_require_distinct_features_and_a_market_identity():
    with pytest.raises(ValueError, match="^INVALID_FEATURES$"):
        model_plugins()["linear_rank"].fit([SAMPLE], ("x", "x"), {})
    with pytest.raises(ValueError, match="^MISSING_MARKET_ENTITY$"):
        model_plugins()["market_timing"].fit([SAMPLE], ("x",), {})


@pytest.mark.parametrize(
    "folds, error",
    [
        ([], "EMPTY_FOLDS"),
        ([FOLD, replace(FOLD, as_of="2025-02-08T00:00:00Z")], "DUPLICATE_FOLD"),
        ([replace(FOLD, fit_start="2025-01-02T21:00:00")], "INVALID_WINDOW"),
        ([replace(FOLD, selection_through=FOLD.score_start)], "INVALID_WINDOW"),
        ([replace(FOLD, score_start="2025-02-04T16:00:00-05:00")], "INVALID_WINDOW"),
        ([replace(FOLD, as_of=FOLD.score_start)], "INVALID_WINDOW"),
    ],
)
def test_bad_fold_stops_before_reading_or_materializing_data(tmp_path, folds, error):
    domain = {
        "market": "US",
        "id_space": "sid",
        "universe": "TEST",
        "calendar": "XNYS",
        "timezone": "UTC",
    }
    with pytest.raises(ValueError, match=f"^{error}$"):
        run_training(
            tmp_path / "absent",
            None,
            work_dir=tmp_path / "work",
            out_root=tmp_path / "out",
            name="test",
            version="1",
            domain=domain,
            folds=folds,
            run_id="bad-fold",
        )
    assert not list(tmp_path.iterdir())
