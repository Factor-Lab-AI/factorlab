"""L4 dependency/version and point-in-time checks."""
from __future__ import annotations

import copy

import pytest

from factorlab.io.artifacts import Table, publish
from factorlab.strategy.deps import bind_dependencies, check_factor_timing, check_prediction_timing
from factorlab.strategy.errors import StrategyError
from tests.factorlab.unit.strategy.helpers import (
    DOMAIN,
    FIT,
    K0,
    SEL,
    S0,
    T0,
    bar,
    factor_value,
    prediction,
    publish_dataset,
    publish_factor,
    publish_model,
)


def _artifacts_tree(tmp_path):
    d = publish_dataset(
        tmp_path / "rel",
        [bar("A", T0, K0, 100.0, 101.0, open_at="2024-01-02T14:30:00.000000Z")],
        membership=[{"sid": "A", "start": "2024-01-01T00:00:00.000000Z", "end_excl": None, "available_at": "2024-01-01T00:00:00.000000Z"}],
    )
    f = publish_factor(
        tmp_path / "rel",
        [factor_value("A", S0, S0, "MOM_20", 0.1)],
        dataset_path=d,
    )
    m = publish_model(
        tmp_path / "rel",
        [prediction("A", S0, S0, 0.5)],
        dataset_path=d,
        factor_path=f,
    )
    return d, f, m


def test_bind_dependencies_accepts_valid_releases(tmp_path):
    d, f, m = _artifacts_tree(tmp_path)
    bound = bind_dependencies(d, factor=f, model=m)
    assert bound.dataset == d
    assert bound.factor == f
    assert bound.model == m
    assert bound.releases["dataset"] == bound.manifests["dataset"]["release_sha256"]
    assert bound.releases["factor"] == bound.manifests["factor"]["release_sha256"]
    assert bound.releases["model"] == bound.manifests["model"]["release_sha256"]
    assert [ref["alias"] for ref in bound.references] == ["dataset", "factor", "model"]
    assert bound.references[0]["kind"] == "dataset"
    assert bound.references[2]["release_sha256"] == bound.releases["model"]
    assert "bars" in bound.tables["dataset"] and "membership" in bound.tables["dataset"]
    assert "factor_value" in bound.tables["factor"]
    assert "prediction" in bound.tables["model"]


def test_bind_dependencies_supports_dataset_only(tmp_path):
    d = publish_dataset(tmp_path / "rel", [bar("A", T0, K0, 100.0, 101.0)])
    bound = bind_dependencies(d)
    assert bound.factor is None and bound.model is None
    assert [ref["alias"] for ref in bound.references] == ["dataset"]


def test_bind_dependencies_rejects_wrong_kind(tmp_path):
    d, f, _ = _artifacts_tree(tmp_path)
    with pytest.raises(StrategyError) as info:
        bind_dependencies(f, factor=None)
    assert info.value.code == "ARTIFACT_KIND"
    with pytest.raises(StrategyError) as info:
        bind_dependencies(d, factor=d)
    assert info.value.code == "ARTIFACT_KIND"


def test_bind_dependencies_rejects_missing_required_column(tmp_path):
    table = Table(
        columns={
            "sid": "text",
            "signal_at": "instant",
            "available_at": "instant",
            "score": "float64",
            "fold": "text",
            "fit_through": "instant",
            "selection_through": "instant",
        },
        key=["sid", "signal_at", "available_at"],
        rows=[
            {
                "sid": "A",
                "signal_at": S0,
                "available_at": S0,
                "score": 0.5,
                "fold": "f0",
                "fit_through": FIT,
                "selection_through": SEL,
            }
        ],
        clock={"event": "signal_at", "known": "available_at"},
        domain=DOMAIN,
    )
    m = publish(tmp_path / "rel", kind="model", name="BAD_M", version="r1", tables={"prediction": table})
    with pytest.raises(StrategyError) as info:
        bind_dependencies(_artifacts_tree(tmp_path)[0], model=m)
    assert info.value.code == "ARTIFACT_SCHEMA"
    assert info.value.context.get("column") == "is_oos"


def test_bind_dependencies_rejects_root_conflict(tmp_path):
    root = tmp_path / "rel"
    d1 = publish_dataset(root, [bar("A", T0, K0, 100.0, 101.0)], version="r1")
    d2 = publish_dataset(root, [bar("A", T0, K0, 200.0, 201.0)], version="r2")
    f = publish_factor(root, [factor_value("A", S0, S0, "MOM_20", 0.1)], dataset_path=d1)
    with pytest.raises(StrategyError) as info:
        bind_dependencies(d2, factor=f)
    assert info.value.code == "ROOT_CONFLICT"
    assert info.value.context.get("name") == "DEMO_D"


def test_bind_dependencies_rejects_domain_mismatch(tmp_path):
    root = tmp_path / "rel"
    d = publish_dataset(root, [bar("A", T0, K0, 100.0, 101.0)])
    other = dict(DOMAIN, market="CN", id_space="syn.cn.v1")
    f = publish_factor(root, [factor_value("A", S0, S0, "MOM_20", 0.1)], dataset_path=d, domain=other)
    with pytest.raises(StrategyError) as info:
        bind_dependencies(d, factor=f)
    assert info.value.code == "DOMAIN_MISMATCH"
    assert info.value.context.get("field") == "market"


