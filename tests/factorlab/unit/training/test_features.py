"""Unit tests for L3 causal feature assembly from F factor values and D1 bars."""
from __future__ import annotations

import pytest

from factorlab.training.features import feature_values, parse_feature_tokens


def _ts(day: int) -> str:
    return f"2025-01-{day:02d}T21:00:00.000000Z"


def test_parse_feature_tokens_validates_and_preserves_order():
    assert parse_feature_tokens(["factor:MOM_20", "d1:close", "d1:volume"]) == (
        "factor:MOM_20", "d1:close", "d1:volume"
    )
    for bad in (["unknown:x"], ["d1:high"], ["factor:"], ["factor:A", "factor:A"]):
        with pytest.raises(ValueError) as exc:
            parse_feature_tokens(bad)
        assert str(exc.value) in {"UNKNOWN_FEATURE", "DUPLICATE_FEATURE"}
    with pytest.raises(ValueError) as exc:
        parse_feature_tokens([])
    assert str(exc.value) == "EMPTY_FEATURES"


def test_feature_values_are_causal_for_factor_revisions_and_raw_bars():
    factors = [
        {"name": "MOM_20", "sid": "S1", "signal_at": _ts(5), "available_at": _ts(5), "value": 0.1},
        {"name": "MOM_20", "sid": "S1", "signal_at": _ts(5), "available_at": _ts(6), "value": 0.9},
        {"name": "REPORT_NP_YOY", "sid": "S1", "signal_at": _ts(5), "available_at": _ts(5), "value": None},
        {"name": "MOM_20", "sid": "S2", "signal_at": _ts(5), "available_at": _ts(5), "value": 0.2},
    ]
    bars = [
        {"sid": "S1", "bar_end": _ts(4), "available_at": _ts(4), "open": 10.0, "close": 11.0, "volume": 100.0},
        {"sid": "S1", "bar_end": _ts(5), "available_at": _ts(5), "open": 12.0, "close": 13.0, "volume": 200.0},
        {"sid": "S1", "bar_end": _ts(5), "available_at": _ts(6), "open": 99.0, "close": 99.0, "volume": 999.0},
    ]
    tokens = ("factor:REPORT_NP_YOY", "factor:MOM_20", "d1:open", "d1:close", "d1:volume")
    values = feature_values(tokens, sid="S1", signal_at=_ts(5), factor_rows=factors, bar_rows=bars)
    assert values == {
        "factor:REPORT_NP_YOY": None,
        "factor:MOM_20": 0.1,
        "d1:open": 12.0,
        "d1:close": 13.0,
        "d1:volume": 200.0,
    }
    later = feature_values(("factor:MOM_20",), sid="S1", signal_at=_ts(6), factor_rows=factors, bar_rows=bars)
    assert later == {"factor:MOM_20": 0.9}
    missing = feature_values(("factor:MOM_20", "d1:close"), sid="S3", signal_at=_ts(5),
                             factor_rows=factors, bar_rows=bars)
    assert missing == {"factor:MOM_20": None, "d1:close": None}


def test_feature_values_reject_ambiguous_factor_revision():
    factors = [
        {"name": "MOM_20", "sid": "S1", "signal_at": _ts(5), "available_at": _ts(5), "value": 0.1},
        {"name": "MOM_20", "sid": "S1", "signal_at": _ts(5), "available_at": _ts(5), "value": 0.2},
    ]
    with pytest.raises(ValueError) as exc:
        feature_values(("factor:MOM_20",), sid="S1", signal_at=_ts(5), factor_rows=factors, bar_rows=[])
    assert str(exc.value) == "AMBIGUOUS_REVISION"

def test_visible_feature_precedence_is_observation_then_revision():
    factors = [dict(name="A",sid="S1",signal_at=_ts(signal),available_at=_ts(known),value=value)
               for signal,known,value in ((3,6,30.),(5,5,50.),(8,7,80.))]
    assert feature_values(["factor:A"],sid="S1",signal_at=_ts(7),factor_rows=factors,bar_rows=[])=={"factor:A":50.}
