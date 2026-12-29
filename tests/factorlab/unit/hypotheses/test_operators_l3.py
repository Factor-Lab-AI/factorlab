"""Hand-computed unit tests for controlled L3 model operators."""

from __future__ import annotations

import json
import math

import pytest

from factorlab.six.hypotheses.operators_l3 import fit_model, predict_model
from factorlab.training.plugins import FrozenModel, ModelPlugin, model_from_json

PLUGIN = "hyp_model_1"
VERSION = "1.0+0123456789ab"
FEATURES = ("factor:drift", "d1:close")


def _fit(
    operator,
    samples,
    features,
    params,
    *,
    spec_features,
    plugin=PLUGIN,
    version=VERSION,
):
    return fit_model(
        operator,
        samples,
        features,
        params,
        {},
        plugin=plugin,
        version=version,
        spec_features=spec_features,
    )


def _samples(xs, labels, *, extra=None):
    rows = []
    for index, (x, label) in enumerate(zip(xs, labels)):
        features = {"factor:drift": x}
        if extra is not None:
            features["d1:close"] = extra[index]
        rows.append({
            "sid": f"S{index}",
            "signal_at": "2025-01-02",
            "features": features,
            "label": label,
        })
    return rows


def test_label_mean_hand_computed_and_frozen_metadata():
    samples = _samples([1.0, 2.0, 3.0], [0.01, 0.02, 0.03])
    model = _fit(
        "label_mean", samples, FEATURES, {"offset": 0.0}, spec_features=("factor:drift",)
    )
    assert isinstance(model, FrozenModel)
    assert model.plugin == PLUGIN
    assert model.plugin_version == VERSION
    assert model.output == "security_score"
    assert model.entity_kind == "security"
    assert model.target == "forward_open_return"
    assert model.feature_names == FEATURES
    assert model.mean == (0.0, 0.0)
    assert model.scale == (1.0, 1.0)
    assert model.weights == (0.0, 0.0)
    assert model.intercept == pytest.approx(0.02, abs=1e-12)
    assert model.params == {"offset": 0.0}
    assert model.entity is None

    shifted = _fit(
        "label_mean", samples, FEATURES, {"offset": 0.01}, spec_features=("factor:drift",)
    )
    assert shifted.intercept == pytest.approx(0.03, abs=1e-12)
    assert shifted.params == {"offset": 0.01}
    assert shifted.feature_names == FEATURES
    assert shifted.weights == (0.0, 0.0)

    # Integer labels are valid and label_mean does not need a features map.
    int_samples = [{"label": 1}, {"label": 2}, {"label": 3}]
    cooked = _fit(
        "label_mean", int_samples, ("factor:drift",), {"offset": 0.0},
        spec_features=("factor:drift",),
    )
    assert cooked.intercept == pytest.approx(2.0, abs=1e-12)

    rows = [
        {"sid": "A", "signal_at": "t1", "features": {"factor:drift": 5.0, "d1:close": 1.0}},
        {"sid": "B", "signal_at": "t1", "features": {}},
        {"sid": "C", "signal_at": "t2"},
        {"sid": "D", "signal_at": "t2", "features": {"factor:drift": float("nan")}},
    ]
    predictions = predict_model(model, rows)
    assert [(p["sid"], p["signal_at"], p["reason"]) for p in predictions] == [
        ("A", "t1", "OK"),
        ("B", "t1", "OK"),
        ("C", "t2", "OK"),
        ("D", "t2", "OK"),
    ]
    for prediction in predictions:
        assert type(prediction["score"]) is float
        assert prediction["score"] == pytest.approx(0.02, abs=1e-12)


