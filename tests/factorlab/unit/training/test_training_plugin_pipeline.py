"""Focused tests for the L3 plugin registry, JSON state reload and causal supply."""

from __future__ import annotations

import hashlib
import json
import math

import pytest

from factorlab.io import artifacts
from factorlab.training.pipeline import TrainingFold, run_training
from factorlab.training.plugins import (
    STATE_FORMAT,
    FrozenModel,
    ModelPlugin,
    model_from_json,
    model_plugins,
)
from tests.factorlab.unit.mining.synthetic import DOMAIN, publish_demo, training_folds


def _custom_model(
    name: str = "CONST_RANK",
    *,
    version: str = "1.3",
    output: str = "trend_score",
    entity_kind: str = "security",
    target: str = "forward_return",
    description: str | None = None,
    params: dict | None = None,
    preprocessor: str = "const_state_v1",
    state_format: str = STATE_FORMAT,
    calls: dict | None = None,
    predict_mode: str = "constant",
    predict_override=None,
):
    defaults = {"bias_scale": 1.0} if params is None else dict(params)

    def fit(samples, feature_names, fit_params, context=None):
        if calls is not None:
            calls.setdefault("fit", []).append({
                "n": len(samples),
                "features": list(feature_names),
                "params": dict(fit_params),
                "signals": [sample["signal_at"] for sample in samples],
                "sample_keys": sorted({key for sample in samples for key in sample}),
                "labels": [float(sample["label"]) for sample in samples],
            })
        labels = [float(sample["label"]) for sample in samples]
        if not labels:
            raise ValueError("NO_TRAIN_SAMPLES")
        scale = float(fit_params.get("bias_scale", 1.0))
        return {
            "bias": (sum(labels) / len(labels)) * scale,
            "n": len(labels),
            "feature_names": list(feature_names),
            "scale": scale,
        }

    def predict(model, rows):
        if calls is not None:
            calls.setdefault("predict", []).append({
                "rows": [
                    {
                        "sid": row["sid"],
                        "signal_at": row["signal_at"],
                        "features": dict(row["features"]),
                    }
                    for row in rows
                ],
                "keys": sorted({key for row in rows for key in row}),
            })
        if predict_override is not None:
            return predict_override(model, rows)
        result = []
        for row in rows:
            if predict_mode == "feature":
                raw = row["features"].get("d1:close")
                score = float(model["bias"]) if raw is None else float(raw) + float(model["bias"])
            else:
                score = float(model["bias"])
            result.append({
                "sid": row["sid"],
                "signal_at": row["signal_at"],
                "score": score,
                "reason": "OK",
            })
        return result

    return ModelPlugin(
        name=name,
        version=version,
        output=output,
        entity_kind=entity_kind,
        target=target,
        description=description or f"custom model {name}",
        default_params=defaults,
        fit=fit,
        predict=predict,
        preprocessor=preprocessor,
        state_format=state_format,
    )


def _seed_run(demo, tmp_path, **overrides):
    kwargs = dict(
        work_dir=tmp_path / "work",
        out_root=tmp_path / "out",
        name="custom_models",
        version="1.0",
        domain=DOMAIN,
        folds=training_folds(demo.days),
        run_id="custom-training",
        horizon=1,
        budget=1,
        seed=5,
        features=["d1:close"],
    )
    kwargs.update(overrides)
    return kwargs


def _error_code(call) -> str:
    try:
        call()
    except ValueError as exc:
        return str(exc).split(":", 1)[0]
    return ""


