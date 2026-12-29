"""Fit a one-feature linear model separately in each training fold."""

from __future__ import annotations

from statistics import fmean

from factorlab.api import FrozenModel, ModelPlugin


def fit(samples: list[dict], features: tuple[str, ...], params: dict, context: dict) -> FrozenModel:
    (key,) = features
    pairs = [(r["features"][key], r["label"]) for r in samples
             if r["features"][key] is not None and r["label"] is not None]
    if len(pairs) < 2:
        raise ValueError("INSUFFICIENT_TRAINING_PAIRS")
    mean_x = fmean(x for x, _ in pairs)
    mean_y = fmean(y for _, y in pairs)
    variance = sum((x - mean_x) ** 2 for x, _ in pairs)
    if not variance:
        raise ValueError("CONSTANT_FEATURE")
    slope = sum((x - mean_x) * (y - mean_y) for x, y in pairs) / (variance + params["ridge"])
    return FrozenModel("trend_score", "1.0", "security_score", "security",
                       "forward_open_return", (key,), (mean_x,), (1.0,), (slope,), mean_y, params)


def predict(model: FrozenModel, rows: list[dict]) -> list[dict]:
    result = []
    for row in rows:
        x = row["features"][model.feature_names[0]]
        score = model.intercept if x is None else model.intercept + model.weights[0] * (x - model.mean[0])
        result.append(dict(sid=row["sid"], signal_at=row["signal_at"], score=score,
                           reason="IMPUTED" if x is None else "OK"))
    return result


def build() -> ModelPlugin:
    return ModelPlugin("trend_score", "1.0", "security_score", "security",
                       "forward_open_return", "One-feature regression", {"ridge": 0.0}, fit, predict)