def test_label_mean_validation_errors():
    features = ("factor:drift",)
    with pytest.raises(ValueError) as info:
        _fit("label_mean", [], features, {"offset": 0.0}, spec_features=("factor:drift",))
    assert str(info.value) == "NO_TRAIN_SAMPLES"

    for bad_label in (None, True, False, "0.1", float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError) as info:
            _fit(
                "label_mean",
                [{"label": 0.01}, {"label": bad_label}],
                features,
                {"offset": 0.0},
                spec_features=("factor:drift",),
            )
        assert str(info.value) == "INVALID_LABEL"
    with pytest.raises(ValueError) as info:
        _fit("label_mean", [{"sid": "A"}], features, {"offset": 0.0}, spec_features=("factor:drift",))
    assert str(info.value) == "INVALID_LABEL"

    good = [{"label": 0.01}]
    for params in (
        {},
        {"offset": 0.0, "extra": 0.0},
        {"offset": True},
        {"offset": "0.0"},
        {"offset": 0},
        {"offset": None},
        {"offset": float("nan")},
        {"offset": float("inf")},
        {"offset": 1e6 + 0.5},
        {"offset": -(1e6 + 0.5)},
    ):
        with pytest.raises(ValueError) as info:
            _fit("label_mean", good, features, params, spec_features=("factor:drift",))
        assert str(info.value) == "PARAM_MISMATCH"

    boundary = _fit("label_mean", good, features, {"offset": 1e6}, spec_features=("factor:drift",))
    assert boundary.intercept == pytest.approx(1e6 + 0.01, abs=1e-9)


def test_ridge_linear_hand_computed_ols_and_penalty():
    samples = _samples([0.0, 1.0], [1, 3])
    model = _fit(
        "ridge_linear", samples, ("factor:drift",), {"ridge_lambda": 0.0},
        spec_features=("factor:drift",),
    )
    assert isinstance(model, FrozenModel)
    assert model.plugin == PLUGIN and model.plugin_version == VERSION
    assert model.output == "security_score" and model.entity_kind == "security"
    assert model.target == "forward_open_return"
    assert model.feature_names == ("factor:drift",)
    assert model.mean == pytest.approx((0.5,), abs=1e-12)
    assert model.scale == pytest.approx((0.5,), abs=1e-12)
    assert model.weights == pytest.approx((1.0,), abs=1e-12)
    assert model.intercept == pytest.approx(2.0, abs=1e-12)
    assert model.params == {"ridge_lambda": 0.0}
    assert model.entity is None

    rows = [
        {"sid": "A", "signal_at": "t1", "features": {"factor:drift": 0.5}},
        {"sid": "B", "signal_at": "t1", "features": {"factor:drift": 1.5}},
        {"sid": "C", "signal_at": "t2", "features": {"factor:drift": None}},
        {"sid": "D", "signal_at": "t2", "features": {"factor:drift": float("nan")}},
        {"sid": "E", "signal_at": "t2", "features": {"factor:drift": True}},
    ]
    predictions = predict_model(model, rows)
    assert [(p["sid"], p["reason"]) for p in predictions] == [
        ("A", "OK"),
        ("B", "OK"),
        ("C", "IMPUTED"),
        ("D", "IMPUTED"),
        ("E", "IMPUTED"),
    ]
    assert all(type(p["score"]) is float for p in predictions)
    assert predictions[0]["score"] == pytest.approx(2.0, abs=1e-12)
    assert predictions[1]["score"] == pytest.approx(4.0, abs=1e-12)
    for prediction in predictions[2:]:
        assert prediction["score"] == pytest.approx(2.0, abs=1e-12)

    ridge = _fit(
        "ridge_linear", samples, ("factor:drift",), {"ridge_lambda": 2.0},
        spec_features=("factor:drift",),
    )
    assert ridge.mean == pytest.approx((0.5,), abs=1e-12)
    assert ridge.scale == pytest.approx((0.5,), abs=1e-12)
    assert ridge.weights == pytest.approx((0.5,), abs=1e-12)
    assert ridge.intercept == pytest.approx(2.0, abs=1e-12)
    assert ridge.params == {"ridge_lambda": 2.0}
    ridge_rows = [
        {"sid": "A", "signal_at": "t1", "features": {"factor:drift": 1.0}},
        {"sid": "B", "signal_at": "t1", "features": {"factor:drift": 1.5}},
        {"sid": "C", "signal_at": "t1", "features": {"factor:drift": 0.5}},
    ]
    ridge_predictions = predict_model(ridge, ridge_rows)
    # z(1.0) = 1.0 -> 2.0 + 0.5 * 1.0 = 2.5; z(1.5) = 2.0 -> 2.0 + 1.0 = 3.0;
    # z(0.5) = 0.0 -> 2.0.
    assert [p["score"] for p in ridge_predictions] == pytest.approx([2.5, 3.0, 2.0], abs=1e-12)


