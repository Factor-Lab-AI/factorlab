"""Independent PIT denominator and exact multi-source coverage checks."""

from __future__ import annotations

import json

import pytest

from factorlab.io.coverage import CoverageError, joint_coverage

T = "2026-03-04T21:00:00.000000Z"
U = "2026-03-05T21:00:00.000000Z"
E = [(f"S{i}", T) for i in range(10)]


def test_union_preserves_declared_denominator_across_training_and_scoring():
    # A has 8, B has 7. Only five coincide in the declared 10 security decisions.
    inputs = {"A": E[:8], "B": E[3:]}
    score = joint_coverage(iter(E), {name: iter(keys) for name, keys in inputs.items()})
    assert (score["expected"], score["valid"], score["ratio"]) == (10, 5, 0.5)
    assert score["missing"] == 5 and score["extra"] == 0
    assert score["sources"]["A"]["valid"] == 8
    assert score["sources"]["A"]["ratio"] == 0.8
    assert score["sources"]["B"]["valid"] == 7
    assert score["sources"]["B"]["ratio"] == 0.7
    assert score["missing_reasons"] == [
        {"code": "INPUT_MISSING", "sources": ["A"], "count": 2},
        {"code": "INPUT_MISSING", "sources": ["B"], "count": 3},
    ]
    assert score["missing_examples"][0] == {"sid": "S0", "signal_at": T, "sources": ["B"]}
    train = joint_coverage(E, {**inputs, "mature_label": E[4:]})
    assert (train["expected"], train["valid"], train["ratio"]) == (10, 4, 0.4)
    assert json.loads(json.dumps(score, allow_nan=False)) == score


def test_nonmembers_are_reported_even_if_all_inputs_observe_them():
    extra = [("S0", U), ("Z", T)]
    report = joint_coverage(E, {"F1": E + extra, "F2": E[:1] + extra[:1]})
    assert report["valid"] == 1 and report["extra"] == 2
    assert report["ratio"] == 0.1
    assert report["extra_examples"] == [{"sid": "S0", "signal_at": U}, {"sid": "Z", "signal_at": T}]
    assert report["sources"]["F1"]["extra"] == 2
    assert report["sources"]["F1"]["observed"] == 12
    assert report["sources"]["F1"]["valid"] == 10
    assert report["sources"]["F2"]["extra"] == 1
    assert report["sources"]["F2"]["missing"] == 9
    assert report["sources"]["F2"]["extra_examples"] == [{"sid": "S0", "signal_at": U}]


def test_one_key_missing_in_two_sources_counts_once_and_examples_are_bounded():
    a = joint_coverage(E, {"D": [], "F": []})
    b = joint_coverage(reversed(E), {"F": [], "D": []})
    assert json.dumps(a) == json.dumps(b)
    assert a["missing"] == 10 and a["valid"] == 0 and a["ratio"] == 0.0
    assert a["missing_reasons"] == [{"code": "INPUT_MISSING", "sources": ["D", "F"], "count": 10}]
    assert len(a["missing_examples"]) == len(a["sources"]["D"]["missing_examples"]) == 5
    assert a["missing_examples"][0]["sources"] == ["D", "F"]


@pytest.mark.parametrize("observed", [{}, {"A": []}, {"A": E}])
def test_empty_denominator_is_unevaluable(observed):
    report = joint_coverage([], observed)
    assert report["expected"] == report["valid"] == report["missing"] == 0
    assert report["ratio"] is None and report["reason"] == "NO_EXPECTED_SAMPLES"
    for source in report["sources"].values():
        assert source["ratio"] is None and source["extra"] == len(observed["A"])


def test_no_inputs_cannot_create_full_coverage():
    report = joint_coverage(E, {})
    assert report["valid"] == 0 and report["missing"] == len(E)
    assert report["reason"] == "NO_INPUTS" and report["ratio"] == 0.0


@pytest.mark.parametrize(
    "source,axis,rows",
    [
        (None, E + E[:1], E),
        ("D", E, E + E[:1]),
        ("D", [], E + E[:1]),
    ],
)
def test_duplicate_including_nonmembers_is_never_silently_deduplicated(source, axis, rows):
    with pytest.raises(CoverageError, match="KEY_AMBIGUOUS") as error:
        joint_coverage(iter(axis), {"D": iter(rows)})
    assert error.value.source == source
    assert error.value.key == E[0]


@pytest.mark.parametrize(
    "axis,observed",
    [
        ([("X",)], {"D": []}),
        ([("X", 1)], {"D": []}),
        (["XX"], {"D": []}),
        (E, {"D": [(" ", T)]}),
        (E, {"D": None}),
        (E, {1: []}),
        (E, {" ": []}),
        (E, []),
    ],
)
def test_invalid_input_cannot_contribute_to_coverage(axis, observed):
    with pytest.raises(CoverageError):
        joint_coverage(axis, observed)


def test_joint_coverage_matches_direct_three_way_intersection_for_all_small_inputs():
    # Exactly two PIT decisions, plus one key outside the target universe.
    target = {("X", T), ("X", U)}
    combinations = [
        {key for bit, key in enumerate([("X", T), ("X", U), ("Y", T)]) if mask & (1 << bit)}
        for mask in range(8)
    ]
    for a in combinations:
        for b in combinations:
            for c in combinations:
                result = joint_coverage(target, {"A": a, "B": b, "C": c})
                assert result["valid"] == len(target & a & b & c)
                assert result["extra"] == len((a | b | c) - target)
                assert sum(reason["count"] for reason in result["missing_reasons"]) == result["missing"]
                assert result["missing"] == len(target) - result["valid"]