def test_custom_registry_replaces_defaults_pure_d1_state_and_reload(tmp_path):
    demo = publish_demo(tmp_path / "releases")
    calls: dict = {}
    plugin = _custom_model(
        "CONST_RANK",
        version="1.3",
        output="trend_score",
        target="forward_return",
        description="constant custom model",
        params={"bias_scale": 1.0},
        preprocessor="const_state_v1",
        calls=calls,
    )
    registry = {plugin.name: plugin}
    release = run_training(
        demo.d1,
        None,
        registry=registry,
        **_seed_run(demo, tmp_path),
    )
    fit_calls = list(calls.get("fit", []))
    predict_calls = list(calls.get("predict", []))
    doc = artifacts.describe(release)
    assert doc["kind"] == "model"
    assert {ref["alias"] for ref in doc["inputs"]} == {"d1"}

    predictions = artifacts.read_rows(release, "prediction")
    assert predictions
    assert {row["model"] for row in predictions} == {"CONST_RANK"}
    assert {row["trial"] for row in predictions} == {"trial_0"}
    assert {row["output"] for row in predictions} == {"trend_score"}
    assert {row["fold"] for row in predictions} == {"fold_0", "fold_1"}
    assert {
        fold: len([row for row in predictions if row["fold"] == fold])
        for fold in ("fold_0", "fold_1")
    } == {"fold_0": 15 * 3, "fold_1": 8 * 3}
    assert all(math.isfinite(row["score"]) for row in predictions)
    assert all(row["is_oos"] == 1 for row in predictions)

    trials = artifacts.read_rows(release, "trial")
    assert len(trials) == 1
    trial = trials[0]
    assert (trial["trial_id"], trial["plugin"], trial["plugin_version"]) == (
        "trial_0", "CONST_RANK", "1.3"
    )
    assert trial["output"] == "trend_score"
    assert trial["parent"] == ""
    assert trial["hypothesis"] == "constant custom model"
    assert json.loads(trial["params"]) == {"bias_scale": 1.0}
    assert trial["status"] == "completed" and trial["failure"] == ""
    assert len(trial["implementation_sha256"]) == 64
    trial_inputs = json.loads(trial["inputs"])
    assert any(item == f"d1:{demo.d1_sha256}" for item in trial_inputs)
    assert not any(item.startswith("f:") for item in trial_inputs)

    states = artifacts.read_rows(release, "model_state")
    assert len(states) == 2
    state_bias: dict[tuple[str, str], float] = {}
    for row in states:
        payload = json.loads(row["state_json"])
        assert row["state_sha256"] == hashlib.sha256(row["state_json"].encode("utf-8")).hexdigest()
        assert payload["model_kind"] == "plugin_json"
        assert payload["state_format"] == plugin.state_format == STATE_FORMAT
        assert payload["plugin"] == "CONST_RANK" and payload["plugin_version"] == "1.3"
        assert payload["output"] == "trend_score"
        assert payload["entity_kind"] == "security"
        assert payload["target"] == "forward_return"
        assert payload["feature_names"] == ["d1:close"]
        assert payload["params"] == {"bias_scale": 1.0}
        assert payload["entity"] is None
        state = payload["state"]
        assert set(state) == {"bias", "n", "feature_names", "scale"}
        assert state["n"] == row["n_train"]
        assert row["plugin"] == "CONST_RANK" and row["plugin_version"] == "1.3"
        assert row["output"] == "trend_score"
        assert row["state_format"] == STATE_FORMAT
        assert json.loads(row["feature_names"]) == ["d1:close"]
        assert row["fit_through"] == training_folds(demo.days)[int(row["fold"].split("_")[1])].fit_through
        state_bias[(row["trial"], row["fold"])] = float(state["bias"])

    for row in predictions:
        assert row["score"] == pytest.approx(
            state_bias[(row["trial"], row["fold"])], abs=1e-12
        )

    row = states[0]
    payload = json.loads(row["state_json"])
    reloaded = model_from_json(row["state_json"], registry=registry)
    assert reloaded == payload["state"]
    assert model_from_json(row["state_json"], registry=registry) == payload["state"]
    score = plugin.predict(
        reloaded,
        [{"sid": "S1", "signal_at": demo.ts(60), "features": {"d1:close": 1.0}}],
    )[0]
    assert score["score"] == pytest.approx(payload["state"]["bias"], abs=1e-12)
    try:
        model_from_json(row["state_json"])
    except ValueError as exc:
        assert str(exc) == "UNKNOWN_PLUGIN"
    else:
        assert False, "custom state must not reload through the default registry"

    bindings = artifacts.read_rows(release, "feature_binding")
    assert len(bindings) == 2
    for binding in bindings:
        assert binding["plugin"] == "CONST_RANK" and binding["plugin_version"] == "1.3"
        assert binding["output"] == "trend_score"
        assert binding["entity_kind"] == "security"
        assert binding["target"] == "forward_return"
        assert json.loads(binding["feature_names"]) == ["d1:close"]
        assert binding["preprocessor"] == "const_state_v1"
        assert json.loads(binding["params"]) == {"bias_scale": 1.0}
        assert binding["n_train"] > 0
        assert binding["market_entity"] == ""

    slice_rows = artifacts.read_rows(release, "slice_ref")
    assert {row["purpose"] for row in slice_rows} == {"fit", "score"}
    table_names = {row["table_name"] for row in slice_rows}
    assert {"bars", "membership"} <= table_names
    assert "factor_value" not in table_names
    manifests = list((tmp_path / "work" / "training" / "custom-training").rglob("slice.json"))
    assert len(manifests) >= len(slice_rows)

    config = json.loads(artifacts.read_rows(release, "run")[0]["config_json"])
    assert len(config["candidates"]) == 1
    candidate = config["candidates"][0]
    assert candidate["plugin"] == "CONST_RANK"
    assert candidate["version"] == "1.3"
    assert candidate["params"] == {"bias_scale": 1.0}
    assert candidate["preprocessor"] == "const_state_v1"
    assert candidate["state_format"] == STATE_FORMAT
    assert candidate["output"] == "trend_score"

    assert len(fit_calls) == 2
    for fit_call in fit_calls:
        assert fit_call["features"] == ["d1:close"]
        assert fit_call["params"] == {"bias_scale": 1.0}
        assert fit_call["sample_keys"] == ["features", "label", "sid", "signal_at"]
        assert fit_call["signals"]
        assert min(fit_call["signals"]) >= demo.ts(30)
        assert max(fit_call["signals"]) <= demo.ts(85)
        assert all(math.isfinite(value) for value in fit_call["labels"])
    assert len(predict_calls) == 23
    for predict_call in predict_calls:
        assert predict_call["keys"] == ["features", "sid", "signal_at"]
        rows = predict_call["rows"]
        assert rows
        assert len({row["signal_at"] for row in rows}) == 1
        assert set(rows[0]["features"]) == {"d1:close"}
    assert sum(len(call["rows"]) for call in predict_calls) == len(predictions)