def test_ridge_linear_missing_training_values_impute_to_frozen_mean():
    samples = [
        {"sid": "S0", "signal_at": "t0", "features": {"factor:drift": None}, "label": 2.0},
        {"sid": "S1", "signal_at": "t1", "features": {"factor:drift": 0.0}, "label": 1.0},
        {"sid": "S2", "signal_at": "t2", "features": {"factor:drift": 1.0}, "label": 3.0},
    ]
    model = _fit(
        "ridge_linear", samples, ("factor:drift",), {"ridge_lambda": 0.0},
        spec_features=("factor:drift",),
    )
    assert model.mean == pytest.approx((0.5,), abs=1e-12)
    assert model.scale == pytest.approx((0.5,), abs=1e-12)
    assert model.weights == pytest.approx((1.0,), abs=1e-12)
    assert model.intercept == pytest.approx(2.0, abs=1e-12)
    predictions = predict_model(model, [
        {"sid": "A", "signal_at": "t3", "features": {"factor:drift": None}},
        {"sid": "B", "signal_at": "t3", "features": {"factor:drift": 0.0}},
        {"sid": "C", "signal_at": "t3", "features": {"factor:drift": 1.0}},
        {"sid": "D", "signal_at": "t3"},
    ])
    assert [(p["sid"], p["reason"]) for p in predictions] == [
        ("A", "IMPUTED"),
        ("B", "OK"),
        ("C", "OK"),
        ("D", "IMPUTED"),
    ]
    assert predictions[0]["score"] == pytest.approx(2.0, abs=1e-12)
    assert predictions[1]["score"] == pytest.approx(1.0, abs=1e-12)
    assert predictions[2]["score"] == pytest.approx(3.0, abs=1e-12)
    assert predictions[3]["score"] == pytest.approx(2.0, abs=1e-12)

    # A training sample without a features mapping is treated as all-missing.
    no_map = [{"sid": "S0", "label": 2.0}, samples[1], samples[2]]
    model_no_map = _fit(
        "ridge_linear", no_map, ("factor:drift",), {"ridge_lambda": 0.0},
        spec_features=("factor:drift",),
    )
    assert model_no_map.mean == pytest.approx((0.5,), abs=1e-12)
    assert model_no_map.scale == pytest.approx((0.5,), abs=1e-12)
    assert model_no_map.weights == pytest.approx((1.0,), abs=1e-12)
    assert model_no_map.intercept == pytest.approx(2.0, abs=1e-12)


@pytest.mark.parametrize("lam", [0.0, 2.0])
def test_ridge_linear_constant_feature_gets_zero_weight(lam):
    samples = _samples([1.0, 1.0, 1.0], [1.0, 2.0, 3.0])
    model = _fit(
        "ridge_linear", samples, ("factor:drift",), {"ridge_lambda": lam},
        spec_features=("factor:drift",),
    )
    assert model.mean == pytest.approx((1.0,), abs=1e-12)
    assert model.scale == pytest.approx((1.0,), abs=1e-12)
    assert model.weights == pytest.approx((0.0,), abs=1e-12)
    assert model.intercept == pytest.approx(2.0, abs=1e-12)
    predictions = predict_model(model, [
        {"sid": "A", "signal_at": "t1", "features": {"factor:drift": 5.0}},
        {"sid": "B", "signal_at": "t1", "features": {"factor:drift": 1.0}},
    ])
    assert [p["score"] for p in predictions] == pytest.approx([2.0, 2.0], abs=1e-12)
    assert [p["reason"] for p in predictions] == ["OK", "OK"]


def test_ridge_linear_all_missing_feature_column_uses_default_mean_and_scale():
    samples = [
        {"sid": "A", "signal_at": "t0", "features": {"factor:drift": None}, "label": 1.0},
        {"sid": "B", "signal_at": "t1", "features": {"factor:drift": float("nan")}, "label": 3.0},
    ]
    model = _fit(
        "ridge_linear", samples, ("factor:drift",), {"ridge_lambda": 0.0},
        spec_features=("factor:drift",),
    )
    assert model.mean == (0.0,)
    assert model.scale == (1.0,)
    assert model.weights == pytest.approx((0.0,), abs=1e-12)
    assert model.intercept == pytest.approx(2.0, abs=1e-12)
    predictions = predict_model(
        model, [{"sid": "A", "signal_at": "t2", "features": {"factor:drift": None}}]
    )
    assert [(p["sid"], p["reason"]) for p in predictions] == [("A", "IMPUTED")]
    assert predictions[0]["score"] == pytest.approx(2.0, abs=1e-12)


