"""L3 model plugins with per-fold frozen preprocessing and JSON state."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .causal import parse_instant

STATE_FORMAT = "factorlab.model_state/1"


@dataclass(frozen=True, slots=True)
class FrozenModel:
    plugin: str
    plugin_version: str
    output: str
    entity_kind: str
    target: str
    feature_names: tuple[str, ...]
    mean: tuple[float, ...]
    scale: tuple[float, ...]
    weights: tuple[float, ...]
    intercept: float
    params: Mapping[str, Any]
    entity: str | None = None
    state_format: str = STATE_FORMAT

    def to_state_dict(self) -> dict[str, Any]:
        return {
            "state_format": self.state_format,
            "plugin": self.plugin,
            "plugin_version": self.plugin_version,
            "output": self.output,
            "entity_kind": self.entity_kind,
            "target": self.target,
            "feature_names": list(self.feature_names),
            "mean": list(self.mean),
            "scale": list(self.scale),
            "weights": list(self.weights),
            "intercept": self.intercept,
            "params": dict(self.params),
            "entity": self.entity,
        }


@dataclass(frozen=True, slots=True)
class ModelPlugin:
    name: str
    version: str
    output: str
    entity_kind: str
    target: str
    description: str
    default_params: Mapping[str, Any]
    fit: Callable[..., Any]
    predict: Callable[..., list[dict[str, Any]]]
    preprocessor: str = "plugin_defined"
    state_format: str = STATE_FORMAT


PLUGIN_MODEL_KIND = "plugin_json"
_ALLOWED_ENTITY_KINDS = ("security", "market")


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _ridge_lambda(params: Mapping[str, Any]) -> float:
    value = params.get("ridge_lambda", 0.001)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("INVALID_LAMBDA")
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        raise ValueError("INVALID_LAMBDA")
    return number


def _fit_linear(
    samples: Sequence[Mapping[str, Any]],
    feature_names: Sequence[str],
    params: Mapping[str, Any],
    *,
    plugin: str,
    version: str,
    output: str,
    entity_kind: str,
    target: str,
    entity: str | None = None,
) -> FrozenModel:
    names = tuple(feature_names)
    if not names or len(set(names)) != len(names):
        raise ValueError("INVALID_FEATURES")
    if not samples:
        raise ValueError("NO_TRAIN_SAMPLES")
    lam = _ridge_lambda(params)
    means: list[float] = []
    scales: list[float] = []
    for name in names:
        values = []
        for sample in samples:
            raw = _finite(sample["features"].get(name))
            if raw is not None:
                values.append(raw)
        if values:
            mean = sum(values) / len(values)
            variance = sum((value - mean) ** 2 for value in values) / len(values)
            std = math.sqrt(variance)
        else:
            mean = 0.0
            std = 0.0
        scale = std if std > 1e-12 else 1.0
        means.append(mean)
        scales.append(scale)
    n, p = len(samples), len(names)
    z = np.zeros((n, p), dtype=np.float64)
    y = np.zeros(n, dtype=np.float64)
    for i, sample in enumerate(samples):
        label = _finite(sample.get("label"))
        if label is None:
            raise ValueError("INVALID_LABEL")
        y[i] = label
        features = sample["features"]
        for j, name in enumerate(names):
            raw = _finite(features.get(name))
            if raw is not None:
                z[i, j] = (raw - means[j]) / scales[j]
    design = np.concatenate([np.ones((n, 1), dtype=np.float64), z], axis=1)
    penalty = np.eye(p + 1, dtype=np.float64) * lam
    penalty[0, 0] = 0.0
    lhs = design.T @ design + penalty
    rhs = design.T @ y
    try:
        solution = np.linalg.solve(lhs, rhs)
    except np.linalg.LinAlgError:
        solution = np.linalg.lstsq(design, y, rcond=None)[0]
    intercept = float(solution[0])
    weights = tuple(float(value) for value in solution[1:])
    stored_params = {key: value for key, value in params.items() if key != "ridge_lambda"}
    stored_params["ridge_lambda"] = lam
    return FrozenModel(
        plugin=plugin,
        plugin_version=version,
        output=output,
        entity_kind=entity_kind,
        target=target,
        feature_names=names,
        mean=tuple(means),
        scale=tuple(scales),
        weights=weights,
        intercept=intercept,
        params=stored_params,
        entity=entity,
    )


def _linear_score(model: FrozenModel, features: Mapping[str, Any]) -> tuple[float, bool]:
    total = model.intercept
    any_finite = False
    for j, name in enumerate(model.feature_names):
        raw = _finite(features.get(name))
        if raw is None:
            continue
        any_finite = True
        total += model.weights[j] * ((raw - model.mean[j]) / model.scale[j])
    return float(total), any_finite


def _fit_security(
    samples: Sequence[Mapping[str, Any]],
    feature_names: Sequence[str],
    params: Mapping[str, Any],
    context: Mapping[str, Any] | None = None,
) -> FrozenModel:
    return _fit_linear(
        samples, feature_names, params,
        plugin="linear_rank", version="1.0", output="security_score",
        entity_kind="security", target="forward_open_return",
    )


def _predict_security(
    model: FrozenModel,
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for row in rows:
        score, any_finite = _linear_score(model, row.get("features", {}))
        result.append({
            "sid": row["sid"],
            "signal_at": row["signal_at"],
            "score": score,
            "reason": "OK" if any_finite else "IMPUTED",
        })
    return result


def _fit_market(
    samples: Sequence[Mapping[str, Any]],
    feature_names: Sequence[str],
    params: Mapping[str, Any],
    context: Mapping[str, Any] | None = None,
) -> FrozenModel:
    entity = (context or {}).get("market_entity")
    if not isinstance(entity, str) or not entity:
        raise ValueError("MISSING_MARKET_ENTITY")
    if not samples:
        raise ValueError("NO_TRAIN_SAMPLES")
    names = tuple(feature_names)
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for sample in samples:
        grouped.setdefault(sample["signal_at"], []).append(sample)
    market_samples: list[dict[str, Any]] = []
    for signal_at in sorted(grouped, key=parse_instant):
        rows = grouped[signal_at]
        features: dict[str, float | None] = {}
        for name in names:
            values = []
            for row in rows:
                raw = _finite(row["features"].get(name))
                if raw is not None:
                    values.append(raw)
            features[name] = sum(values) / len(values) if values else None
        labels = []
        for row in rows:
            label = _finite(row.get("label"))
            if label is None:
                raise ValueError("INVALID_LABEL")
            labels.append(label)
        market_samples.append({
            "sid": entity,
            "signal_at": signal_at,
            "features": features,
            "label": sum(labels) / len(labels),
        })
    return _fit_linear(
        market_samples, names, params,
        plugin="market_timing", version="1.0", output="market_timing",
        entity_kind="market", target="market_forward_open_return", entity=entity,
    )


def _predict_market(
    model: FrozenModel,
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    if not isinstance(model.entity, str) or not model.entity:
        raise ValueError("MISSING_MARKET_ENTITY")
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["signal_at"], []).append(row)
    result: list[dict[str, Any]] = []
    for signal_at in sorted(grouped, key=parse_instant):
        group = grouped[signal_at]
        features: dict[str, float | None] = {}
        for name in model.feature_names:
            values = []
            for row in group:
                raw = _finite(row.get("features", {}).get(name))
                if raw is not None:
                    values.append(raw)
            features[name] = sum(values) / len(values) if values else None
        score, any_finite = _linear_score(model, features)
        result.append({
            "sid": model.entity,
            "signal_at": signal_at,
            "score": score,
            "reason": "OK" if any_finite else "IMPUTED",
        })
    return result


def _validate_plugin(plugin: ModelPlugin) -> None:
    for field in ("name", "version", "output", "target", "preprocessor", "state_format"):
        value = getattr(plugin, field)
        if not isinstance(value, str) or not value:
            raise ValueError(f"INVALID_PLUGIN: {field} must be a non-empty string")
    if plugin.entity_kind not in _ALLOWED_ENTITY_KINDS:
        raise ValueError("INVALID_PLUGIN: entity_kind must be security or market")
    if not isinstance(plugin.description, str):
        raise ValueError("INVALID_PLUGIN: description must be a string")
    if not isinstance(plugin.default_params, Mapping):
        raise ValueError("INVALID_PLUGIN: default_params must be a mapping")
    try:
        json.dumps(dict(plugin.default_params), allow_nan=False, sort_keys=True)
    except (TypeError, ValueError):
        raise ValueError("INVALID_PLUGIN: default_params must be JSON serializable") from None
    if not callable(plugin.fit):
        raise ValueError("INVALID_PLUGIN: fit must be callable")
    if not callable(plugin.predict):
        raise ValueError("INVALID_PLUGIN: predict must be callable")


def _plugins_from_registry(
    registry: Mapping[str, ModelPlugin],
) -> dict[str, ModelPlugin]:
    if not isinstance(registry, Mapping):
        raise ValueError("INVALID_REGISTRY: registry must be a mapping")
    if len(registry) == 0:
        raise ValueError("EMPTY_REGISTRY: registry must not be empty")
    plugins: dict[str, ModelPlugin] = {}
    for key, plugin in registry.items():
        if not isinstance(key, str) or not key:
            raise ValueError("INVALID_PLUGIN: registry keys must be non-empty strings")
        if not isinstance(plugin, ModelPlugin):
            raise ValueError("INVALID_PLUGIN: registry values must be ModelPlugin instances")
        _validate_plugin(plugin)
        if key != plugin.name:
            raise ValueError("PLUGIN_NAME_MISMATCH: registry key must match plugin name")
        if plugin.name in plugins:
            raise ValueError("DUPLICATE_PLUGIN: duplicate plugin name")
        plugins[key] = plugin
    return plugins


def model_plugins(
    registry: Mapping[str, ModelPlugin] | None = None,
) -> dict[str, ModelPlugin]:
    """Registered L3 plugins keyed by stable plugin name.

    ``None`` returns the built-in plugins; a mapping replaces them after validation.
    """
    if registry is not None:
        return _plugins_from_registry(registry)
    return {
        "linear_rank": ModelPlugin(
            name="linear_rank",
            version="1.0",
            output="security_score",
            entity_kind="security",
            target="forward_open_return",
            description="fold-frozen standardized ridge regression producing security scores",
            default_params={"ridge_lambda": 0.001},
            fit=_fit_security,
            predict=_predict_security,
            state_format=STATE_FORMAT,
        ),
        "market_timing": ModelPlugin(
            name="market_timing",
            version="1.0",
            output="market_timing",
            entity_kind="market",
            target="market_forward_open_return",
            description="fold-frozen linear timing on equal-weight market features",
            default_params={"ridge_lambda": 0.001},
            fit=_fit_market,
            predict=_predict_market,
            state_format=STATE_FORMAT,
        ),
    }


def _check_json_value(value: Any) -> None:
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("INVALID_MODEL_STATE")
        return
    if isinstance(value, list):
        for item in value:
            _check_json_value(item)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("INVALID_MODEL_STATE")
            _check_json_value(item)
        return
    raise ValueError("INVALID_MODEL_STATE")


def _canonical_state(payload: Mapping[str, Any]) -> str:
    _check_json_value(dict(payload))
    try:
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError):
        raise ValueError("INVALID_MODEL_STATE") from None


def _validate_feature_names(value: object) -> list[str]:
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(name, str) or not name for name in value)
        or len(set(value)) != len(value)
    ):
        raise ValueError("INVALID_MODEL_STATE")
    return value


def _validate_entity(value: object, entity_kind: str) -> str | None:
    if value is not None and (not isinstance(value, str) or not value):
        raise ValueError("INVALID_MODEL_STATE")
    if entity_kind == "market" and not value:
        raise ValueError("INVALID_MODEL_STATE")
    return value


def _model_state_payload(
    plugin: ModelPlugin,
    model: Any,
    *,
    feature_names: Sequence[str] | None = None,
    params: Mapping[str, Any] | None = None,
    entity: str | None = None,
) -> dict[str, Any]:
    if isinstance(model, FrozenModel):
        if (
            model.plugin != plugin.name
            or model.plugin_version != plugin.version
            or model.output != plugin.output
            or model.entity_kind != plugin.entity_kind
            or model.target != plugin.target
            or model.state_format != plugin.state_format
        ):
            raise ValueError("INVALID_MODEL_STATE")
        _validate_feature_names(list(model.feature_names))
        _validate_entity(model.entity, plugin.entity_kind)
        payload = model.to_state_dict()
        _check_json_value(payload)
        return payload
    if isinstance(model, Mapping):
        if feature_names is None:
            raise ValueError("INVALID_MODEL_STATE")
        names = _validate_feature_names(list(feature_names))
        if params is None:
            checked_params: dict[str, Any] = {}
        elif isinstance(params, Mapping):
            checked_params = dict(params)
        else:
            raise ValueError("INVALID_MODEL_STATE")
        checked_entity = _validate_entity(entity, plugin.entity_kind)
        state = dict(model)
        payload = {
            "state_format": plugin.state_format,
            "model_kind": PLUGIN_MODEL_KIND,
            "plugin": plugin.name,
            "plugin_version": plugin.version,
            "output": plugin.output,
            "entity_kind": plugin.entity_kind,
            "target": plugin.target,
            "feature_names": names,
            "params": checked_params,
            "entity": checked_entity,
            "state": state,
        }
        _check_json_value(payload)
        return payload
    raise ValueError("INVALID_MODEL_STATE")


def model_state_json(
    model: Any,
    *,
    plugin: ModelPlugin | None = None,
    feature_names: Sequence[str] | None = None,
    params: Mapping[str, Any] | None = None,
    entity: str | None = None,
) -> str:
    """Canonical JSON text of a frozen model state."""
    if isinstance(model, FrozenModel):
        if plugin is not None:
            return _canonical_state(_model_state_payload(plugin, model))
        return _canonical_state(model.to_state_dict())
    if plugin is not None:
        return _canonical_state(_model_state_payload(
            plugin, model,
            feature_names=feature_names, params=params, entity=entity,
        ))
    if isinstance(model, Mapping):
        return _canonical_state(dict(model))
    raise ValueError("INVALID_MODEL_STATE")


def model_state_sha256(
    model: Any,
    *,
    plugin: ModelPlugin | None = None,
    feature_names: Sequence[str] | None = None,
    params: Mapping[str, Any] | None = None,
    entity: str | None = None,
) -> str:
    """Content digest of the canonical frozen model state."""
    text = model_state_json(
        model,
        plugin=plugin,
        feature_names=feature_names,
        params=params,
        entity=entity,
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _number_list(value: object, field: str) -> tuple[float, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("INVALID_MODEL_STATE")
    numbers = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError("INVALID_MODEL_STATE")
        number = float(item)
        if not math.isfinite(number):
            raise ValueError("INVALID_MODEL_STATE")
        numbers.append(number)
    return tuple(numbers)


def _strict_json_loads(text: object) -> dict[str, Any]:
    if not isinstance(text, str):
        raise ValueError("INVALID_MODEL_STATE")

    def reject_constant(value: str) -> None:
        raise ValueError("INVALID_MODEL_STATE")

    try:
        payload = json.loads(text, parse_constant=reject_constant)
    except (TypeError, ValueError):
        raise ValueError("INVALID_MODEL_STATE") from None
    if not isinstance(payload, dict):
        raise ValueError("INVALID_MODEL_STATE")
    return payload


def model_from_json(
    text: str,
    *,
    registry: Mapping[str, ModelPlugin] | None = None,
) -> Any:
    """Reload and validate a frozen model state from canonical JSON text."""
    payload = _strict_json_loads(text)
    plugin_name = payload.get("plugin")
    plugins = model_plugins(registry)
    if not isinstance(plugin_name, str) or plugin_name not in plugins:
        raise ValueError("UNKNOWN_PLUGIN")
    plugin = plugins[plugin_name]
    if payload.get("state_format") != plugin.state_format:
        raise ValueError("INVALID_MODEL_STATE")
    if (
        payload.get("plugin_version") != plugin.version
        or payload.get("output") != plugin.output
        or payload.get("entity_kind") != plugin.entity_kind
        or payload.get("target") != plugin.target
    ):
        raise ValueError("INVALID_MODEL_STATE")
    feature_names = _validate_feature_names(payload.get("feature_names"))
    params = payload.get("params")
    if not isinstance(params, dict):
        raise ValueError("INVALID_MODEL_STATE")
    entity = _validate_entity(payload.get("entity"), plugin.entity_kind)
    model_kind = payload.get("model_kind")
    if model_kind is not None:
        if model_kind != PLUGIN_MODEL_KIND or "state" not in payload:
            raise ValueError("INVALID_MODEL_STATE")
        state = payload["state"]
        _check_json_value(state)
        return state
    mean = _number_list(payload.get("mean"), "mean")
    scale = _number_list(payload.get("scale"), "scale")
    weights = _number_list(payload.get("weights"), "weights")
    if not (len(mean) == len(scale) == len(weights) == len(feature_names)):
        raise ValueError("INVALID_MODEL_STATE")
    if any(value <= 0.0 for value in scale):
        raise ValueError("INVALID_MODEL_STATE")
    intercept = payload.get("intercept")
    if isinstance(intercept, bool) or not isinstance(intercept, (int, float)):
        raise ValueError("INVALID_MODEL_STATE")
    intercept_value = float(intercept)
    if not math.isfinite(intercept_value):
        raise ValueError("INVALID_MODEL_STATE")
    return FrozenModel(
        plugin=plugin.name,
        plugin_version=plugin.version,
        output=plugin.output,
        entity_kind=plugin.entity_kind,
        target=plugin.target,
        feature_names=tuple(feature_names),
        mean=mean,
        scale=scale,
        weights=weights,
        intercept=intercept_value,
        params=dict(params),
        entity=entity,
    )