def test_training_registry_order_budget_and_validation_rejections(tmp_path):
    demo = publish_demo(tmp_path / "releases")
    first = _custom_model("FIRST", version="1.0", description="first custom model",
                          params={"bias_scale": 1.0})
    second = _custom_model("SECOND", version="2.0", description="second custom model",
                           params={"bias_scale": 2.0})
    registry = {first.name: first, second.name: second}

    one = run_training(
        demo.d1, None, registry=registry,
        **_seed_run(demo, tmp_path / "one", budget=1, run_id="budget-1"),
    )
    assert {row["model"] for row in artifacts.read_rows(one, "prediction")} == {"FIRST"}
    assert [row["plugin"] for row in artifacts.read_rows(one, "trial")] == ["FIRST"]

    two = run_training(
        demo.d1, None, registry=registry,
        **_seed_run(demo, tmp_path / "two", budget=2, run_id="budget-2"),
    )
    trials = artifacts.read_rows(two, "trial")
    assert [(row["trial_id"], row["plugin"]) for row in trials] == [
        ("trial_0", "FIRST"), ("trial_1", "SECOND")
    ]
    assert all(row["parent"] == "" for row in trials)
    assert {row["model"] for row in artifacts.read_rows(two, "prediction")} == {"FIRST", "SECOND"}
    assert len(artifacts.read_rows(two, "model_state")) == 4
    config = json.loads(artifacts.read_rows(two, "run")[0]["config_json"])
    assert [item["plugin"] for item in config["candidates"]] == ["FIRST", "SECOND"]

    valid_plugin = _custom_model("VALID")
    cases = [
        ([], "INVALID_REGISTRY"),
        ({}, "EMPTY_REGISTRY"),
        ({"key": valid_plugin}, "PLUGIN_NAME_MISMATCH"),
        ({"VALID": _custom_model("VALID", entity_kind="sector")}, "INVALID_PLUGIN"),
        ({"VALID": _custom_model("VALID", params={"x": float("nan")})}, "INVALID_PLUGIN"),
        ({"VALID": _custom_model("VALID", state_format="")}, "INVALID_PLUGIN"),
    ]
    for index, (bad_registry, code) in enumerate(cases):
        work = tmp_path / f"invalid-work-{index}"
        out = tmp_path / f"invalid-out-{index}"
        kwargs = _seed_run(
            demo, tmp_path / f"invalid-{index}", budget=1, run_id=f"invalid-{index}",
            work_dir=work, out_root=out,
        )
        assert _error_code(lambda r=bad_registry, k=kwargs: run_training(
            demo.d1, None, registry=r, **k
        )) == code
        assert not work.exists()
        assert not out.exists()


