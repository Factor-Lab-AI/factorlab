"""L4 transaction strategy package: dependencies, folds, decisions, RSI selection, replay and S publishing."""
from __future__ import annotations

from .decisions import Decision, DecisionPlan, StrategyCandidate, build_decisions
from .deps import BoundInputs, TimingAudit, bind_dependencies, check_factor_timing, check_prediction_timing
from .errors import StrategyError
from .folds import FoldSlices, FoldWindow, materialize_fold_slices
from .publish import publish_strategy, strategy_tables
from .replay import ReplayConfig, build_replay_request, evaluate_replay
from .runner import StrategyResult, run_strategy
from .selection import (
    RankingRow,
    RsiPolicy,
    StopDecision,
    TrialResult,
    rank_candidates,
    select_winner,
    should_stop,
)

__all__ = [
    "BoundInputs",
    "Decision",
    "DecisionPlan",
    "FoldSlices",
    "FoldWindow",
    "RankingRow",
    "ReplayConfig",
    "RsiPolicy",
    "StopDecision",
    "StrategyCandidate",
    "StrategyError",
    "StrategyResult",
    "TimingAudit",
    "TrialResult",
    "bind_dependencies",
    "build_decisions",
    "build_replay_request",
    "check_factor_timing",
    "check_prediction_timing",
    "evaluate_replay",
    "materialize_fold_slices",
    "publish_strategy",
    "rank_candidates",
    "run_strategy",
    "select_winner",
    "should_stop",
    "strategy_tables",
]
