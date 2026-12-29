"""Focused validation tests for L3 plugin models, states and predictions."""

from __future__ import annotations

import json
import math

import pytest

from factorlab.io import artifacts
from factorlab.training.pipeline import run_training
from factorlab.training.plugins import (
    STATE_FORMAT,
    FrozenModel,
    ModelPlugin,
    model_from_json,
    model_state_json,
)
from tests.factorlab.unit.mining.synthetic import DOMAIN, SIDS, publish_demo, training_folds


def _model_plugin(
    name: str,
    fit_fn,
    predict_fn,
    *,
    version: str = "1.0",
    output: str = "trend_score",
    entity_kind: str = "security",
    target: str = "forward_return",
    preprocessor: str = "validation_v1",
    state_format: str = STATE_FORMAT,
    params: dict | None = None,
) -> ModelPlugin:
    return ModelPlugin(
        name=name,
        version=version,
        output=output,
        entity_kind=entity_kind,
        target=target,
        description=f"plugin {name}",
        default_params={} if params is None else dict(params),
        fit=fit_fn,
        predict=predict_fn,
        preprocessor=preprocessor,
        state_format=state_format,
    )


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return publish_demo(tmp_path_factory.mktemp("validation-train") / "releases")


def _seed_run(demo, tmp_path, **overrides):
    kwargs = dict(
        work_dir=tmp_path / "work",
        out_root=tmp_path / "out",
        name="validation_models",
        version="1.0",
        domain=DOMAIN,
        folds=training_folds(demo.days),
        run_id="validation",
        horizon=1,
        budget=1,
        seed=2,
        features=["d1:close"],
    )
    kwargs.update(overrides)
    return kwargs


def _good_fit(samples, feature_names, params, context=None):
    return {"bias": 0.0, "n": len(samples)}


def _good_predict(model, rows):
    return [{
        "sid": row["sid"],
        "signal_at": row["signal_at"],
        "score": float(SIDS.index(row["sid"]) + 1) if row["sid"] in SIDS else 1.0,
        "reason": "OK",
    } for row in rows]


def test_invalid_model_states_and_predictions_are_isolated_and_coded(demo, tmp_path):
    def fit_state(value):
        return lambda samples, features, params, context=None: value

    def predict_factory(kind):
        def predict(model, rows):
            first = rows[0]
            base = {
                "sid": first["sid"],
                "signal_at": first["signal_at"],
                "score": 1.0,
                "reason": "OK",
            }
            if kind == "NONE":
                return None
            if kind == "SCALAR":
                return [1]
            if kind == "MISSING":
                row = dict(base)
                row.pop("score")
                return [row]
            if kind == "SID":
                return [dict(base, sid="")]
            if kind == "DUP":
                return [base, dict(base)]
            if kind == "SIGNAL":
                return [dict(base, signal_at="2000-01-01T00:00:00.000000Z")]
            if kind == "UNKNOWN":
                return [dict(base, sid="NOPE")]
            if kind == "SCORE":
                return [dict(base, score="x")]
            if kind == "REASON":
                return [dict(base, reason=5)]
            if kind == "MARKET_MULTI":
                return [
                    dict(base, sid="DEMO1"),
                    dict(base, sid="DEMO2"),
                ]
            raise AssertionError(kind)
        return predict

    state_bad = {
        "BAD_STATE_OBJECT": fit_state(object()),
        "BAD_STATE_NONFINITE": fit_state({"x": float("nan")}),
        "BAD_STATE_INTKEY": fit_state({1: "x"}),
        "BAD_STATE_JSON": fit_state({"x": object()}),
    }
    registry = {
        name: _model_plugin(name, fit, _good_predict)
        for name, fit in state_bad.items()
    }
    predict_bad = {
        "BAD_P_NONE": "NONE",
        "BAD_P_SCALAR": "SCALAR",
        "BAD_P_MISSING": "MISSING",
        "BAD_P_SID": "SID",
        "BAD_P_DUP": "DUP",
        "BAD_P_SIGNAL": "SIGNAL",
        "BAD_P_UNKNOWN": "UNKNOWN",
        "BAD_P_SCORE": "SCORE",
        "BAD_P_REASON": "REASON",
    }
    for name, kind in predict_bad.items():
        registry[name] = _model_plugin(
            name, _good_fit, predict_factory(kind),
        )
    registry["BAD_P_MARKET_MULTI"] = _model_plugin(
        "BAD_P_MARKET_MULTI",
        _good_fit,
        predict_factory("MARKET_MULTI"),
        output="market_timing",
        entity_kind="market",
        target="market_forward_return",
    )
    registry["GOOD"] = _model_plugin("GOOD", _good_fit, _good_predict)
    release = run_training(
        demo.d1,
        None,
        registry=registry,
        **_seed_run(demo, tmp_path, budget=len(registry)),
    )
    trials = artifacts.read_rows(release, "trial")
    by_plugin = {row["plugin"]: row for row in trials}
    assert len(trials) == len(registry)
    assert set(by_plugin) == set(registry)
    for name in state_bad:
        row = by_plugin[name]
        assert row["status"] == "failed"
        assert "INVALID_MODEL_STATE" in row["failure"]
        assert row["selected"] == 0
    for name in (*predict_bad, "BAD_P_MARKET_MULTI"):
        row = by_plugin[name]
        assert row["status"] == "failed"
        assert "INVALID_PREDICTION" in row["failure"]
        assert row["selected"] == 0
    assert by_plugin["GOOD"]["status"] == "completed"
    assert by_plugin["GOOD"]["failure"] == ""
    assert by_plugin["GOOD"]["selected"] == 1
    predictions = artifacts.read_rows(release, "prediction")
    assert predictions and {row["model"] for row in predictions} == {"GOOD"}
    assert {row["plugin"] for row in artifacts.read_rows(release, "model_state")} == {"GOOD"}
    assert {row["plugin"] for row in artifacts.read_rows(release, "feature_binding")} == {"GOOD"}


