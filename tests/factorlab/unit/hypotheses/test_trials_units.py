"""Metric extraction edge cases for generated hypothesis plugins in trials."""

from __future__ import annotations

import pytest

from factorlab.io.artifacts import Table, describe, publish
from factorlab.six import trials


def _release(root, name="models", version="v1", *, predictions=(), labels=(), folds=()):
    tables = {
        "prediction": Table(
            columns={
                "model": "text", "fold": "text", "sid": "text",
                "signal_at": "instant", "score": {"type": "float64", "nullable": True},
                "selected": "int64",
            },
            key=("model", "fold", "sid", "signal_at"),
            rows=list(predictions),
        ),
        "label_value": Table(
            columns={
                "fold": "text", "stage": "text", "sid": "text",
                "signal_at": "instant",
                "label_known_at": {"type": "instant", "nullable": True},
                "value": {"type": "float64", "nullable": True},
                "usable": "int64",
            },
            key=("fold", "stage", "sid", "signal_at"),
            rows=list(labels),
        ),
        "fold": Table(
            columns={"fold": "text", "as_of": "instant"},
            key=("fold",),
            rows=list(folds),
        ),
    }
    path = publish(root, kind="model", name=name, version=version, tables=tables)
    return path, describe(path)


def _pred(sid="A", fold="search", model="m", score=1.0, selected=1,
          at="2025-01-02T16:00:00.000000Z", fold_key=None):
    return {
        "model": model, "fold": fold_key or fold, "sid": sid, "signal_at": at,
        "score": score, "selected": selected,
    }


def _label(sid="A", fold="search", stage="score", value=0.5, usable=1,
           known="2025-01-02T16:00:00.000000Z", at="2025-01-02T16:00:00.000000Z"):
    return {
        "fold": fold, "stage": stage, "sid": sid, "signal_at": at,
        "label_known_at": known, "value": value, "usable": usable,
    }


def test_neg_mse_matches_hand_computation_and_only_uses_search_score_labels(tmp_path):
    at = "2025-01-02T16:00:00.000000Z"
    as_of = "2025-01-03T16:00:00.000000Z"
    path, doc = _release(
        tmp_path,
        predictions=[
            _pred("A", score=1.0, at=at),
            _pred("B", score=2.0, at=at),
            _pred("C", score=3.0, at=at),
            _pred("D", fold="decision", score=100.0, at=at),
            _pred("E", fold="search", model="other", score=1.0, at=at),
            _pred("F", selected=0, score=1.0, at=at),
            _pred("A", score=9.0, at=at, fold_key="decision"),
        ],
        labels=[
            _label("A", value=0.5, at=at),  # error 0.5 -> 0.25
            _label("B", value=4.0, at=at),  # error -2 -> 4
            _label("C", value=5.0, at=at, stage="fit"),  # ignored wrong stage
            _label("D", fold="decision", value=1.0, at=at),  # ignored decision fold
            _label("E", value=1.0, at=at, usable=0),  # ignored unusable
            _label("F", value=1.0, at=at, known="2025-01-04T16:00:00.000000Z"),  # after as_of
        ],
        folds=[
            {"fold": "search", "as_of": as_of},
            {"fold": "decision", "as_of": "2025-01-10T16:00:00.000000Z"},
        ],
    )
    score, detail = trials._neg_mse(path, doc, "m")
    assert score == pytest.approx(-(0.25 + 4.0) / 2, abs=1e-12)
    assert detail == {
        "kind": "neg_mse",
        "definition": "-mean((score-label)^2) on search fold score labels",
        "fold": "search",
        "stage": "score",
        "n_obs": 2,
    }


def test_neg_mse_rejects_missing_search_fold_or_pairs_or_bad_scores(tmp_path):
    at = "2025-01-02T16:00:00.000000Z"
    as_of = "2025-01-03T16:00:00.000000Z"
    path, doc = _release(
        tmp_path / "a",
        folds=[{"fold": "decision", "as_of": as_of}],
        predictions=[_pred(at=at)],
        labels=[_label(at=at)],
    )
    with pytest.raises(ValueError) as caught:
        trials._neg_mse(path, doc, "m")
    assert str(caught.value) == "NO_SCORE"

    path, doc = _release(
        tmp_path / "b",
        folds=[{"fold": "search", "as_of": as_of}],
        predictions=[_pred(at=at, score=None), _pred("B", at=at, score=None)],
        labels=[_label(at=at), _label("B", at=at)],
    )
    with pytest.raises(ValueError) as caught:
        trials._neg_mse(path, doc, "m")
    assert str(caught.value) == "NO_SCORE"


def test_candidate_fixed_and_proposed_choices():
    options = {
        "catalog": {
            "L2": [
                {
                    "id": "hyp_a", "version": "1",
                    "params": {"lookback": 3},
                    "choices": {"lookback": [3, 5]},
                }
            ]
        }
    }
    config = {"layer": "L2", "seed": 7, "params": {"plugin": "hyp_a", "lookback": 5}}
    assert trials.candidate(options, config, {"index": 0, "proposal": {}}) == (
        "hyp_a", {"lookback": 5}
    )
    config = {"layer": "L2", "seed": 7, "params": {"plugin": "hyp_a"}}
    assert trials.candidate(options, config, {"index": 0, "proposal": {"lookback": 5}}) == (
        "hyp_a", {"lookback": 5}
    )
    with pytest.raises(StopIteration):
        trials.candidate(options, config, {"index": 0, "proposal": {"lookback": 4}})


def test_result_mismatch_and_none_metric(tmp_path):
    path, doc = _release(
        tmp_path / "a",
        folds=[{"fold": "search", "as_of": "2025-01-03T16:00:00.000000Z"}],
    )
    with pytest.raises(ValueError) as caught:
        trials._result(
            path, "search/v/published/factor/other/v1",
            {"releases": {}}, {}, "m", {}, "neg_mse",
        )
    assert str(caught.value) == "TRIAL_MISMATCH"

    root = tmp_path / "b"
    root.mkdir()
    path = publish(
        root, kind="model", name="models", version="v1",
        tables={
            "metric": Table(
                columns={"name": "text", "value": {"type": "float64", "nullable": True}},
                key=("name",),
                rows=[{"name": "mean_rank_ic", "value": None}],
            )
        },
    )
    with pytest.raises(ValueError) as caught:
        trials._result(
            path, "search/v/published/model/models/v1",
            {"releases": {}}, {}, "m", {}, "mean_rank_ic",
        )
    assert str(caught.value) == "NO_SCORE"