def test_ridge_linear_extra_tokens_stay_zero_weight_but_affect_reason():
    samples = _samples([0.0, 1.0], [1.0, 3.0], extra=[10.0, 20.0])
    model = _fit(
        "ridge_linear", samples, FEATURES, {"ridge_lambda": 0.0},
        spec_features=("factor:drift",),
    )
    assert model.feature_names == FEATURES
    assert model.mean == pytest.approx((0.5, 15.0), abs=1e-12)
    assert model.scale == pytest.approx((0.5, 5.0), abs=1e-12)
    assert model.weights == pytest.approx((1.0, 0.0), abs=1e-12)
    assert model.intercept == pytest.approx(2.0, abs=1e-12)

    rows = [
        {"sid": "A", "signal_at": "t1", "features": {"factor:drift": 1.5, "d1:close": 20.0}},
        {"sid": "B", "signal_at": "t1", "features": {"factor:drift": 1.5, "d1:close": None}},
        {"sid": "C", "signal_at": "t1", "features": {"factor:drift": 1.5}},
        {"sid": "D", "signal_at": "t1", "features": {"factor:drift": 1.5, "d1:close": float("nan")}},
        {"sid": "E", "signal_at": "t1", "features": {"factor:drift": None, "d1:close": 20.0}},
    ]
    predictions = predict_model(model, rows)
    assert [(p["sid"], p["reason"]) for p in predictions] == [
        ("A", "OK"),
        ("B", "IMPUTED"),
        ("C", "IMPUTED"),
        ("D", "IMPUTED"),
        ("E", "IMPUTED"),
    ]
    assert predictions[0]["score"] == pytest.approx(4.0, abs=1e-12)
    for prediction in predictions[1:4]:
        assert prediction["score"] == pytest.approx(4.0, abs=1e-12)
    assert predictions[4]["score"] == pytest.approx(2.0, abs=1e-12)


def test_ridge_linear_validation_errors():
    samples = _samples([0.0, 1.0], [1.0, 3.0])
    with pytest.raises(ValueError) as info:
        _fit(
            "ridge_linear", [], ("factor:drift",), {"ridge_lambda": 0.0},
            spec_features=("factor:drift",),
        )
    assert str(info.value) == "NO_TRAIN_SAMPLES"

    for bad_label in (None, True, False, "1.0", float("nan"), float("inf")):
        with pytest.raises(ValueError) as info:
            _fit(
                "ridge_linear",
                [{"features": {"factor:drift": 0.0}, "label": bad_label}],
                ("factor:drift",),
                {"ridge_lambda": 0.0},
                spec_features=("factor:drift",),
            )
        assert str(info.value) == "INVALID_LABEL"

    for params in (
        {},
        {"ridge_lambda": 0.0, "extra": 0.0},
        {"ridge_lambda": True},
        {"ridge_lambda": "0.0"},
        {"ridge_lambda": 0},
        {"ridge_lambda": None},
        {"ridge_lambda": float("nan")},
        {"ridge_lambda": float("inf")},
        {"ridge_lambda": -0.1},
        {"ridge_lambda": 1e6 + 0.5},
    ):
        with pytest.raises(ValueError) as info:
            _fit("ridge_linear", samples, ("factor:drift",), params, spec_features=("factor:drift",))
        assert str(info.value) == "PARAM_MISMATCH"
    boundary = _fit(
        "ridge_linear", samples, ("factor:drift",), {"ridge_lambda": 1e6},
        spec_features=("factor:drift",),
    )
    assert boundary.params == {"ridge_lambda": 1e6}
    assert math.isfinite(boundary.intercept)
    assert all(math.isfinite(weight) for weight in boundary.weights)

    for features, spec in (
        (("factor:drift",), ()),
        (("factor:drift",), ("missing",)),
        (("factor:drift",), ("factor:drift", "factor:drift")),
        (("factor:drift",), ("factor:drift", "missing")),
        ((), ("factor:drift",)),
    ):
        with pytest.raises(ValueError) as info:
            _fit("ridge_linear", samples, features, {"ridge_lambda": 0.0}, spec_features=spec)
        assert str(info.value) == "FEATURE_UNAVAILABLE"
    with pytest.raises(ValueError) as info:
        _fit(
            "label_mean", samples, ("factor:drift",), {"offset": 0.0},
            spec_features=("missing",),
        )
    assert str(info.value) == "FEATURE_UNAVAILABLE"

    with pytest.raises(ValueError) as info:
        _fit(
            "elastic_net", samples, ("factor:drift",), {"ridge_lambda": 0.0},
            spec_features=("factor:drift",),
        )
    assert str(info.value) == "UNKNOWN_OPERATOR"
    with pytest.raises(ValueError) as info:
        fit_model(
            "ridge_linear", samples, ("factor:drift",), ["bad"], {},
            plugin=PLUGIN, version=VERSION, spec_features=("factor:drift",),
        )
    assert str(info.value) == "PARAM_MISMATCH"


