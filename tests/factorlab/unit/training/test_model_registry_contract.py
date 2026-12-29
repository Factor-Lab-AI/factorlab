"""Contract tests for L3 model plugin registry and strict JSON state loading."""
from __future__ import annotations

import dataclasses
import inspect
import json
import re
from collections.abc import Mapping
from typing import Any

import pytest

from factorlab.training.plugins import (
    FrozenModel,
    ModelPlugin,
    model_from_json,
    model_plugins,
    model_state_json,
)

EXISTING_FIELDS = (
    "name",
    "version",
    "output",
    "entity_kind",
    "target",
    "description",
    "default_params",
    "fit",
    "predict",
)
ALL_FIELDS = EXISTING_FIELDS + ("preprocessor", "state_format")


def _field_default(field: dataclasses.Field) -> Any:
    if field.default is not dataclasses.MISSING:
        return field.default
    if field.default_factory is not dataclasses.MISSING:
        return field.default_factory()
    raise AssertionError(f"ModelPlugin field {field.name} has no default")


def _require_model_plugin_fields() -> None:
    names = [field.name for field in dataclasses.fields(ModelPlugin)]
    assert names == list(ALL_FIELDS), f"ModelPlugin fields must be {list(ALL_FIELDS)}, got {names}"


def _make_plugin(**overrides: Any) -> ModelPlugin:
    _require_model_plugin_fields()
    values: dict[str, Any] = {
        "name": "custom_model",
        "version": "1.0",
        "output": "custom_score",
        "entity_kind": "security",
        "target": "forward_return",
        "description": "synthetic custom model",
        "default_params": {"alpha": 0.5},
        "fit": lambda *args, **kwargs: None,
        "predict": lambda *args, **kwargs: [],
        "preprocessor": "plugin_defined",
        "state_format": "factorlab.model_state/1",
    }
    values.update(overrides)
    return ModelPlugin(**values)


class _DuplicateKeyMapping(Mapping):
    """Mapping that iterates the same key twice, to exercise duplicate names."""

    def __init__(self, key: str, value: Any, repeats: int = 2) -> None:
        self._key = key
        self._value = value
        self._repeats = repeats

    def __getitem__(self, key: str) -> Any:
        if key != self._key:
            raise KeyError(key)
        return self._value

    def __iter__(self):
        for _ in range(self._repeats):
            yield self._key

    def __len__(self) -> int:
        return self._repeats


def _call_model_plugins(registry: Any) -> dict[str, ModelPlugin]:
    signature = inspect.signature(model_plugins)
    assert "registry" in signature.parameters, "model_plugins must accept registry"
    assert signature.parameters["registry"].default is None, "registry must default to None"
    return model_plugins(registry=registry)


_UNSET = object()


