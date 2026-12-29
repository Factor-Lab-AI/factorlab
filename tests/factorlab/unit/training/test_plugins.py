"""Unit tests for L3 model plugins, frozen state roundtrip and outputs."""
from __future__ import annotations

import math

import pytest

from factorlab.training.plugins import (
    model_from_json,
    model_plugins,
    model_state_json,
    model_state_sha256,
)


def _fit_security(plugin, rows, features, params=None):
    samples = []
    for row in rows:
        features_map = {name: row.get(name) for name in features}
        samples.append({"sid": row["sid"], "signal_at": row["signal_at"],
                        "features": features_map, "label": row["label"]})
    return plugin.fit(samples, features, params or {})


def _fit_market(plugin, rows, features, params=None, entity="DEMO"):
    samples = []
    for row in rows:
        features_map = {name: row.get(name) for name in features}
        samples.append({"sid": row["sid"], "signal_at": row["signal_at"],
                        "features": features_map, "label": row["label"]})
    return plugin.fit(samples, features, params or {}, {"market_entity": entity})


def test_linear_rank_fits_hand_computed_ols_and_imputes_missing_with_frozen_mean():
    plugin = model_plugins()["linear_rank"]
    assert plugin.output == "security_score" and plugin.entity_kind == "security"
    rows = [
        {"sid": "S1", "signal_at": "d1", "x": 0.0, "label": 1.0},
        {"sid": "S2", "signal_at": "d1", "x": 1.0, "label": 3.0},
    ]
    model = _fit_security(plugin, rows, ("x",), {"ridge_lambda": 0.0})
    assert model.mean == pytest.approx((0.5,))
    assert model.scale == pytest.approx((0.5,))
    assert model.weights == pytest.approx((1.0,), abs=1e-12)
    assert model.intercept == pytest.approx(2.0, abs=1e-12)
    predictions = plugin.predict(model, [
        {"sid": "S1", "signal_at": "d1", "features": {"x": 3.0}},
        {"sid": "S2", "signal_at": "d1", "features": {"x": None}},
    ])
    by_sid = {row["sid"]: row for row in predictions}
    assert by_sid["S1"]["score"] == pytest.approx(7.0, abs=1e-12)
    assert by_sid["S1"]["reason"] == "OK"
    # Frozen-mean imputation spans (0.5 - 0.5)/0.5 = 0 -> prediction = intercept = 2.0.
    assert by_sid["S2"]["score"] == pytest.approx(2.0, abs=1e-12)
    assert by_sid["S2"]["reason"] == "IMPUTED"


def test_ridge_penalty_shrinks_standardized_weight_as_hand_computed():
    plugin = model_plugins()["linear_rank"]
    rows = [
        {"sid": "S1", "signal_at": "d1", "x": 0.0, "label": 1.0},
        {"sid": "S2", "signal_at": "d1", "x": 1.0, "label": 3.0},
    ]
    model = _fit_security(plugin, rows, ("x",), {"ridge_lambda": 2.0})
    assert model.weights == pytest.approx((0.5,), abs=1e-12)
    assert model.intercept == pytest.approx(2.0, abs=1e-12)


def test_frozen_state_roundtrip_reproduces_exact_predictions_and_digest():
    plugin = model_plugins()["linear_rank"]
    rows = [
        {"sid": "S1", "signal_at": "d1", "x": 0.1, "y": None, "label": 0.02},
        {"sid": "S2", "signal_at": "d1", "x": -0.2, "y": 1.5, "label": -0.01},
        {"sid": "S3", "signal_at": "d2", "x": 0.3, "y": 0.7, "label": 0.03},
    ]
    model = _fit_security(plugin, rows, ("x", "y"), {"ridge_lambda": 0.1})
    text = model_state_json(model)
    assert text == model_state_json(model_from_json(text))
    assert model_state_sha256(model) == model_state_sha256(model_from_json(text))
    assert len(model_state_sha256(model)) == 64
    scoring = [{"sid": "S1", "signal_at": "d3", "features": {"x": 0.4, "y": None}}]
    before = plugin.predict(model, scoring)
    after = plugin.predict(model_from_json(text), scoring)
    assert before == after
    assert all(math.isfinite(row["score"]) for row in before)
    with pytest.raises(ValueError) as exc:
        model_from_json('{"plugin":"unknown"}')
    assert str(exc.value) in {"INVALID_MODEL_STATE", "UNKNOWN_PLUGIN"}


def test_market_timing_aggregates_features_and_outputs_one_market_row_per_date():
    plugin = model_plugins()["market_timing"]
    assert plugin.output == "market_timing" and plugin.entity_kind == "market"
    d1 = "2025-01-02T21:00:00.000000Z"
    d2 = "2025-01-03T21:00:00.000000Z"
    rows = [
        {"sid": "S1", "signal_at": d1, "x": 1.0, "label": 0.02},
        {"sid": "S2", "signal_at": d1, "x": 3.0, "label": 0.04},
        {"sid": "S1", "signal_at": d2, "x": 2.0, "label": 0.06},
        {"sid": "S2", "signal_at": d2, "x": None, "label": 0.08},
    ]
    model = _fit_market(plugin, rows, ("x",), {"ridge_lambda": 0.0}, entity="DEMO")
    # Dates: d1 (x mean 2.0, y mean 0.03), d2 (x mean 2.0, y mean 0.07).
    assert model.intercept == pytest.approx(0.05, abs=1e-12)
    predictions = plugin.predict(model, [
        {"sid": "S1", "signal_at": d1, "features": {"x": 1.0}},
        {"sid": "S2", "signal_at": d1, "features": {"x": 3.0}},
        {"sid": "S1", "signal_at": d2, "features": {"x": 4.0}},
        {"sid": "S2", "signal_at": d2, "features": {"x": None}},
    ])
    assert [(row["sid"], row["signal_at"]) for row in predictions] == [("DEMO", d1), ("DEMO", d2)]
    assert predictions[0]["score"] == pytest.approx(0.05, abs=1e-12)
    assert predictions[1]["score"] == pytest.approx(0.05, abs=1e-12)
    assert model.plugin == "market_timing" and model.output == "market_timing"
    assert model.entity == "DEMO"
