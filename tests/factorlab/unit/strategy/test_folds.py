"""L4 per-fold slice planning and materialization through the slice port."""
from __future__ import annotations

import json

import pytest

from factorlab.strategy.deps import bind_dependencies
from factorlab.strategy.errors import StrategyError
from factorlab.strategy.folds import FoldWindow, materialize_fold_slices
from tests.factorlab.unit.strategy.helpers import (
    K0,
    K1,
    K2,
    O0,
    O1,
    O2,
    S0,
    S1,
    S2,
    T0,
    T1,
    T2,
    FakeSlices,
    bar,
    factor_value,
    prediction,
    publish_dataset,
    publish_factor,
    publish_model,
)


def _bound(tmp_path):
    root = tmp_path / "rel"
    d = publish_dataset(
        root,
        [
            bar("A", T0, K0, 100.0, 101.0, open_at=O0),
            bar("A", T1, K1, 101.0, 102.0, open_at=O1),
            bar("A", T2, K2, 102.0, 103.0, open_at=O2),
        ],
        membership=[
            {
                "sid": "A",
                "start": "2024-01-01T00:00:00.000000Z",
                "end_excl": None,
                "available_at": "2024-01-01T00:00:00.000000Z",
            }
        ],
    )
    f = publish_factor(
        root,
        [
            factor_value("A", S0, S0, "MOM_20", 0.1),
            factor_value("A", S0, S2, "MOM_20", 0.2),  # late revision after as_of
            factor_value("A", S1, S1, "MOM_20", 0.3),
        ],
        dataset_path=d,
    )
    m = publish_model(
        root,
        [
            prediction("A", S0, S0, 0.5),
            prediction("A", S1, S1, 0.6),
            prediction("A", S2, S2, 0.7),
        ],
        dataset_path=d,
        factor_path=f,
    )
    return bind_dependencies(d, factor=f, model=m)


def test_fold_window_validates_and_defaults_as_of():
    window = FoldWindow(fold="f0", purpose="search", start=S0, end_excl=T1)
    start, end_excl, as_of, lookback = window.normalised()
    assert (start, end_excl, as_of) == (S0, T1, T1)
    assert lookback is None
    explicit = FoldWindow(fold="f0", purpose="decision", start=T1, end_excl=T2, as_of=S2, lookback_start=S0)
    assert explicit.normalised() == (T1, T2, S2, S0)
    with pytest.raises(StrategyError) as info:
        FoldWindow(fold="f0", purpose="search", start=T1, end_excl=T1).normalised()
    assert info.value.code == "FOLD_WINDOW"
    with pytest.raises(StrategyError) as info:
        FoldWindow(fold="", purpose="search", start=S0, end_excl=T1).normalised()
    assert info.value.code == "FOLD_WINDOW"
    with pytest.raises(StrategyError) as info:
        FoldWindow(fold="f0", purpose="search", start=S0, end_excl=T1, as_of=O0).normalised()
    assert info.value.code == "FOLD_WINDOW"


def test_materialize_fold_slices_creates_isolated_per_fold_slices(tmp_path):
    bound = _bound(tmp_path)
    fake = FakeSlices()
    window = FoldWindow(fold="f0", purpose="search", start=S0, end_excl=T2, as_of=S1)
    result = materialize_fold_slices(
        bound,
        window,
        dest=tmp_path / "work",
        run="run-1",
        layer="strategy",
        slices=fake,
    )
    assert (result.fold, result.purpose, result.start, result.end_excl, result.as_of) == (
        "f0",
        "search",
        S0,
        T2,
        S1,
    )
    assert set(result.rows) == {"bars", "membership", "factor_value", "prediction"}
    assert [row["signal_at"] for row in result.rows["prediction"]] == [S0, S1]
    # The revision available after as_of and the row at the exclusive end are filtered out.
    assert [(row["signal_at"], row["available_at"], row["value"]) for row in result.rows["factor_value"]] == [
        (S0, S0, 0.1),
        (S1, S1, 0.3),
    ]
    assert [row["bar_end"] for row in result.rows["bars"]] == [T1]
    assert "open_at" in result.columns["bars"]
    assert "model" in result.columns["prediction"]
    assert set(result.manifests) == {"bars", "membership", "factor_value", "prediction"}
    for manifest in result.manifests.values():
        assert json.loads(manifest.read_text(encoding="utf-8"))["fold"] == "f0"
    by_table = {call["table"]: call for call in fake.calls}
    assert set(by_table) == {"bars", "membership", "factor_value", "prediction"}
    assert by_table["bars"]["time_col"] == "bar_end"
    assert by_table["prediction"]["time_col"] == "signal_at"
    assert by_table["factor_value"]["time_col"] == "signal_at"
    assert by_table["membership"]["time_col"] == "start"
    assert by_table["membership"]["interval_end_col"] == "end_excl"
    assert by_table["membership"]["start"] == S0
    for call in fake.calls:
        assert call["fold"] == "f0" and call["purpose"] == "search"
        assert call["as_of"] == S1 and call["end_excl"] == T2
        assert call["key"] is None
        assert call["expected_sha"] == bound.releases[
            {"bars": "dataset", "membership": "dataset", "factor_value": "factor", "prediction": "model"}[call["table"]]
        ]


def test_materialize_fold_slices_dataset_only(tmp_path):
    root = tmp_path / "rel"
    d = publish_dataset(root, [bar("A", T0, K0, 100.0, 101.0, open_at=O0)])
    bound = bind_dependencies(d)
    fake = FakeSlices()
    result = materialize_fold_slices(
        bound,
        FoldWindow(fold="f0", purpose="search", start=S0, end_excl=T1),
        dest=tmp_path / "work",
        run="run-1",
        slices=fake,
    )
    assert set(result.rows) == {"bars"}
    assert [call["table"] for call in fake.calls] == ["bars"]


def test_fold_slices_reject_invalid_port(tmp_path):
    bound = _bound(tmp_path)
    with pytest.raises(StrategyError) as info:
        materialize_fold_slices(
            bound,
            FoldWindow(fold="f0", purpose="search", start=S0, end_excl=T1),
            dest=tmp_path / "work",
            run="r",
            slices=object(),
        )
    assert info.value.code == "SLICE_UNAVAILABLE"


def test_materialize_fold_slices_with_real_slice_component(tmp_path):
    bound = _bound(tmp_path)
    window = FoldWindow(fold="f0", purpose="search", start=S0, end_excl=T2, as_of=S1)
    result = materialize_fold_slices(
        bound,
        window,
        dest=tmp_path / "real-work",
        run="run-real",
        layer="strategy",
        slices=None,
    )
    assert [row["signal_at"] for row in result.rows["prediction"]] == [S0, S1]
    assert [(row["signal_at"], row["available_at"], row["value"]) for row in result.rows["factor_value"]] == [
        (S0, S0, 0.1),
        (S1, S1, 0.3),
    ]
    assert [row["bar_end"] for row in result.rows["bars"]] == [T1]
    assert [row["sid"] for row in result.rows["membership"]] == ["A"]
    assert all(path.exists() for path in result.manifests.values())
