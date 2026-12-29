"""Unit tests for the layer-local L2 RSI loop (budget, stop, resume, history)."""
from __future__ import annotations

import copy
import json

import pytest

from factorlab.mining.rsi import Candidate, CandidateResult, initial_state, resume, run_rsi, stop


def _candidate(cid, parent=None, name="F"):
    return Candidate(
        candidate_id=cid,
        parent=parent,
        hypothesis=f"hypothesis for {cid}",
        params={"window": 20},
        plugin=name,
        plugin_version="1.0",
        implementation_sha256="a" * 64,
        seed=7,
        inputs=("d1:abc",),
    )


def _metric(fold, value, known="2025-01-10T21:00:00.000000Z"):
    return {"fold": fold, "metric": "mean_rank_ic", "value": value, "n_obs": 4,
            "n_expected": 4, "reason": "OK", "known_at": known}


def test_two_independent_rounds_keep_parents_hypotheses_metrics_and_selection(tmp_path):
    state_path = tmp_path / "rsi_state.json"
    calls = []

    def proposer(used, history):
        calls.append(("proposer", used, len(history)))
        if used == 0:
            return _candidate("trial_0", parent=None)
        if used == 1:
            return _candidate("trial_1", parent="trial_0", name="G")
        return None

    def evaluator(candidate, history):
        calls.append(("evaluator", candidate.candidate_id, len(history)))
        value = 0.1 if candidate.candidate_id == "trial_0" else -0.05
        return CandidateResult(candidate_id=candidate.candidate_id,
                               metrics=(_metric("fold_0", value),))

    def selector(round_index, history):
        best = max(history, key=lambda row: row["metrics"][0]["value"])
        rows = []
        for row in history:
            selected = int(row["candidate"]["candidate_id"] == best["candidate"]["candidate_id"])
            reason = "SELECTED_BEST" if selected else "NO_IMPROVEMENT"
            rows.append({"candidate_id": row["candidate"]["candidate_id"],
                         "parent": row["candidate"]["parent"] or "",
                         "selected": selected, "reason": reason,
                         "metric_name": "mean_rank_ic",
                         "metric_value": row["metrics"][0]["value"],
                         "selection_through": row["metrics"][0]["known_at"]})
        return rows

    state = initial_state(run_id="rsi-test", budget=2, seed=7)
    out = run_rsi(state, proposer=proposer, evaluator=evaluator, selector=selector,
                  state_path=state_path)
    assert out["used"] == 2
    assert out["stop_reason"] == "BUDGET_EXHAUSTED"
    assert [row["candidate"]["candidate_id"] for row in out["history"]] == ["trial_0", "trial_1"]
    assert out["history"][1]["candidate"]["parent"] == "trial_0"
    assert out["history"][1]["metrics"][0]["value"] == -0.05  # negative result kept
    assert out["history"][0]["elimination_reason"] == ""
    assert out["history"][1]["elimination_reason"] == "NO_IMPROVEMENT"
    selected_rows = [row for row in out["selection"] if row["candidate_id"] == "trial_0"]
    assert selected_rows[-1]["selected"] == 1
    assert any(row["candidate_id"] == "trial_1" and row["selected"] == 0 for row in out["selection"])
    assert calls.count(("proposer", 2, 2)) == 0
    on_disk = json.loads(state_path.read_text(encoding="utf-8"))
    assert on_disk == out

    # Exhausted budget: a new call proposes nothing and appends nothing.
    again = run_rsi(out, proposer=proposer, evaluator=evaluator, selector=selector)
    assert again["used"] == 2
    assert len(again["history"]) == 2


def test_resume_from_saved_state_continues_remaining_budget():
    seen = []

    def proposer(used, history):
        seen.append(used)
        return _candidate(f"trial_{used}", parent=history[-1]["candidate"]["candidate_id"] if history else None)

    def evaluator(candidate, history):
        return CandidateResult(candidate_id=candidate.candidate_id,
                               metrics=(_metric("fold_0", 0.01 * (len(history) + 1)),))

    first = run_rsi(initial_state(run_id="r", budget=1, seed=1), proposer=proposer, evaluator=evaluator)
    assert first["used"] == 1
    resumed = copy.deepcopy(first)
    resumed["budget"] = 2
    second = run_rsi(resumed, proposer=proposer, evaluator=evaluator)
    assert second["used"] == 2
    assert [row["candidate"]["candidate_id"] for row in second["history"]] == ["trial_0", "trial_1"]
    assert second["history"][1]["candidate"]["parent"] == "trial_0"
    assert seen == [0, 1]


def test_stop_condition_and_explicit_stop_block_further_candidates():
    proposer_calls = []

    def proposer(used, history):
        proposer_calls.append(used)
        return _candidate(f"trial_{used}")

    def evaluator(candidate, history):
        return CandidateResult(candidate_id=candidate.candidate_id, metrics=(_metric("fold_0", 0.0),))

    state = initial_state(run_id="r", budget=5, seed=1)
    stopped = run_rsi(state, proposer=proposer,
                      stop_condition=lambda s: True if s["used"] == 1 else False,
                      evaluator=evaluator)
    assert stopped["used"] == 1
    assert stopped["stopped"] is True
    assert stopped["stop_reason"] == "STOP_CONDITION"
    blocked = run_rsi(stopped, proposer=proposer, evaluator=evaluator)
    assert blocked["used"] == 1 and proposer_calls == [0]

    explicit = stop(initial_state(run_id="r", budget=5, seed=1), "USER_STOP")
    assert explicit["stopped"] is True and explicit["stop_reason"] == "USER_STOP"
    assert run_rsi(explicit, proposer=proposer, evaluator=evaluator)["used"] == 0
    assert proposer_calls == [0]

    reopened = resume(explicit)
    assert reopened["stopped"] is False and reopened["stop_reason"] is None
    assert run_rsi(reopened, proposer=proposer, evaluator=evaluator)["used"] == 5


def test_failed_trial_is_recorded_and_consumes_budget():
    def proposer(used, history):
        return _candidate(f"trial_{used}")

    def evaluator(candidate, history):
        if candidate.candidate_id == "trial_0":
            raise RuntimeError("boom")
        return CandidateResult(candidate_id=candidate.candidate_id, metrics=(_metric("fold_0", 0.2),))

    result = run_rsi(initial_state(run_id="r", budget=2, seed=1), proposer=proposer, evaluator=evaluator)
    assert result["used"] == 2
    assert result["history"][0]["failure"] == "RuntimeError: boom"
    assert result["history"][0]["metrics"] == []
    assert result["history"][1]["failure"] == ""


def test_no_candidates_stops_and_duplicate_candidate_id_rejected():
    empty = run_rsi(initial_state(run_id="r", budget=3, seed=1),
                    proposer=lambda used, history: None,
                    evaluator=lambda c, h: CandidateResult(c.candidate_id, ()))
    assert empty["used"] == 0 and empty["stop_reason"] == "NO_CANDIDATES"

    state = initial_state(run_id="r", budget=2, seed=1)
    with pytest.raises(ValueError) as exc:
        run_rsi(state,
                proposer=lambda used, history: _candidate("trial_0"),
                evaluator=lambda c, h: CandidateResult(c.candidate_id, ()))
    assert str(exc.value) == "DUPLICATE_CANDIDATE"