def _call_model_from_json(text: Any, registry: Any = _UNSET) -> Any:
    signature = inspect.signature(model_from_json)
    assert "registry" in signature.parameters, "model_from_json must accept registry"
    parameter = signature.parameters["registry"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY, "registry must be keyword-only"
    assert parameter.default is None, "registry must default to None"
    if registry is _UNSET:
        return model_from_json(text)
    return model_from_json(text, registry=registry)


def _assert_error(call, expected_code: str) -> None:
    with pytest.raises(ValueError) as exc:
        call()
    message = str(exc.value)
    match = re.match(r"[A-Z_]+", message)
    assert match is not None and match.group(0) == expected_code, (
        f"expected error code {expected_code}, got {message!r}"
    )


def _frozen_model(**overrides: Any) -> FrozenModel:
    values: dict[str, Any] = {
        "plugin": "linear_rank",
        "plugin_version": "1.0",
        "output": "security_score",
        "entity_kind": "security",
        "target": "forward_open_return",
        "feature_names": ("x",),
        "mean": (0.0,),
        "scale": (1.0,),
        "weights": (1.0,),
        "intercept": 0.5,
        "params": {"ridge_lambda": 0.001},
        "entity": None,
    }
    values.update(overrides)
    return FrozenModel(**values)


def _envelope(model_plugin: ModelPlugin, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "state_format": model_plugin.state_format,
        "model_kind": "plugin_json",
        "plugin": model_plugin.name,
        "plugin_version": model_plugin.version,
        "output": model_plugin.output,
        "entity_kind": model_plugin.entity_kind,
        "target": model_plugin.target,
        "feature_names": ["x", "y"],
        "params": {"alpha": 0.5},
        "entity": "DEMO" if model_plugin.entity_kind == "market" else None,
        "state": {
            "weights": [0.25, -0.5],
            "bias": 1.5,
            "label": "demo",
            "flags": [True, False, None],
            "nested": {"values": [1, 2.5]},
        },
    }
    payload.update(overrides)
    return payload


def _envelope_json(model_plugin: ModelPlugin, **overrides: Any) -> str:
    return json.dumps(_envelope(model_plugin, **overrides))


def test_model_plugin_fields_and_defaults():
    _require_model_plugin_fields()
    fields = {field.name: field for field in dataclasses.fields(ModelPlugin)}
    assert _field_default(fields["preprocessor"]) == "plugin_defined"
    assert _field_default(fields["state_format"]) == "factorlab.model_state/1"
    custom = _make_plugin(name="custom_model", output="custom_score", target="forward_return")
    assert custom.preprocessor == "plugin_defined"
    assert custom.state_format == "factorlab.model_state/1"
    positional = ModelPlugin(
        "custom_model",
        "1.0",
        "custom_score",
        "security",
        "forward_return",
        "synthetic",
        {},
        lambda *args, **kwargs: None,
        lambda *args, **kwargs: [],
    )
    assert positional.preprocessor == "plugin_defined"
    assert positional.state_format == "factorlab.model_state/1"
    explicit = _make_plugin(
        name="explicit_model",
        preprocessor="custom_preprocessor",
        state_format="custom.model_state/2",
    )
    assert explicit.preprocessor == "custom_preprocessor"
    assert explicit.state_format == "custom.model_state/2"


def test_model_plugins_none_returns_defaults_in_order():
    _require_model_plugin_fields()
    defaults = model_plugins()
    assert list(defaults) == ["linear_rank", "market_timing"]
    result = _call_model_plugins(None)
    assert list(result) == ["linear_rank", "market_timing"]
    assert result == defaults
    for plugin in result.values():
        assert plugin.preprocessor == "plugin_defined"
        assert plugin.state_format == "factorlab.model_state/1"


def test_model_plugins_custom_registry_replaces_defaults_preserves_order_and_returns_copy():
    zeta = _make_plugin(name="zeta")
    alpha = _make_plugin(
        name="alpha",
        version="2.0",
        entity_kind="market",
        output="market_timing",
        target="market_forward_return",
    )
    registry = {"zeta": zeta, "alpha": alpha}
    result = _call_model_plugins(registry)
    assert isinstance(result, dict)
    assert result is not registry
    assert list(result) == ["zeta", "alpha"]
    assert result == {"zeta": zeta, "alpha": alpha}
    assert "linear_rank" not in result and "market_timing" not in result
    result["INJECTED"] = zeta
    result.pop("zeta")
    assert list(registry) == ["zeta", "alpha"]
    assert registry == {"zeta": zeta, "alpha": alpha}


@pytest.mark.parametrize("registry", [[], (), "linear_rank", 1, 1.5, object()])
def test_model_plugins_rejects_non_mapping_registry(registry):
    _assert_error(lambda: _call_model_plugins(registry), "INVALID_REGISTRY")


def test_model_plugins_rejects_empty_registry():
    _assert_error(lambda: _call_model_plugins({}), "EMPTY_REGISTRY")


def test_model_plugins_rejects_invalid_keys_and_values():
    valid = _make_plugin(name="x")
    for key in ("", 123, None):
        _assert_error(lambda key=key: _call_model_plugins({key: valid}), "INVALID_PLUGIN")
    for value in (None, object(), "model", {"name": "x"}):
        _assert_error(lambda value=value: _call_model_plugins({"x": value}), "INVALID_PLUGIN")


def test_model_plugins_rejects_plugin_name_mismatch():
    plugin = _make_plugin(name="other")
    _assert_error(lambda: _call_model_plugins({"key": plugin}), "PLUGIN_NAME_MISMATCH")


def test_model_plugins_rejects_duplicate_plugin_name():
    plugin = _make_plugin(name="dup")
    registry = _DuplicateKeyMapping("dup", plugin)
    _assert_error(lambda: _call_model_plugins(registry), "DUPLICATE_PLUGIN")


def test_model_plugins_validates_entity_kind():
    plugin = _make_plugin(name="custom_model")
    for bad in ("sector", "Security", "MARKET", "", 123, None):
        broken = _make_plugin(name="custom_model", entity_kind=bad)
        _assert_error(lambda broken=broken: _call_model_plugins({"custom_model": broken}),
                      "INVALID_PLUGIN")
    security = _call_model_plugins({"custom_model": plugin})
    assert security["custom_model"].entity_kind == "security"
    market = _make_plugin(
        name="market_model",
        entity_kind="market",
        output="market_timing",
        target="market_forward_return",
    )
    assert _call_model_plugins({"market_model": market})["market_model"].entity_kind == "market"


def test_model_plugins_validates_required_string_fields():
    plugin = _make_plugin(name="custom_model")
    for field in ("version", "output", "target", "preprocessor", "state_format"):
        for bad in ("", 123, None):
            broken = _make_plugin(name="custom_model", **{field: bad})
            _assert_error(lambda broken=broken: _call_model_plugins({"custom_model": broken}),
                          "INVALID_PLUGIN")
    for bad_name in ("", 123, None):
        broken = _make_plugin(name=bad_name)
        registry = {bad_name: broken}
        _assert_error(lambda registry=registry: _call_model_plugins(registry), "INVALID_PLUGIN")


def test_model_plugins_validates_description():
    for bad in (123, None, ["description"]):
        broken = _make_plugin(name="custom_model", description=bad)
        _assert_error(lambda broken=broken: _call_model_plugins({"custom_model": broken}),
                      "INVALID_PLUGIN")
    empty_description = _make_plugin(name="empty_description", description="")
    result = _call_model_plugins({"empty_description": empty_description})
    assert result["empty_description"].description == ""


def test_model_plugins_validates_default_params():
    invalid = (
        [],
        "params",
        123,
        {"x": float("nan")},
        {"x": float("inf")},
        {"x": float("-inf")},
        {"nested": {"y": float("nan")}},
        {"x": object()},
        {"x": {1, 2}},
    )
    for default_params in invalid:
        broken = _make_plugin(name="custom_model", default_params=default_params)
        _assert_error(lambda broken=broken: _call_model_plugins({"custom_model": broken}),
                      "INVALID_PLUGIN")
    valid = _make_plugin(
        name="valid_params",
        default_params={"weights": [1, 2.5, None, True], "nested": {"k": "v"}},
    )
    assert _call_model_plugins({"valid_params": valid}) == {"valid_params": valid}


def test_model_plugins_validates_fit_and_predict_callables():
    for field in ("fit", "predict"):
        for bad in (None, "callable", 123, {"fn": True}):
            broken = _make_plugin(name="custom_model", **{field: bad})
            _assert_error(lambda broken=broken: _call_model_plugins({"custom_model": broken}),
                          "INVALID_PLUGIN")


def test_model_from_json_default_registry_roundtrip_and_strict_validation():
    model = _frozen_model()
    text = model_state_json(model)
    loaded = _call_model_from_json(text)
    assert isinstance(loaded, FrozenModel)
    assert model_state_json(loaded) == text
    explicit_none = _call_model_from_json(text, registry=None)
    assert isinstance(explicit_none, FrozenModel)
    assert model_state_json(explicit_none) == text


def test_model_from_json_rejects_invalid_json_and_garbage_types():
    invalid_texts = (
        "not-json",
        "",
        "{",
        "[]",
        "null",
        "42",
        '"text"',
        None,
        123,
        {"plugin": "linear_rank"},
        b"\x80\x04\x95garbage",
    )
    for bad in invalid_texts:
        _assert_error(lambda bad=bad: _call_model_from_json(bad), "INVALID_MODEL_STATE")


def test_model_from_json_default_registry_unknown_or_missing_plugin():
    for payload in ({"plugin": "unknown_model"}, {}):
        text = json.dumps(payload)
        _assert_error(lambda text=text: _call_model_from_json(text), "UNKNOWN_PLUGIN")


def test_model_from_json_default_registry_rejects_corrupt_frozen_state():
    base = _frozen_model().to_state_dict()
    mutations = [
        ("state_format", "factorlab.model_state/2"),
        ("plugin_version", "2.0"),
        ("output", "other_score"),
        ("entity_kind", "market"),
        ("target", "other_target"),
        ("feature_names", []),
        ("feature_names", ["x", "x"]),
        ("feature_names", [""]),
        ("feature_names", "x"),
        ("mean", []),
        ("scale", [0.0]),
        ("weights", [1.0, 2.0]),
        ("intercept", float("nan")),
        ("params", []),
        ("entity", ""),
    ]
    for field, value in mutations:
        payload = dict(base)
        payload[field] = value
        text = json.dumps(payload)
        _assert_error(lambda text=text: _call_model_from_json(text), "INVALID_MODEL_STATE")
    market_base = _frozen_model(
        plugin="market_timing",
        plugin_version="1.0",
        output="market_timing",
        entity_kind="market",
        target="market_forward_open_return",
        entity=None,
    ).to_state_dict()
    _assert_error(lambda: _call_model_from_json(json.dumps(market_base)), "INVALID_MODEL_STATE")


def test_model_from_json_custom_registry_replaces_default_lookup():
    custom = _make_plugin(
        name="custom_model",
        version="1.5",
        output="custom_score",
        target="forward_return",
        state_format="custom.model_state/1",
    )
    text = _envelope_json(custom)
    registry = {"custom_model": custom}
    loaded = _call_model_from_json(text, registry=registry)
    assert loaded == _envelope(custom)["state"]
    assert isinstance(loaded, dict)
    _assert_error(lambda: _call_model_from_json(text), "UNKNOWN_PLUGIN")
    default_text = model_state_json(_frozen_model())
    _assert_error(lambda: _call_model_from_json(default_text, registry=registry), "UNKNOWN_PLUGIN")


def test_model_from_json_custom_registry_supports_frozen_state():
    custom = _make_plugin(
        name="custom_model",
        version="1.2",
        output="custom_score",
        target="forward_return",
        state_format="factorlab.model_state/1",
    )
    model = _frozen_model(
        plugin="custom_model",
        plugin_version="1.2",
        output="custom_score",
        target="forward_return",
    )
    text = model_state_json(model)
    loaded = _call_model_from_json(text, registry={"custom_model": custom})
    assert isinstance(loaded, FrozenModel)
    assert model_state_json(loaded) == text
    mismatch = _make_plugin(
        name="custom_model",
        version="1.2",
        output="custom_score",
        target="forward_return",
        state_format="custom.model_state/1",
    )
    _assert_error(lambda: _call_model_from_json(text, registry={"custom_model": mismatch}),
                  "INVALID_MODEL_STATE")


def test_plugin_json_envelope_returns_deep_equal_state():
    custom = _make_plugin(
        name="custom_model",
        version="1.5",
        output="custom_score",
        target="forward_return",
        state_format="custom.model_state/1",
    )
    envelope = _envelope(custom)
    loaded = _call_model_from_json(json.dumps(envelope), registry={"custom_model": custom})
    assert loaded == envelope["state"]
    assert isinstance(loaded, dict)
    assert loaded is not envelope["state"]


def test_plugin_json_envelope_entity_rules():
    security = _make_plugin(
        name="custom_model",
        version="1.5",
        output="custom_score",
        target="forward_return",
        state_format="custom.model_state/1",
    )
    registry = {"custom_model": security}
    for entity in (None, "S1"):
        envelope = _envelope(security, entity=entity)
        loaded = _call_model_from_json(json.dumps(envelope), registry=registry)
        assert loaded == envelope["state"]
    for bad_entity in ("", 123, ["S1"]):
        envelope = _envelope(security, entity=bad_entity)
        text = json.dumps(envelope)
        _assert_error(lambda text=text: _call_model_from_json(text, registry=registry),
                      "INVALID_MODEL_STATE")
    market = _make_plugin(
        name="market_model",
        version="1.5",
        entity_kind="market",
        output="market_timing",
        target="market_forward_return",
        state_format="market.model_state/1",
    )
    market_registry = {"market_model": market}
    market_envelope = _envelope(market, entity="DEMO")
    loaded = _call_model_from_json(json.dumps(market_envelope), registry=market_registry)
    assert loaded == market_envelope["state"]
    for bad_entity in (None, ""):
        envelope = _envelope(market, entity=bad_entity)
        text = json.dumps(envelope)
        _assert_error(lambda text=text: _call_model_from_json(text, registry=market_registry),
                      "INVALID_MODEL_STATE")


def test_plugin_json_envelope_validates_feature_names_params_and_state():
    custom = _make_plugin(
        name="custom_model",
        version="1.5",
        output="custom_score",
        target="forward_return",
        state_format="custom.model_state/1",
    )
    registry = {"custom_model": custom}
    invalid_envelopes = []
    for feature_names in ([], ["x", "x"], [""], [123], "x", None):
        invalid_envelopes.append(_envelope(custom, feature_names=feature_names))
    for params in ([], "params", None, 123):
        invalid_envelopes.append(_envelope(custom, params=params))
    missing_feature_names = _envelope(custom)
    missing_feature_names.pop("feature_names")
    invalid_envelopes.append(missing_feature_names)
    missing_state = _envelope(custom)
    missing_state.pop("state")
    invalid_envelopes.append(missing_state)
    invalid_envelopes.append(_envelope(custom, state={"x": float("nan")}))
    invalid_envelopes.append(_envelope(custom, state={"x": [float("inf")]}))
    invalid_envelopes.append(_envelope(custom, state={"x": float("-inf")}))
    invalid_envelopes.append(_envelope(custom, params={"alpha": float("nan")}))
    for envelope in invalid_envelopes:
        text = json.dumps(envelope)
        _assert_error(lambda text=text: _call_model_from_json(text, registry=registry),
                      "INVALID_MODEL_STATE")
    valid = _envelope(custom, feature_names=["x"], params={"alpha": 1.0})
    assert _call_model_from_json(json.dumps(valid), registry=registry) == valid["state"]


def test_plugin_json_envelope_validates_metadata_and_state_format():
    custom = _make_plugin(
        name="custom_model",
        version="1.5",
        output="custom_score",
        target="forward_return",
        state_format="custom.model_state/1",
    )
    registry = {"custom_model": custom}
    mismatches = [
        {"state_format": "custom.model_state/2"},
        {"plugin_version": "9.9"},
        {"output": "other_score"},
        {"entity_kind": "market", "entity": "DEMO"},
        {"target": "other_target"},
    ]
    for overrides in mismatches:
        text = _envelope_json(custom, **overrides)
        _assert_error(lambda text=text: _call_model_from_json(text, registry=registry),
                      "INVALID_MODEL_STATE")
    unknown = _envelope(custom, plugin="unknown_model")
    text = json.dumps(unknown)
    _assert_error(lambda text=text: _call_model_from_json(text, registry=registry),
                  "UNKNOWN_PLUGIN")
    missing_plugin = _envelope(custom)
    missing_plugin.pop("plugin")
    text = json.dumps(missing_plugin)
    _assert_error(lambda text=text: _call_model_from_json(text, registry=registry),
                  "UNKNOWN_PLUGIN")
