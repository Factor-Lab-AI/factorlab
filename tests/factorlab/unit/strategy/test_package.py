"""L4 public surface and isolation checks."""
from __future__ import annotations

import ast
from pathlib import Path


def test_public_surface_is_exported():
    import factorlab.strategy as strategy

    expected = {
        "StrategyError",
        "BoundInputs",
        "TimingAudit",
        "bind_dependencies",
        "check_factor_timing",
        "check_prediction_timing",
        "FoldWindow",
        "FoldSlices",
        "materialize_fold_slices",
        "StrategyCandidate",
        "Decision",
        "DecisionPlan",
        "build_decisions",
        "RsiPolicy",
        "TrialResult",
        "RankingRow",
        "StopDecision",
        "rank_candidates",
        "select_winner",
        "should_stop",
        "ReplayConfig",
        "build_replay_request",
        "evaluate_replay",
        "strategy_tables",
        "publish_strategy",
        "StrategyResult",
        "run_strategy",
    }
    missing = expected - set(dir(strategy))
    assert not missing
    assert set(strategy.__all__) == expected


def test_strategy_package_has_no_forbidden_imports_or_effects():
    import factorlab.strategy as strategy

    root = Path(strategy.__file__).resolve().parent
    forbidden_prefixes = (
        "factorlab.simulation",
        "factorlab.web",
        "factorlab.training",
        "factorlab.mining",
        "factorlab.production",
        "factorlab.evaluation",
        "factorlab.factors",
        "factorlab.storage",
        "factorlab.market",
        "factorlab.adapters",
        "factorlab.jobs",
        "factorlab.consumers",
    )
    allowed_third_party = set()
    for path in sorted(root.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_prefixes), (path.name, alias.name)
                    assert alias.name.split(".")[0] in {
                        "__future__",
                        "collections",
                        "dataclasses",
                        "datetime",
                        "hashlib",
                        "json",
                        "math",
                        "pathlib",
                        "re",
                        "typing",
                        "factorlab",
                    } | allowed_third_party, (path.name, alias.name)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                assert not module.startswith(forbidden_prefixes), (path.name, module)
                if node.level == 0 and module:
                    assert module.split(".")[0] in {
                        "__future__",
                        "collections",
                        "dataclasses",
                        "datetime",
                        "hashlib",
                        "json",
                        "math",
                        "pathlib",
                        "re",
                        "typing",
                        "factorlab",
                    }, (path.name, module)
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    assert node.func.id != "print", path.name
                if isinstance(node.func, ast.Attribute):
                    assert node.func.attr not in {"now", "utcnow", "today", "time", "monotonic"}, (path.name, node.func.attr)
