"""Hand-computed unit tests for controlled L4 strategy rule operators."""

from __future__ import annotations

import copy
import math

import pytest

from factorlab.six.hypotheses.operators_l4 import decide_rule
from factorlab.strategy.errors import StrategyError


def _rows(*pairs):
    return [{"sid": sid, "value": value} for sid, value in pairs]


def test_top_fixed_weight_hand_computed_ties_and_no_padding():
    visible = _rows(("B", 0.2), ("A", 0.2), ("C", None))
    before_visible = copy.deepcopy(visible)
    params = {"count": 2, "weight": 0.4, "ascending": False}
    before_params = copy.deepcopy(params)
    weights = decide_rule("top_fixed_weight", visible, params)
    assert weights == {"A": 0.4, "B": 0.4}
    assert all(type(weight) is float for weight in weights.values())
    assert visible == before_visible
    assert params == before_params

    assert decide_rule(
        "top_fixed_weight", visible, {"count": 1, "weight": 0.4, "ascending": False}
    ) == {"A": 0.4}
    assert decide_rule(
        "top_fixed_weight", _rows(("A", 0.2), ("B", None)),
        {"count": 2, "weight": 0.4, "ascending": False},
    ) == {"A": 0.4}
    assert decide_rule(
        "top_fixed_weight", _rows(("C", None)),
        {"count": 2, "weight": 0.4, "ascending": False},
    ) == {}
    assert decide_rule(
        "top_fixed_weight", [], {"count": 2, "weight": 0.4, "ascending": False}
    ) == {}

    # Fewer valid rows than count: no padding and len(chosen) * weight stays <= 1.
    assert decide_rule(
        "top_fixed_weight", _rows(("A", 0.2), ("B", None), ("C", None)),
        {"count": 3, "weight": 0.4, "ascending": False},
    ) == {"A": 0.4}

    # Weight 1 as int is accepted and returned as float.
    weights = decide_rule(
        "top_fixed_weight", _rows(("A", 1.0)), {"count": 1, "weight": 1, "ascending": False}
    )
    assert weights == {"A": 1.0}
    assert type(weights["A"]) is float


def test_top_fixed_weight_ascending_and_invalid_scores_ignored():
    visible = _rows(
        ("A", 0.1), ("B", 0.2), ("C", 0.2), ("D", None), ("E", True),
        ("F", "0.9"), ("G", math.nan), ("H", math.inf), ("I", math.nan),
    )
    weights = decide_rule(
        "top_fixed_weight", visible, {"count": 2, "weight": 0.4, "ascending": True}
    )
    assert weights == {"A": 0.4, "B": 0.4}
    # Interleaved invalid values never displace valid ones; int scores are accepted.
    mixed = [
        {"sid": "A", "value": 5},
        {"sid": "B", "value": -2.5},
        {"sid": "C", "value": float("-inf")},
    ]
    assert decide_rule(
        "top_fixed_weight", mixed, {"count": 2, "weight": 0.3, "ascending": True}
    ) == {"B": 0.3, "A": 0.3}


def test_top_equal_weight_hand_computed_and_ties():
    visible = _rows(("B", 0.2), ("A", 0.2), ("C", None))
    assert decide_rule("top_equal_weight", visible, {"count": 2, "ascending": False}) == {
        "A": 0.5,
        "B": 0.5,
    }
    assert decide_rule("top_equal_weight", visible, {"count": 1, "ascending": False}) == {
        "A": 1.0
    }
    ascending = _rows(("A", 0.1), ("B", 0.2), ("C", 0.2))
    assert decide_rule("top_equal_weight", ascending, {"count": 2, "ascending": True}) == {
        "A": 0.5,
        "B": 0.5,
    }
    three = decide_rule(
        "top_equal_weight", _rows(("A", 0.1), ("B", 0.2), ("C", 0.3)),
        {"count": 3, "ascending": False},
    )
    assert three == {"A": 1 / 3, "B": 1 / 3, "C": 1 / 3}
    assert sum(three.values()) == pytest.approx(1.0, abs=1e-12)
    assert decide_rule("top_equal_weight", _rows(("A", None)), {"count": 2, "ascending": False}) == {}
    assert decide_rule("top_equal_weight", [], {"count": 2, "ascending": False}) == {}


def test_top_fixed_weight_sum_limit():
    visible = _rows(("A", 0.3), ("B", 0.2), ("C", 0.1))
    with pytest.raises(StrategyError) as info:
        decide_rule("top_fixed_weight", visible, {"count": 3, "weight": 0.4, "ascending": False})
    assert info.value.code == "INVALID_WEIGHTS"
    # Full portfolio exactly 1.0 is allowed and not normalized.
    assert decide_rule(
        "top_fixed_weight", visible, {"count": 2, "weight": 0.5, "ascending": False}
    ) == {"A": 0.5, "B": 0.5}
    # Within tolerance of 1.0: 2 * 0.5000000000004 = 1.0000000000008 <= 1 + 1e-12.
    tolerated = decide_rule(
        "top_fixed_weight", visible, {"count": 2, "weight": 0.5000000000004, "ascending": False}
    )
    assert tolerated == {"A": 0.5000000000004, "B": 0.5000000000004}


