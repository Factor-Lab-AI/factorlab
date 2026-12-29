"""L4 decision-rule plugins and weight validation."""
from __future__ import annotations

import math

import pytest

from factorlab.strategy.errors import StrategyError
from factorlab.strategy.rules import (
    equal_all,
    get_rule,
    rank_top_n,
    register_rule,
    validate_weights,
)


def rows(*pairs):
    return [{"sid": sid, "value": value} for sid, value in pairs]


def test_rank_top_n_selects_descending_with_sid_tiebreak():
    weights = rank_top_n(rows(("A", 0.5), ("B", 1.0), ("C", 1.0), ("D", None)), {"n": 2})
    assert list(weights) == ["B", "C"]
    assert weights == {"B": 0.5, "C": 0.5}


def test_rank_top_n_caps_each_weight_and_leaves_cash():
    weights = rank_top_n(rows(("A", 0.9), ("B", 0.8), ("C", 0.1)), {"n": 2, "max_weight": 0.3})
    assert weights == {"A": 0.3, "B": 0.3}
    assert sum(weights.values()) <= 1.0 + 1e-12


def test_rank_top_n_ascending_and_empty_signal():
    weights = rank_top_n(rows(("A", 0.9), ("B", 0.2)), {"n": 1, "ascending": True})
    assert weights == {"B": 1.0}
    assert rank_top_n([], {"n": 2}) == {}
    assert rank_top_n(rows(("A", None), ("B", math.nan)), {"n": 2}) == {}


def test_rank_top_n_rejects_bad_params_and_duplicate_sids():
    for params in ({"n": 0}, {"n": True}, {"n": 2.0}, {"n": 1, "max_weight": 0}, {"n": 1, "max_weight": 1.5}, {"n": 1, "extra": 1}):
        with pytest.raises(StrategyError) as info:
            rank_top_n(rows(("A", 1.0)), params)
        assert info.value.code == "RULE_PARAMS"
    with pytest.raises(StrategyError) as info:
        rank_top_n(rows(("A", 1.0), ("A", 0.5)), {"n": 1})
    assert info.value.code == "KEY_AMBIGUOUS"


def test_equal_all_uses_all_sids_equally_and_caps():
    weights = equal_all(rows(("B", None), ("A", 7.0)), {})
    assert weights == {"A": 0.5, "B": 0.5}
    capped = equal_all(rows(("A", None), ("B", None), ("C", None)), {"max_weight": 0.25})
    assert capped == {"A": 0.25, "B": 0.25, "C": 0.25}
    assert equal_all([], {}) == {}
    with pytest.raises(StrategyError) as info:
        equal_all(rows(("A", None)), {"n": 2})
    assert info.value.code == "RULE_PARAMS"


def test_validate_weights_checks_bounds_types_and_allowed_sids():
    assert validate_weights({"A": 0.5, "B": 0.0}) == {"A": 0.5}
    assert validate_weights({"A": 0.5, "B": 0.5}) == {"A": 0.5, "B": 0.5}
    for bad in (
        {"A": -0.1},
        {"A": 1.1},
        {"A": math.nan},
        {"A": True},
        {"A": 0.6, "B": 0.5},
        {"": 0.5},
    ):
        with pytest.raises(StrategyError) as info:
            validate_weights(bad)
        assert info.value.code == "INVALID_WEIGHTS"
    with pytest.raises(StrategyError) as info:
        validate_weights({"A": 0.5}, allowed={"B"})
    assert info.value.code == "INVALID_WEIGHTS"


def test_rule_registry_can_be_replaced_without_touching_framework():
    custom = {"always_half": lambda visible, params: {visible[0]["sid"]: 0.5}}
    register_rule("always_half", custom["always_half"], registry=custom)
    rule = get_rule("always_half", custom)
    assert rule(rows(("A", 0.0)), {}) == {"A": 0.5}
    assert get_rule("rank_top_n") is rank_top_n
    with pytest.raises(StrategyError) as info:
        get_rule("missing_rule")
    assert info.value.code == "UNKNOWN_RULE"