def test_failed_model_candidate_cannot_publish_and_invalid_output_is_isolated(tmp_path):
    demo = publish_demo(tmp_path / "releases")

    def bad_predict(model, rows):
        return [{
            "sid": row["sid"],
            "signal_at": row["signal_at"],
            "score": float("nan"),
            "reason": "OK",
        } for row in rows]

    bad = _custom_model("BAD", predict_override=bad_predict)
    good = _custom_model("GOOD", params={"bias_scale": 1.0})

    work = tmp_path / "work-all-bad"
    out = tmp_path / "out-all-bad"
    kwargs = _seed_run(
        demo, tmp_path / "all-bad", budget=1, run_id="all-bad",
        work_dir=work, out_root=out,
    )
    try:
        run_training(demo.d1, None, registry={bad.name: bad}, **kwargs)
    except ValueError as exc:
        assert "NO_SUCCESSFUL_CANDIDATES" in str(exc)
    else:
        assert False, "expected failed model candidate not to publish a release"
    assert not out.exists()
    state_path = work / "training" / "all-bad" / "rsi_state.json"
    assert state_path.exists()
    assert "INVALID_PREDICTION" in state_path.read_text(encoding="utf-8")

    mixed = run_training(
        demo.d1, None, registry={bad.name: bad, good.name: good},
        **_seed_run(demo, tmp_path / "mixed", budget=2, run_id="mixed"),
    )
    trials = artifacts.read_rows(mixed, "trial")
    assert [(row["trial_id"], row["plugin"], row["status"]) for row in trials] == [
        ("trial_0", "BAD", "failed"),
        ("trial_1", "GOOD", "completed"),
    ]
    assert "INVALID_PREDICTION" in trials[0]["failure"]
    assert {row["model"] for row in artifacts.read_rows(mixed, "prediction")} == {"GOOD"}
    assert {row["plugin"] for row in artifacts.read_rows(mixed, "model_state")} == {"GOOD"}
    assert {row["plugin"] for row in artifacts.read_rows(mixed, "feature_binding")} == {"GOOD"}


def test_plugin_json_state_corruption_and_strict_reload(tmp_path):
    plugin = _custom_model(
        "CONST_RANK",
        version="1.5",
        output="trend_score",
        target="forward_return",
        state_format="custom.model_state/1",
    )
    registry = {plugin.name: plugin}
    envelope = {
        "state_format": "custom.model_state/1",
        "model_kind": "plugin_json",
        "plugin": "CONST_RANK",
        "plugin_version": "1.5",
        "output": "trend_score",
        "entity_kind": "security",
        "target": "forward_return",
        "feature_names": ["d1:close"],
        "params": {"bias_scale": 1.0},
        "entity": None,
        "state": {"bias": 0.25, "n": 10, "feature_names": ["d1:close"], "scale": 1.0},
    }

    try:
        loaded = model_from_json(json.dumps(envelope), registry=registry)
    except ValueError as exc:
        assert False, f"valid envelope rejected: {exc}"
    assert loaded == envelope["state"]
    assert loaded is not envelope["state"]

    def expect_invalid(text: str, code: str = "INVALID_MODEL_STATE") -> None:
        try:
            model_from_json(text, registry=registry)
        except ValueError as exc:
            assert str(exc).split(":", 1)[0] == code
        else:
            assert False, f"expected {code}"

    mutations = [
        {"state_format": "custom.model_state/2"},
        {"plugin_version": "9.9"},
        {"output": "other_score"},
        {"entity_kind": "market", "entity": "DEMO"},
        {"target": "other_target"},
        {"model_kind": "other"},
        {"feature_names": []},
        {"feature_names": ["d1:close", "d1:close"]},
        {"feature_names": [""]},
        {"params": []},
        {"entity": ""},
        {"params": {"alpha": float("nan")}},
        {"state": {"bias": float("nan")}},
    ]
    for override in mutations:
        altered = dict(envelope)
        altered.update(override)
        expect_invalid(json.dumps(altered))
    missing_state = dict(envelope)
    missing_state.pop("state")
    expect_invalid(json.dumps(missing_state))
    unknown = dict(envelope, plugin="UNKNOWN")
    expect_invalid(json.dumps(unknown), "UNKNOWN_PLUGIN")
    expect_invalid("not json")
    expect_invalid("[]")
    expect_invalid(json.dumps(envelope)[:-1])
    try:
        model_from_json(b"\x80\x04\x95garbage", registry=registry)
    except ValueError as exc:
        assert str(exc).split(":", 1)[0] == "INVALID_MODEL_STATE"
    else:
        assert False, "expected binary pickle-like text rejection"


