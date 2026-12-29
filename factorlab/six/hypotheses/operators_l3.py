"""Controlled L3 model operators with fold-frozen state."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from factorlab.training.plugins import FrozenModel

_OPERATORS = ("label_mean", "ridge_linear")


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _validate_params(operator: str, params: Mapping[str, Any]) -> float:
    if operator not in _OPERATORS:
        raise ValueError("UNKNOWN_OPERATOR")
    if not isinstance(params, Mapping):
        raise ValueError("PARAM_MISMATCH")
    key = "offset" if operator == "label_mean" else "ridge_lambda"
    if set(params) != {key}:
        raise ValueError("PARAM_MISMATCH")
    value = params[key]
    if type(value) is not float or not math.isfinite(value):
        raise ValueError("PARAM_MISMATCH")
    if operator == "label_mean":
        if abs(value) > 1e6:
            raise ValueError("PARAM_MISMATCH")
    elif not 0.0 <= value <= 1e6:
        raise ValueError("PARAM_MISMATCH")
    return value


def _feature_plan(
    features: Sequence[str],
    spec_features: Sequence[str],
) -> tuple[tuple[str, ...], list[int]]:
    names = tuple(features)
    spec = list(spec_features)
    if not spec or len(set(spec)) != len(spec) or any(name not in names for name in spec):
        raise ValueError("FEATURE_UNAVAILABLE")
    return names, [names.index(name) for name in spec]


def _labels(samples: Sequence[Mapping[str, Any]]) -> list[float]:
    if not samples:
        raise ValueError("NO_TRAIN_SAMPLES")
    labels: list[float] = []
    for sample in samples:
        label = _finite(sample.get("label"))
        if label is None:
            raise ValueError("INVALID_LABEL")
        labels.append(label)
    return labels


def _standardization(
    samples: Sequence[Mapping[str, Any]],
    feature_names: tuple[str, ...],
) -> tuple[list[float], list[float]]:
    means: list[float] = []
    scales: list[float] = []
    for name in feature_names:
        values = []
        for sample in samples:
            features = sample.get("features") or {}
            raw = _finite(features.get(name))
            if raw is not None:
                values.append(raw)
        if values:
            mean = sum(values) / len(values)
            variance = sum((item - mean) ** 2 for item in values) / len(values)
            std = math.sqrt(variance)
        else:
            mean = 0.0
            std = 0.0
        means.append(mean)
        scales.append(std if std > 1e-12 else 1.0)
    return means, scales


def _frozen_model(
    *,
    plugin: str,
    version: str,
    feature_names: tuple[str, ...],
    mean: tuple[float, ...],
    scale: tuple[float, ...],
    weights: tuple[float, ...],
    intercept: float,
    params: Mapping[str, Any],
) -> FrozenModel:
    return FrozenModel(
        plugin=plugin,
        plugin_version=version,
        output="security_score",
        entity_kind="security",
        target="forward_open_return",
        feature_names=feature_names,
        mean=mean,
        scale=scale,
        weights=weights,
        intercept=float(intercept),
        params=dict(params),
    )


def fit_model(
    operator: str,
    samples: Sequence[Mapping[str, Any]],
    features: Sequence[str],
    params: Mapping[str, Any],
    context: Mapping[str, Any],
    *,
    plugin: str,
    version: str,
    spec_features: Sequence[str],
) -> FrozenModel:
    """Fit a controlled L3 model operator; see generator contract section 2."""
    value = _validate_params(operator, params)
    feature_names, active = _feature_plan(features, spec_features)
    labels = _labels(samples)
    if operator == "label_mean":
        mean_label = sum(labels) / len(labels)
        return _frozen_model(
            plugin=plugin,
            version=version,
            feature_names=feature_names,
            mean=tuple(0.0 for _ in feature_names),
            scale=tuple(1.0 for _ in feature_names),
            weights=tuple(0.0 for _ in feature_names),
            intercept=mean_label + value,
            params={"offset": float(value)},
        )
    means, scales = _standardization(samples, feature_names)
    n, p = len(samples), len(feature_names)
    k = len(active)
    z = np.zeros((n, k), dtype=np.float64)
    y = np.asarray(labels, dtype=np.float64)
    for i, sample in enumerate(samples):
        features_map = sample.get("features") or {}
        for column, index in enumerate(active):
            raw = _finite(features_map.get(feature_names[index]))
            if raw is not None:
                z[i, column] = (raw - means[index]) / scales[index]
    design = np.concatenate([np.ones((n, 1), dtype=np.float64), z], axis=1)
    penalty = np.eye(k + 1, dtype=np.float64) * value
    penalty[0, 0] = 0.0
    lhs = design.T @ design + penalty
    rhs = design.T @ y
    try:
        solution = np.linalg.solve(lhs, rhs)
    except np.linalg.LinAlgError:
        solution = np.linalg.lstsq(design, y, rcond=None)[0]
    weights = [0.0] * p
    for column, index in enumerate(active):
        weights[index] = float(solution[column + 1])
    return _frozen_model(
        plugin=plugin,
        version=version,
        feature_names=feature_names,
        mean=tuple(means),
        scale=tuple(scales),
        weights=tuple(weights),
        intercept=float(solution[0]),
        params={"ridge_lambda": float(value)},
    )


def predict_model(
    model: FrozenModel,
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Predict with a reloaded controlled L3 model; see contract section 2."""
    result: list[dict[str, Any]] = []
    if "ridge_lambda" not in model.params:
        score = float(model.intercept)
        for row in rows:
            result.append({
                "sid": row["sid"],
                "signal_at": row["signal_at"],
                "score": score,
                "reason": "OK",
            })
        return result
    for row in rows:
        features = row.get("features") or {}
        total = float(model.intercept)
        missing = False
        for index, name in enumerate(model.feature_names):
            raw = _finite(features.get(name))
            if raw is None:
                missing = True
                continue
            total += model.weights[index] * ((raw - model.mean[index]) / model.scale[index])
        result.append({
            "sid": row["sid"],
            "signal_at": row["signal_at"],
            "score": float(total),
            "reason": "IMPUTED" if missing else "OK",
        })
    return result