def test_bind_dependencies_rejects_clock_not_pointing_to_available_at(tmp_path):
    d = publish_dataset(
        tmp_path / "rel",
        [bar("A", T0, K0, 100.0, 101.0)],
        clock={"event": "bar_end", "known": "bar_end"},
    )
    with pytest.raises(StrategyError) as info:
        bind_dependencies(d)
    assert info.value.code == "TIME_META"
    assert info.value.context.get("table") == "bars"


def test_bind_dependencies_rejects_corrupt_release(tmp_path):
    d, _, _ = _artifacts_tree(tmp_path)
    (d / "artifact.sqlite").write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        bind_dependencies(d)


def test_check_prediction_timing_keeps_only_oos_rows():
    rows = [
        prediction("A", S0, S0, 0.5),
        prediction("B", S0, S0, 0.1, is_oos=0),
    ]
    audit = check_prediction_timing(rows, eval_start="2024-01-02T00:00:00.000000Z")
    assert [row["sid"] for row in audit.accepted] == ["A"]
    assert len(audit.excluded) == 1
    assert audit.excluded[0]["reason"] == "IN_SAMPLE"
    assert audit.excluded[0]["sid"] == "B"
    assert audit.counts() == {"IN_SAMPLE": 1}


def test_check_prediction_timing_requires_fit_and_selection_strictly_before_start():
    eval_start = "2024-01-02T00:00:00.000000Z"
    with pytest.raises(StrategyError) as info:
        check_prediction_timing([prediction("A", S0, S0, 0.5, fit_through=eval_start)], eval_start=eval_start)
    assert info.value.code == "NOT_OOS"
    assert info.value.context.get("field") == "fit_through"
    with pytest.raises(StrategyError) as info:
        check_prediction_timing(
            [prediction("A", S0, S0, 0.5, selection_through="2024-01-02T00:00:00.000001Z")],
            eval_start=eval_start,
        )
    assert info.value.code == "NOT_OOS"
    assert info.value.context.get("field") == "selection_through"


def test_check_prediction_timing_rejects_rows_with_no_oos_rows():
    with pytest.raises(StrategyError) as info:
        check_prediction_timing([prediction("A", S0, S0, 0.5, is_oos=0)], eval_start="2024-01-02T00:00:00.000000Z")
    assert info.value.code == "NO_OOS_SIGNALS"


def test_check_prediction_timing_rejects_invalid_oos_flag():
    eval_start = "2024-01-02T00:00:00.000000Z"
    for bad in (2, True, "1", None):
        with pytest.raises(StrategyError) as info:
            check_prediction_timing([prediction("A", S0, S0, 0.5, is_oos=bad)], eval_start=eval_start)
        assert info.value.code == "INVALID_OOS_FLAG"


def test_check_prediction_timing_rejects_time_metadata_errors():
    eval_start = "2024-01-02T00:00:00.000000Z"
    bad_time = prediction("A", S0, S0, 0.5, fit_through="not-a-time")
    with pytest.raises(StrategyError) as info:
        check_prediction_timing([bad_time], eval_start=eval_start)
    assert info.value.code == "TIME_META"
    naive = prediction("A", S0, S0, 0.5, selection_through="2023-12-29T21:00:00")
    with pytest.raises(StrategyError) as info:
        check_prediction_timing([naive], eval_start=eval_start)
    assert info.value.code == "TIME_META"
    missing = copy.deepcopy(prediction("A", S0, S0, 0.5))
    del missing["available_at"]
    with pytest.raises(StrategyError) as info:
        check_prediction_timing([missing], eval_start=eval_start)
    assert info.value.code == "TIME_META"


def test_check_prediction_timing_rejects_duplicate_logical_keys():
    rows = [prediction("A", S0, S0, 0.5), prediction("A", S0, S0, 0.7)]
    with pytest.raises(StrategyError) as info:
        check_prediction_timing(rows, eval_start="2024-01-02T00:00:00.000000Z")
    assert info.value.code == "KEY_AMBIGUOUS"
    # Different models may share sid and signal_at; candidates filter by model.
    mixed = [prediction("A", S0, S0, 0.5, model="linear_rank"), prediction("A", S0, S0, 0.9, model="market_timing")]
    audit = check_prediction_timing(mixed, eval_start="2024-01-02T00:00:00.000000Z")
    assert len(audit.accepted) == 2


def test_check_factor_timing_keeps_revisions_and_rejects_duplicates_or_bad_time():
    rows = [
        factor_value("A", S0, S0, "MOM_20", 0.1),
        factor_value("B", S0, S0, "MOM_20", 0.2),
        factor_value("A", S0, "2024-01-03T21:05:00.000000Z", "MOM_20", 0.3),
    ]
    audit = check_factor_timing(rows)
    assert len(audit.accepted) == 3
    dup = rows + [factor_value("A", S0, S0, "MOM_20", 0.9)]
    with pytest.raises(StrategyError) as info:
        check_factor_timing(dup)
    assert info.value.code == "KEY_AMBIGUOUS"
    with pytest.raises(StrategyError) as info:
        check_factor_timing([factor_value("A", "2024-01-02T21:10:00", S0, "MOM_20", 0.1)])
    assert info.value.code == "TIME_META"


def test_check_prediction_timing_require_oos_false_keeps_in_sample_rows():
    rows = [prediction("A", S0, S0, 0.5), prediction("B", S0, S0, 0.1, is_oos=0)]
    audit = check_prediction_timing(rows, eval_start="2024-01-02T00:00:00.000000Z", require_oos=False)
    assert [row["sid"] for row in audit.accepted] == ["A", "B"]
    assert audit.excluded == ()
