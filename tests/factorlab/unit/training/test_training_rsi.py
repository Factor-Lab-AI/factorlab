"""Unit tests for L3 selection visibility and layer-local RSI loop."""
from __future__ import annotations

import json

import pytest

from factorlab.training.rsi import (
    Candidate,
    CandidateResult,
    initial_state,
    run_rsi,
    select_candidate,
    stop,
    resume,
)


def _metric(trial, fold, value, known, metric="mean_rank_ic", output="security_score"):
    return {"trial": trial, "fold": fold, "output": output, "metric": metric,
            "value": value, "known_at": known}


def test_select_candidate_ignores_metrics_known_after_selection_cutoff():
    candidates = [
        {"trial_id": "trial_0", "output": "security_score"},
        {"trial_id": "trial_1", "output": "security_score"},
    ]
    metrics = [
        _metric("trial_0", "fold_0", 0.10, "2025-01-10T21:00:00.000000Z"),
        _metric("trial_1", "fold_0", 0.20, "2025-01-10T21:00:00.000000Z"),
        _metric("trial_1", "fold_1", 0.90, "2025-03-10T21:00:00.000000Z"),
        _metric("trial_0", "fold_1", 0.01, "2025-03-10T21:00:00.000000Z"),
    ]
    chosen = select_candidate(
        metrics, candidates=candidates, output="security_score", metric_name="mean_rank_ic",
        selection_through="2025-02-01T00:00:00.000000Z", default="trial_0",
    )
    assert chosen["trial_id"] == "trial_1"
    assert chosen["reason"] == "SELECTED_VISIBLE_METRIC"
    assert chosen["metric_value"] == pytest.approx(0.20)
    assert chosen["observed_through"] == "2025-01-10T21:00:00.000000Z"
    # A huge future metric must not change a selection made before it exists.
    metrics_changed = [dict(row) for row in metrics]
    metrics_changed[2]["value"] = 100.0
    again = select_candidate(
        metrics_changed, candidates=candidates, output="security_score", metric_name="mean_rank_ic",
        selection_through="2025-02-01T00:00:00.000000Z", default="trial_0",
    )
    assert again == chosen


def test_select_candidate_defaults_before_any_visible_metric_and_filters_output():
    candidates = [
        {"trial_id": "trial_0", "output": "security_score"},
        {"trial_id": "trial_1", "output": "security_score"},
    ]
    metrics = [
        _metric("trial_1", "fold_0", 0.5, "2025-02-10T21:00:00.000000Z"),
        _metric("trial_1", "fold_0", 9.0, "2025-01-05T21:00:00.000000Z", output="market_timing"),
    ]
    before = select_candidate(
        metrics, candidates=candidates, output="security_score", metric_name="mean_rank_ic",
        selection_through="2025-02-01T00:00:00.000000Z", default="trial_0",
    )
    assert before["trial_id"] == "trial_0"
    assert before["reason"] == "DEFAULT"
    assert before["observed_through"] is None
    other_output = select_candidate(
        metrics, candidates=candidates, output="market_timing", metric_name="market_ic",
        selection_through="2025-02-01T00:00:00.000000Z", default="trial_0",
    )
    assert other_output["trial_id"] == "trial_0" and other_output["reason"] == "DEFAULT"
    tied = select_candidate(
        [
            _metric("trial_0", "fold_0", 0.3, "2025-01-10T21:00:00.000000Z"),
            _metric("trial_1", "fold_0", 0.3, "2025-01-10T21:00:00.000000Z"),
        ],
        candidates=candidates, output="security_score", metric_name="mean_rank_ic",
        selection_through="2025-02-01T00:00:00.000000Z", default="trial_0",
    )
    assert tied["trial_id"] == "trial_0"


def _candidate(cid, parent=None, plugin="linear_rank"):
    return Candidate(
        candidate_id=cid, parent=parent, hypothesis="h", params={"ridge_lambda": 0.001},
        plugin=plugin, plugin_version="1.0", implementation_sha256="b" * 64,
        seed=11, inputs=("d1:abc", "f:def"),
    )


def test_training_rsi_budget_resume_stop_failure_and_history(tmp_path):
    calls = []

    def proposer(used, history):
        calls.append(used)
        if used == 0:
            return _candidate("trial_0", parent=None, plugin="linear_rank")
        if used == 1:
            return _candidate("trial_1", parent="trial_0", plugin="market_timing")
        return None

    def evaluator(candidate, history):
        if candidate.candidate_id == "trial_0":
            raise RuntimeError("fit failed")
        return CandidateResult(candidate.candidate_id,
                               metrics=({"fold": "fold_0", "metric": "market_ic", "value": -0.1,
                                         "known_at": "2025-01-10T21:00:00.000000Z"},))

    state_path = tmp_path / "rsi.json"
    state = initial_state(run_id="l3", budget=2, seed=11)
    out = run_rsi(state, proposer=proposer, evaluator=evaluator, state_path=state_path)
    assert out["used"] == 2
    assert out["stop_reason"] == "BUDGET_EXHAUSTED"
    assert out["history"][0]["failure"] == "RuntimeError: fit failed"
    assert out["history"][1]["candidate"]["parent"] == "trial_0"
    assert out["history"][1]["metrics"][0]["value"] == -0.1
    assert json.loads(state_path.read_text(encoding="utf-8")) == out
    assert calls == [0, 1]
    # Exhausted budget creates no more candidates.
    again = run_rsi(out, proposer=proposer, evaluator=evaluator)
    assert again["used"] == 2 and calls == [0, 1]

    stopped = stop(initial_state(run_id="l3", budget=5, seed=11), "USER_STOP")
    assert run_rsi(stopped, proposer=proposer, evaluator=evaluator)["used"] == 0
    reopened = resume(stopped)
    assert reopened["stopped"] is False
    resumed = run_rsi(reopened, proposer=proposer, evaluator=evaluator)
    assert resumed["used"] == 2  # only two planned candidates exist
    assert resumed["stop_reason"] == "NO_CANDIDATES"


def test_training_rsi_rejects_duplicate_candidates():
    with pytest.raises(ValueError) as exc:
        run_rsi(initial_state(run_id="l3", budget=2, seed=1),
                proposer=lambda used, history: _candidate("same"),
                evaluator=lambda c, h: CandidateResult(c.candidate_id, ()))
    assert str(exc.value) == "DUPLICATE_CANDIDATE"