def test_visible_row_errors_and_key_validation():
    for operator, params in (
        ("top_fixed_weight", {"count": 1, "weight": 0.4, "ascending": False}),
        ("top_equal_weight", {"count": 1, "ascending": False}),
    ):
        with pytest.raises(StrategyError) as info:
            decide_rule(operator, _rows(("A", 0.2), ("A", 0.3)), params)
        assert info.value.code == "KEY_AMBIGUOUS"
        # Duplicate sid is rejected even when values are empty.
        with pytest.raises(StrategyError) as info:
            decide_rule(operator, _rows(("A", None), ("A", None)), params)
        assert info.value.code == "KEY_AMBIGUOUS"
        for bad_row in (
            {"value": 0.1},
            {"sid": "", "value": 0.1},
            {"sid": None, "value": 0.1},
            {"sid": 123, "value": 0.1},
            ["A", 0.1],
        ):
            with pytest.raises(StrategyError) as info:
                decide_rule(operator, [bad_row], params)
            assert info.value.code == "ARTIFACT_SCHEMA"


@pytest.mark.parametrize(
    ("operator", "params"),
    [
        ("top_fixed_weight", {}),
        ("top_fixed_weight", {"count": 1, "weight": 0.4}),
        ("top_fixed_weight", {"count": 1, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": 0.4, "ascending": False, "extra": 1}),
        ("top_fixed_weight", {"count": 0, "weight": 0.4, "ascending": False}),
        ("top_fixed_weight", {"count": -1, "weight": 0.4, "ascending": False}),
        ("top_fixed_weight", {"count": 33, "weight": 0.4, "ascending": False}),
        ("top_fixed_weight", {"count": True, "weight": 0.4, "ascending": False}),
        ("top_fixed_weight", {"count": 1.0, "weight": 0.4, "ascending": False}),
        ("top_fixed_weight", {"count": "1", "weight": 0.4, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": 0, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": -0.1, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": 1.5, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": True, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": False, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": "0.4", "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": None, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": math.nan, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": math.inf, "ascending": False}),
        ("top_fixed_weight", {"count": 1, "weight": 0.4, "ascending": 1}),
        ("top_fixed_weight", {"count": 1, "weight": 0.4, "ascending": 0}),
        ("top_fixed_weight", {"count": 1, "weight": 0.4, "ascending": "false"}),
        ("top_fixed_weight", {"count": 1, "weight": 0.4, "ascending": None}),
        ("top_equal_weight", {}),
        ("top_equal_weight", {"count": 1}),
        ("top_equal_weight", {"count": 1, "ascending": False, "weight": 0.4}),
        ("top_equal_weight", {"count": 1, "ascending": False, "extra": 1}),
        ("top_equal_weight", {"count": 0, "ascending": False}),
        ("top_equal_weight", {"count": -1, "ascending": False}),
        ("top_equal_weight", {"count": 33, "ascending": False}),
        ("top_equal_weight", {"count": True, "ascending": False}),
        ("top_equal_weight", {"count": 1.0, "ascending": False}),
        ("top_equal_weight", {"count": "1", "ascending": False}),
        ("top_equal_weight", {"count": 1, "ascending": 1}),
        ("top_equal_weight", {"count": 1, "ascending": 0}),
        ("top_equal_weight", {"count": 1, "ascending": None}),
        ("unknown_rule", {"count": 1}),
        ("rank_top_n", {"n": 1}),
    ],
)
def test_bad_params_and_unknown_operator_rejected(operator, params):
    with pytest.raises(StrategyError) as info:
        decide_rule(operator, _rows(("A", 1.0)), params)
    assert info.value.code == "RULE_PARAMS"
    # Even an empty cross-section rejects bad params.
    with pytest.raises(StrategyError) as info:
        decide_rule(operator, [], params)
    assert info.value.code == "RULE_PARAMS"


def test_non_mapping_params_validation_order_and_boundary_count_accepted():
    with pytest.raises(StrategyError) as info:
        decide_rule("top_fixed_weight", _rows(("A", 1.0)), ["count", 1])
    assert info.value.code == "RULE_PARAMS"
    # Params are validated before rows.
    with pytest.raises(StrategyError) as info:
        decide_rule(
            "top_fixed_weight",
            _rows(("A", 1.0), ("A", 2.0)),
            {"count": 0, "weight": 0.4, "ascending": False},
        )
    assert info.value.code == "RULE_PARAMS"

    # Count boundary 32 accepted.
    rows = _rows(*[(f"S{i:02d}", float(i)) for i in range(32)])
    weights = decide_rule(
        "top_fixed_weight", rows, {"count": 32, "weight": 0.03, "ascending": False}
    )
    assert len(weights) == 32
    assert weights["S31"] == 0.03
    equal = decide_rule("top_equal_weight", rows, {"count": 32, "ascending": False})
    assert equal == {f"S{i:02d}": 1 / 32 for i in range(32)}
