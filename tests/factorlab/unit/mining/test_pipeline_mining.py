"""Integration tests for L2 run_mining with real P0 artifacts and slices."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from factorlab.io import artifacts
from factorlab.mining.pipeline import MiningFold, run_mining
from tests.factorlab.unit.mining.synthetic import (
    DOMAIN,
    SIDS,
    mining_folds,
    publish_demo,
)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("demo-data")
    return publish_demo(root / "releases")


def _expected_mom_rows(d1: Path, sid: str, signal_at: str, lookback: int = 20) -> float:
    bars = artifacts.read_rows(d1, "bars")
    visible = [
        row for row in bars
        if row["available_at"] <= signal_at and row["bar_end"] <= signal_at
    ]
    sessions = sorted({row["bar_end"] for row in visible})
    latest = {}
    for row in visible:
        key = (row["sid"], row["bar_end"])
        if key not in latest or row["available_at"] > latest[key]["available_at"]:
            latest[key] = row
    window = sessions[-(lookback + 1):]
    first = latest[(sid, window[0])]["close"]
    last = latest[(sid, window[-1])]["close"]
    return last / first - 1.0


def test_run_mining_publishes_f_release_with_causal_values_metrics_and_trials(demo, tmp_path):
    out_root = tmp_path / "artifacts"
    work_dir = tmp_path / "work"
    f_release = run_mining(
        demo.d1,
        demo.d2,
        work_dir=work_dir,
        out_root=out_root,
        name="demo_factors",
        version="2025.1",
        domain=DOMAIN,
        folds=mining_folds(demo.days),
        run_id="demo-mining",
        horizon=1,
        budget=2,
        seed=7,
    )
    doc = artifacts.describe(f_release)
    assert doc["kind"] == "factor"
    table_names = {table["name"] for table in doc["tables"]}
    assert {
        "factor_def", "factor_value", "label_spec", "label_value", "metric",
        "trial", "selection", "fold", "run", "slice_ref",
    } <= table_names
    assert {ref["alias"] for ref in doc["inputs"]} == {"d1", "d2"}
    assert {ref["release_sha256"] for ref in doc["inputs"]} == {
        demo.d1_sha256, demo.d2_sha256
    }
    assert doc["content_sha256"] == artifacts.describe(f_release)["content_sha256"]

    factor_rows = artifacts.read_rows(f_release, "factor_value")
    assert {row["name"] for row in factor_rows} == {"MOM_20", "REPORT_NP_YOY"}
    for row in factor_rows:
        assert row["available_at"] == row["signal_at"]
        assert row["sid"] in SIDS
        assert row["value"] is None or isinstance(row["value"], float)
        assert row["reason"]
    # Signal windows are half-open and cover both folds; membership swap reflected.
    fold_rows = {row["fold"]: row for row in artifacts.read_rows(f_release, "fold")}
    assert set(fold_rows) == {"fold_0", "fold_1"}
    signal_days = sorted({row["signal_at"] for row in factor_rows})
    assert fold_rows["fold_0"]["signal_start"] <= signal_days[0] < fold_rows["fold_0"]["signal_end_excl"]
    assert fold_rows["fold_1"]["signal_start"] <= signal_days[-1] < fold_rows["fold_1"]["signal_end_excl"]
    day30 = fold_rows["fold_0"]["signal_start"]
    first_day_members = {
        row["sid"] for row in factor_rows
        if row["signal_at"] == day30 and row["name"] == "MOM_20"
    }
    assert first_day_members == {"S1", "S2", "S3"}
    day55 = fold_rows["fold_1"]["signal_start"]
    second_day_members = {
        row["sid"] for row in factor_rows
        if row["signal_at"] == day55 and row["name"] == "MOM_20"
    }
    assert second_day_members == {"S1", "S2", "S4"}

    # Independent hand computation of causal MOM for a signal before and after the
    # late revision (revision available day 41 01:00Z; day 40 close does not see it).
    day40 = demo.ts(40)
    day41 = demo.ts(41)
    mom = {
        (row["sid"], row["signal_at"]): row["value"]
        for row in factor_rows if row["name"] == "MOM_20"
    }
    assert mom[("S1", day40)] == pytest.approx(_expected_mom_rows(demo.d1, "S1", day40), abs=1e-12)
    assert mom[("S1", day41)] == pytest.approx(_expected_mom_rows(demo.d1, "S1", day41), abs=1e-12)
    assert mom[("S1", day40)] != pytest.approx(mom[("S1", day41)], abs=1e-9)

    # Report factor uses the initial visible 2024-12-31 value before the 2025-03-10
    # revision and the revised value afterwards.
    reports = {(row["sid"], row["signal_at"]): row for row in factor_rows if row["name"] == "REPORT_NP_YOY"}
    revision_at = "2025-03-10T20:00:00.000000Z"
    s1_fold0_signals = sorted(
        signal for (sid, signal) in reports
        if sid == "S1" and fold_rows["fold_0"]["signal_start"] <= signal < fold_rows["fold_0"]["signal_end_excl"]
    )
    before_signals = [signal for signal in s1_fold0_signals if signal < revision_at]
    after_signals = [signal for signal in s1_fold0_signals if signal >= revision_at]
    assert before_signals and after_signals
    raw_reports = [r for r in artifacts.read_rows(demo.d2, "reports") if r["sid"] == "S1"]
    prior_profit = next(
        r["net_profit"] for r in raw_reports
        if r["period_end"].startswith("2023-12-31") and r["available_at"] <= before_signals[-1]
    )

    def expected_yoy(signal: str) -> float:
        latest = max(
            (r for r in raw_reports
             if r["period_end"].startswith("2024-12-31") and r["available_at"] <= signal),
            key=lambda r: r["available_at"],
        )
        return latest["net_profit"] / prior_profit - 1.0

    assert reports[("S1", before_signals[-1])]["value"] == pytest.approx(
        expected_yoy(before_signals[-1]), abs=1e-12
    )
    assert reports[("S1", after_signals[0])]["value"] == pytest.approx(
        expected_yoy(after_signals[0]), abs=1e-12
    )
    assert reports[("S1", before_signals[-1])]["value"] != pytest.approx(
        reports[("S1", after_signals[0])]["value"], abs=1e-9
    )

    label_rows = artifacts.read_rows(f_release, "label_value")
    assert label_rows
    for row in label_rows:
        assert row["fold"] in fold_rows
        if row["label_known_at"] is not None:
            assert row["label_known_at"] <= fold_rows[row["fold"]]["as_of"]
            assert row["label_known_at"] > row["signal_at"]

    trials = {row["trial_id"]: row for row in artifacts.read_rows(f_release, "trial")}
    assert set(trials) == {"trial_0", "trial_1"}
    assert trials["trial_0"]["parent"] == ""
    assert trials["trial_1"]["parent"] == "trial_0"
    for trial_id, row in trials.items():
        assert row["hypothesis"]
        assert len(row["implementation_sha256"]) == 64
        assert row["seed"] == 7
        assert "d1" in row["inputs"] and "d2" in row["inputs"]
        assert row["failure"] == ""
    metrics = artifacts.read_rows(f_release, "metric")
    metric_keys = {(row["trial"], row["fold"], row["metric"]) for row in metrics}
    for trial_id in trials:
        for fold in fold_rows:
            assert (trial_id, fold, "mean_rank_ic") in metric_keys
            assert (trial_id, fold, "ic_days") in metric_keys
            assert (trial_id, fold, "factor_coverage") in metric_keys
    for row in metrics:
        if row["known_at"] is not None:
            assert row["known_at"] <= fold_rows[row["fold"]]["as_of"]
    selections = artifacts.read_rows(f_release, "selection")
    assert selections
    assert any(row["selected"] == 1 for row in selections)
    assert all(row["selection_through"] is None or row["selection_through"] == "" or
               len(row["selection_through"]) >= 20 for row in selections)

    slice_rows = artifacts.read_rows(f_release, "slice_ref")
    assert slice_rows
    assert {row["purpose"] for row in slice_rows} == {"warmup", "signal", "settlement"}
    assert {row["table_name"] for row in slice_rows} >= {"bars", "membership", "reports"}
    manifests = list((work_dir / "mining" / "demo-mining").rglob("slice.json"))
    assert len(manifests) >= len(slice_rows)
    for row in slice_rows:
        assert len(row["manifest_sha256"]) == 64 and row["rows"] > 0
    # Public artifact text must not embed machine absolute paths.
    manifest_text = (f_release / "manifest.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in manifest_text
    for table_name in table_names:
        for row in artifacts.read_rows(f_release, table_name):
            assert str(tmp_path) not in json.dumps(row, sort_keys=True)


def test_mining_is_causal_under_future_revision_perturbation(demo, tmp_path):
    base = run_mining(
        demo.d1, demo.d2,
        work_dir=tmp_path / "work_base", out_root=tmp_path / "art_base",
        name="factors_base", version="2025.1", domain=DOMAIN,
        folds=mining_folds(demo.days), run_id="base", horizon=1, budget=2, seed=7,
    )
    variant = publish_demo(tmp_path / "variant_releases", version="2025.2", late_revision_multiplier=9.0)
    changed = run_mining(
        variant.d1, variant.d2,
        work_dir=tmp_path / "work_changed", out_root=tmp_path / "art_changed",
        name="factors_changed", version="2025.1", domain=DOMAIN,
        folds=mining_folds(variant.days), run_id="changed", horizon=1, budget=2, seed=7,
    )
    base_mom = {
        (row["sid"], row["signal_at"]): row["value"]
        for row in artifacts.read_rows(base, "factor_value") if row["name"] == "MOM_20"
    }
    changed_mom = {
        (row["sid"], row["signal_at"]): row["value"]
        for row in artifacts.read_rows(changed, "factor_value") if row["name"] == "MOM_20"
    }
    day40, day60 = demo.ts(40), demo.ts(60)
    assert base_mom[("S1", day40)] == changed_mom[("S1", day40)]
    assert base_mom[("S1", day60)] != changed_mom[("S1", day60)]


def test_mining_rerun_is_idempotent_and_budget_stops_candidates(demo, tmp_path):
    kwargs = dict(
        work_dir=tmp_path / "work", out_root=tmp_path / "artifacts",
        name="idem", version="2025.1", domain=DOMAIN,
        folds=mining_folds(demo.days), run_id="idem", horizon=1, budget=1, seed=3,
    )
    first = run_mining(demo.d1, demo.d2, **kwargs)
    sha = artifacts.describe(first)["release_sha256"]
    second = run_mining(demo.d1, demo.d2, **kwargs)
    assert second == first
    assert artifacts.describe(second)["release_sha256"] == sha
    trials = artifacts.read_rows(first, "trial")
    assert len(trials) == 1 and trials[0]["trial_id"] == "trial_0"
    assert {row["name"] for row in artifacts.read_rows(first, "factor_value")} == {"MOM_20"}


def test_mining_rejects_domain_mismatch_and_bad_fold_windows(demo, tmp_path):
    bad_domain = dict(DOMAIN, market="HK")
    with pytest.raises(ValueError) as exc:
        run_mining(
            demo.d1, demo.d2,
            work_dir=tmp_path / "work", out_root=tmp_path / "art",
            name="bad", version="1", domain=bad_domain,
            folds=mining_folds(demo.days), run_id="bad",
        )
    assert "DOMAIN_MISMATCH" in str(exc.value)
    bad_fold = MiningFold(
        fold="fold_0",
        warmup_start=demo.ts(0),
        signal_start=demo.ts(30),
        signal_end_excl=demo.ts(20),
        settlement_end_excl=demo.ts(40),
        as_of=demo.ts(50),
    )
    with pytest.raises(ValueError) as exc:
        run_mining(
            demo.d1, demo.d2,
            work_dir=tmp_path / "work2", out_root=tmp_path / "art2",
            name="bad", version="1", domain=DOMAIN,
            folds=(bad_fold,), run_id="bad",
        )
    assert "INVALID_WINDOW" in str(exc.value)