def test_model_state_json_branches_and_errors():
    def expect_value_error(call, code: str = "INVALID_MODEL_STATE"):
        try:
            call()
        except ValueError as exc:
            assert str(exc).split(":", 1)[0] == code
        except Exception as exc:
            assert False, f"unexpected {type(exc).__name__}: {exc}"
        else:
            assert False, f"expected {code}"

    def run_value(call):
        try:
            return call()
        except Exception as exc:
            assert False, f"unexpected {type(exc).__name__}: {exc}"

    assert run_value(lambda: model_state_json({"a": 1})) == '{"a":1}'
    for bad in ({"x": float("nan")}, {1: "x"}, {"x": object()}, {"x": {1, 2}}, object()):
        expect_value_error(lambda bad=bad: model_state_json(bad))

    plugin = _model_plugin("PLUGIN_STATE", _good_fit, _good_predict)
    assert run_value(lambda: model_state_json(
        {"bias": 1.0}, plugin=plugin, feature_names=["x"], params={"a": 1}, entity=None
    )) == json.dumps({
        "state_format": STATE_FORMAT,
        "model_kind": "plugin_json",
        "plugin": "PLUGIN_STATE",
        "plugin_version": "1.0",
        "output": "trend_score",
        "entity_kind": "security",
        "target": "forward_return",
        "feature_names": ["x"],
        "params": {"a": 1},
        "entity": None,
        "state": {"bias": 1.0},
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    expect_value_error(lambda: model_state_json(
        {"bias": 1.0}, plugin=plugin, feature_names=None
    ))
    expect_value_error(lambda: model_state_json(
        {"bias": 1.0}, plugin=plugin, feature_names=[]
    ))
    expect_value_error(lambda: model_state_json(
        {"bias": 1.0}, plugin=plugin, feature_names=["x"], params=[]
    ))
    expect_value_error(lambda: model_state_json(
        object(), plugin=plugin, feature_names=["x"]
    ))
    expect_value_error(lambda: model_state_json(
        {"x": float("nan")}, plugin=plugin, feature_names=["x"]
    ))
    mismatch = _model_plugin(
        "PLUGIN_STATE", _good_fit, _good_predict, state_format="custom/2"
    )
    frozen = FrozenModel(
        plugin="PLUGIN_STATE",
        plugin_version="1.0",
        output="trend_score",
        entity_kind="security",
        target="forward_return",
        feature_names=("x",),
        mean=(0.0,),
        scale=(1.0,),
        weights=(1.0,),
        intercept=0.0,
        params={},
    )
    expect_value_error(lambda: model_state_json(
        frozen, plugin=mismatch, feature_names=["x"]
    ))
    assert run_value(lambda: model_state_json(
        frozen, plugin=plugin, feature_names=["x"]
    )) == model_state_json(frozen)


def test_market_mapping_state_and_budget_beyond_plan(demo, tmp_path):
    calls = []

    def market_fit(samples, features, params, context=None):
        calls.append(dict(context or {}))
        return {"bias": 0.5, "n": len(samples)}

    def market_predict(model, rows):
        return [{
            "sid": "DEMO",
            "signal_at": rows[0]["signal_at"],
            "score": float(model["bias"]),
            "reason": "OK",
        }]

    market = _model_plugin(
        "MARKET_CUSTOM",
        market_fit,
        market_predict,
        output="trend_score",
        entity_kind="market",
        target="market_forward_return",
    )
    release = run_training(
        demo.d1,
        None,
        registry={market.name: market},
        **_seed_run(demo, tmp_path / "market", budget=5, run_id="market"),
    )
    predictions = artifacts.read_rows(release, "prediction")
    assert predictions and {row["model"] for row in predictions} == {"MARKET_CUSTOM"}
    assert {row["output"] for row in predictions} == {"trend_score"}
    assert {row["sid"] for row in predictions} == {"DEMO"}
    assert all(math.isfinite(row["score"]) for row in predictions)
    trials = artifacts.read_rows(release, "trial")
    assert [(row["trial_id"], row["plugin"]) for row in trials] == [
        ("trial_0", "MARKET_CUSTOM")
    ]
    run_row = artifacts.read_rows(release, "run")[0]
    assert run_row["used"] == 1
    assert run_row["stop_reason"] == "NO_CANDIDATES"
    assert calls and calls[0] == {"market_entity": DOMAIN["universe"]}
    states = artifacts.read_rows(release, "model_state")
    assert len(states) == 2
    payload = json.loads(states[0]["state_json"])
    assert payload["model_kind"] == "plugin_json"
    assert payload["entity_kind"] == "market"
    assert payload["entity"] == DOMAIN["universe"]
    registry = {market.name: market}
    assert model_from_json(states[0]["state_json"], registry=registry) == payload["state"]
    metrics = artifacts.read_rows(release, "metric")
    assert any(row["metric"] == "market_ic" for row in metrics)