def test_custom_model_spy_only_gets_mature_fit_samples_and_single_signal_inference(tmp_path):
    demo = publish_demo(tmp_path / "releases")
    calls: dict = {}
    plugin = _custom_model(
        "FLEX",
        output="trend_score",
        description="feature driven model",
        calls=calls,
        predict_mode="feature",
    )
    fold = TrainingFold(
        fold="fold_0",
        fit_start=demo.ts(0),
        fit_through=demo.ts(20),
        selection_through=demo.ts(20),
        score_start=demo.ts(35),
        score_end_excl=demo.ts(43),
        as_of=demo.ts(45),
    )
    release = run_training(
        demo.d1, None, registry={plugin.name: plugin},
        **_seed_run(demo, tmp_path, folds=(fold,), run_id="spy", budget=1),
    )
    predict_calls = list(calls.get("predict", []))
    fit_calls = list(calls.get("fit", []))
    assert {row["model"] for row in artifacts.read_rows(release, "prediction")} == {"FLEX"}
    predictions = artifacts.read_rows(release, "prediction")
    assert predictions
    score_signals = {row["signal_at"] for row in predictions}
    assert score_signals == {demo.ts(index) for index in range(35, 43)}
    assert len(fit_calls) == 1
    fit_call = fit_calls[0]
    assert fit_call["n"] > 0
    assert min(fit_call["signals"]) >= demo.ts(0)
    assert max(fit_call["signals"]) <= demo.ts(20)
    assert fit_call["sample_keys"] == ["features", "label", "sid", "signal_at"]
    assert len(predict_calls) == len(score_signals)
    seen_signals = []
    for predict_call in predict_calls:
        rows = predict_call["rows"]
        assert rows
        assert len({row["signal_at"] for row in rows}) == 1
        seen_signals.append(rows[0]["signal_at"])
        assert predict_call["keys"] == ["features", "sid", "signal_at"]
    assert sorted(seen_signals) == sorted(score_signals)
    # Changing later data does not alter predictions made before the change.
    variant = publish_demo(tmp_path / "variant", late_revision_multiplier=9.0)
    variant_calls: dict = {}
    variant_plugin = _custom_model(
        "FLEX",
        output="trend_score",
        description="feature driven model",
        calls=variant_calls,
        predict_mode="feature",
    )
    variant_release = run_training(
        variant.d1, None, registry={variant_plugin.name: variant_plugin},
        **_seed_run(variant, tmp_path / "vrun", folds=(fold,), run_id="spy", budget=1),
    )
    base_scores = {
        (row["fold"], row["sid"], row["signal_at"]): row["score"]
        for row in predictions if row["fold"] == "fold_0"
    }
    variant_scores = {
        (row["fold"], row["sid"], row["signal_at"]): row["score"]
        for row in artifacts.read_rows(variant_release, "prediction")
        if row["fold"] == "fold_0"
    }
    assert set(base_scores) == set(variant_scores)
    for key in base_scores:
        assert base_scores[key] == variant_scores[key]