def _wrapper(operator, spec_features):
    def fit(samples, features, params, context):
        return fit_model(
            operator,
            samples,
            features,
            params,
            context,
            plugin=PLUGIN,
            version=VERSION,
            spec_features=spec_features,
        )

    def predict(model, rows):
        return predict_model(model, rows)

    return ModelPlugin(
        name=PLUGIN,
        version=VERSION,
        output="security_score",
        entity_kind="security",
        target="forward_open_return",
        description="controlled test wrapper",
        default_params={"offset": 0.0} if operator == "label_mean" else {"ridge_lambda": 0.0},
        fit=fit,
        predict=predict,
    )


def test_frozen_model_json_reload_preserves_predictions():
    label_samples = _samples([1.0, 2.0, 3.0], [0.01, 0.02, 0.03])
    label_plugin = _wrapper("label_mean", ("factor:drift",))
    label_model = label_plugin.fit(label_samples, FEATURES, {"offset": 0.01}, {})
    label_text = json.dumps(label_model.to_state_dict(), allow_nan=False)
    reloaded_label = model_from_json(label_text, registry={PLUGIN: label_plugin})
    assert isinstance(reloaded_label, FrozenModel)
    assert reloaded_label.feature_names == FEATURES
    assert reloaded_label.weights == (0.0, 0.0)
    label_rows = [
        {"sid": "A", "signal_at": "t1", "features": {"factor:drift": 0.5}},
        {"sid": "B", "signal_at": "t2"},
    ]
    assert predict_model(label_model, label_rows) == predict_model(reloaded_label, label_rows)
    assert label_plugin.predict(reloaded_label, label_rows) == predict_model(label_model, label_rows)

    ridge_samples = _samples([0.0, 1.0], [1.0, 3.0], extra=[10.0, 20.0])
    ridge_plugin = _wrapper("ridge_linear", ("factor:drift",))
    ridge_model = ridge_plugin.fit(ridge_samples, FEATURES, {"ridge_lambda": 0.5}, {})
    ridge_text = json.dumps(ridge_model.to_state_dict(), allow_nan=False)
    reloaded_ridge = model_from_json(ridge_text, registry={PLUGIN: ridge_plugin})
    assert isinstance(reloaded_ridge, FrozenModel)
    assert reloaded_ridge.feature_names == FEATURES
    assert reloaded_ridge.weights[1] == 0.0
    ridge_rows = [
        {"sid": "A", "signal_at": "t1", "features": {"factor:drift": 1.5, "d1:close": 20.0}},
        {"sid": "B", "signal_at": "t1", "features": {"factor:drift": 1.5, "d1:close": None}},
        {"sid": "C", "signal_at": "t2", "features": {"factor:drift": None}},
        {"sid": "D", "signal_at": "t2"},
    ]
    before = predict_model(ridge_model, ridge_rows)
    after = predict_model(reloaded_ridge, ridge_rows)
    assert before == after
    assert [row["reason"] for row in after] == ["OK", "IMPUTED", "IMPUTED", "IMPUTED"]
    assert ridge_plugin.predict(reloaded_ridge, ridge_rows) == before
