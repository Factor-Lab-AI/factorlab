"""Fit centered ridge regression on ordered features in one training fold."""

import math

import numpy as np

from factorlab.api import FrozenModel, ModelPlugin

NAME = "return_score"
VERSION = "2.0"
OUTPUT = "security_score"
ENTITY = "security"
TARGET = "forward_open_return"


def fit(samples: list[dict], features: tuple[str, ...], params: dict, context: dict) -> FrozenModel:
    ridge = params["ridge"]
    if type(ridge) not in (float, int) or not math.isfinite(ridge) or ridge < 0:
        raise ValueError("INVALID_RIDGE")
    complete = [row for row in samples if row["label"] is not None
                and all(row["features"][key] is not None for key in features)]
    if len(complete) < 2:
        raise ValueError("INSUFFICIENT_TRAINING_PAIRS")
    x = np.array([[row["features"][key] for key in features] for row in complete], dtype=float)
    y = np.array([row["label"] for row in complete], dtype=float)
    means = x.mean(axis=0)
    intercept = float(y.mean())
    if ridge == 0 and not np.any(x - means):
        raise ValueError("INVALID_VARIANCE")
    # Appending sqrt(lambda) * I penalizes slopes but keeps the intercept free.
    design = np.vstack((x - means, math.sqrt(ridge) * np.eye(len(features))))
    target = np.concatenate((y - intercept, np.zeros(len(features))))
    weights = np.linalg.lstsq(design, target, rcond=None)[0]
    return FrozenModel(NAME, VERSION, OUTPUT, ENTITY, TARGET,
                       tuple(features), tuple(means.tolist()), (1.0,) * len(features),
                       tuple(weights.tolist()), intercept, dict(params))


def predict(model: FrozenModel, rows: list[dict]) -> list[dict]:
    predictions = []
    for row in rows:
        score = model.intercept
        reason = "OK"
        for index, feature in enumerate(model.feature_names):
            value = row["features"][feature]
            if value is None:
                reason = "IMPUTED"  # The fold mean contributes zero after centering.
            else:
                score += model.weights[index] * (value - model.mean[index])
        predictions.append({
            "sid": row["sid"], "signal_at": row["signal_at"],
            "score": score, "reason": reason,
        })
    return predictions


def build() -> ModelPlugin:
    return ModelPlugin(NAME, VERSION, OUTPUT, ENTITY, TARGET, "Centered ridge regression",
                       {"ridge": 0.01}, fit, predict)
