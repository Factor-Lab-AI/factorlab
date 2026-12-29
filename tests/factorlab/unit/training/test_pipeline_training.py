"""Integration tests for L3 run_training: D1/D2 -> F -> M daily chain."""

from __future__ import annotations

import hashlib
import json

import pytest

from factorlab.io import artifacts
from factorlab.mining.pipeline import run_mining
from factorlab.training.pipeline import TrainingFold, run_training
from factorlab.training.plugins import model_from_json, model_plugins, model_state_json
from tests.factorlab.unit.mining.synthetic import (
    DOMAIN,
    mining_folds,
    publish_demo,
    training_folds,
)


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    root = tmp_path_factory.mktemp("fl6-chain")
    demo = publish_demo(root / "releases")
    f_release = run_mining(
        demo.d1, demo.d2,
        work_dir=root / "work_mining",
        out_root=root / "artifacts",
        name="demo_factors",
        version="2025.1",
        domain=DOMAIN,
        folds=mining_folds(demo.days),
        run_id="demo-mining",
        horizon=1,
        budget=2,
        seed=7,
    )
    return demo, f_release, root


def _run_training(demo, f_release, tmp_path, *, budget=2, seed=7, folds=None,
                  features=None, name="demo_models", version="2025.1", run_id="demo-training",
                  domain=None, d1=None):
    return run_training(
        demo.d1 if d1 is None else d1,
        f_release,
        work_dir=tmp_path / "work_training",
        out_root=tmp_path / "artifacts",
        name=name,
        version=version,
        domain=DOMAIN if domain is None else domain,
        folds=training_folds(demo.days) if folds is None else folds,
        run_id=run_id,
        horizon=1,
        budget=budget,
        seed=seed,
        features=features,
    )


def test_run_training_publishes_m_with_oos_predictions_frozen_state_and_selection(chain, tmp_path):
    demo, f_release, _ = chain
    m_release = _run_training(demo, f_release, tmp_path)
    doc = artifacts.describe(m_release)
    assert doc["kind"] == "model"
    table_names = {table["name"] for table in doc["tables"]}
    assert {
        "prediction", "model_state", "feature_binding", "metric", "trial", "selection",
        "fold", "run", "label_spec", "label_value", "slice_ref",
    } <= table_names
    assert {ref["alias"] for ref in doc["inputs"]} == {"d1", "f"}
    f_doc = artifacts.describe(f_release)
    assert {ref["release_sha256"] for ref in doc["inputs"]} == {
        demo.d1_sha256, f_doc["release_sha256"]
    }

    folds = {row["fold"]: row for row in artifacts.read_rows(m_release, "fold")}
    assert set(folds) == {"fold_0", "fold_1"}
    predictions = artifacts.read_rows(m_release, "prediction")
    assert predictions
    required = {"sid", "signal_at", "available_at", "score", "fold", "fit_through",
                "selection_through", "is_oos"}
    for row in predictions:
        assert required <= set(row)
        assert row["is_oos"] == 1
        assert isinstance(row["is_oos"], int)
        assert row["available_at"] == row["signal_at"]
        assert row["fit_through"] < row["signal_at"]
        assert row["selection_through"] < row["signal_at"]
        assert row["fold"] in folds
        assert row["score"] is not None
        assert row["score"] == row["score"]  # finite
    assert {row["output"] for row in predictions} == {"security_score", "market_timing"}
    assert {row["model"] for row in predictions} == {"linear_rank", "market_timing"}
    security = [row for row in predictions if row["output"] == "security_score"]
    assert {row["sid"] for row in security} == {"S1", "S2", "S4"}
    assert all(row["selected"] == 1 for row in security)
    l4_view = [row for row in predictions if row["output"] == "security_score" and row["selected"] == 1]
    assert l4_view and {row["model"] for row in l4_view} == {"linear_rank"}
    # fold_0 score window [day60, day75) = 15 sessions; fold_1 [day88, day96) = 8 sessions.
    assert {row["fold"]: len([r for r in security if r["fold"] == row["fold"] and r["trial"] == "trial_0"]) for row in security} == {
        "fold_0": 15 * 3, "fold_1": 8 * 3,
    }
    market = [row for row in predictions if row["output"] == "market_timing"]
    assert {row["sid"] for row in market} == {DOMAIN["universe"]}
    assert {row["fold"]: len([r for r in market if r["fold"] == row["fold"]]) for row in market} == {
        "fold_0": 15, "fold_1": 8,
    }
    assert all(row["selected"] == 1 for row in market)

    states = artifacts.read_rows(m_release, "model_state")
    assert len(states) == 4
    state_by_key = {(row["trial"], row["fold"]): row for row in states}
    for row in states:
        assert row["state_sha256"] == hashlib.sha256(row["state_json"].encode("utf-8")).hexdigest()
        state = json.loads(row["state_json"])
        assert state["state_format"] == "factorlab.model_state/1"
        assert state["feature_names"] == ["factor:MOM_20", "factor:REPORT_NP_YOY"]
        reloaded = model_from_json(row["state_json"])
        assert model_state_json(reloaded) == row["state_json"]
        assert reloaded.output == row["output"]
    bindings = artifacts.read_rows(m_release, "feature_binding")
    assert len(bindings) == 4
    assert {row["preprocessor"] for row in bindings} >= {"fold_mean_impute+population_stdscale"}
    for row in bindings:
        assert json.loads(row["feature_names"]) == ["factor:MOM_20", "factor:REPORT_NP_YOY"]
        assert row["n_train"] > 0

    # Reloading the frozen state reproduces the published OOS score for fold_0.
    factor_rows = artifacts.read_rows(f_release, "factor_value")
    artifacts.read_rows(demo.d1, "bars")
    score_signals = sorted({row["signal_at"] for row in predictions if row["fold"] == "fold_0"})
    signal = score_signals[0]
    features = {}
    for name in ("MOM_20", "REPORT_NP_YOY"):
        candidates = [
            row for row in factor_rows
            if row["sid"] == "S1" and row["signal_at"] == signal and row["name"] == name
            and row["available_at"] <= signal
        ]
        features[f"factor:{name}"] = candidates[-1]["value"] if candidates else None
    frozen = model_from_json(state_by_key[("trial_0", "fold_0")]["state_json"])
    reproduced = model_plugins()["linear_rank"].predict(
        frozen, [{"sid": "S1", "signal_at": signal, "features": features}]
    )[0]
    stored = next(
        row for row in predictions
        if row["trial"] == "trial_0" and row["fold"] == "fold_0"
        and row["sid"] == "S1" and row["signal_at"] == signal
    )
    assert stored["score"] == reproduced["score"]

    # Training maturity: labels used for fit are known by fit_through; near-cutoff
    # signals whose exits mature later are recorded as unusable and excluded.
    label_rows = artifacts.read_rows(m_release, "label_value")
    fit_labels = [row for row in label_rows if row["stage"] == "fit"]
    assert fit_labels
    usable_fit = {}
    for row in fit_labels:
        if row["fold"] not in folds:
            continue
        if row["usable"] == 1:
            assert row["label_known_at"] <= folds[row["fold"]]["fit_through"]
            usable_fit.setdefault(row["fold"], set()).add((row["sid"], row["signal_at"]))
        else:
            assert row["reason"] != "OK" or row["label_known_at"] is None or \
                row["label_known_at"] > folds[row["fold"]]["fit_through"]
    assert any(row["stage"] == "fit" and row["usable"] == 0 for row in label_rows)
    for key, state_row in state_by_key.items():
        trial, fold = key
        assert state_row["n_train"] == len(usable_fit[fold])
    assert {row["stage"] for row in label_rows} == {"fit", "score"}

    metrics = artifacts.read_rows(m_release, "metric")
    metric_triples = {(row["trial"], row["fold"], row["metric"]) for row in metrics}
    for fold in folds:
        assert ("trial_0", fold, "mean_rank_ic") in metric_triples
        assert ("trial_1", fold, "market_ic") in metric_triples
        assert ("trial_0", fold, "prediction_coverage") in metric_triples
    for row in metrics:
        if row["known_at"] is not None:
            assert row["known_at"] <= folds[row["fold"]]["as_of"]

    trials = {row["trial_id"]: row for row in artifacts.read_rows(m_release, "trial")}
    assert set(trials) == {"trial_0", "trial_1"}
    assert trials["trial_0"]["plugin"] == "linear_rank"
    assert trials["trial_0"]["output"] == "security_score"
    assert trials["trial_1"]["plugin"] == "market_timing"
    assert trials["trial_1"]["output"] == "market_timing"
    assert trials["trial_1"]["parent"] == "trial_0"
    for row in trials.values():
        assert row["hypothesis"] and len(row["implementation_sha256"]) == 64
        assert row["seed"] == 7
        assert row["inputs"] and "d1" in row["inputs"] and "f" in row["inputs"]
        assert row["status"] == "completed" and row["failure"] == ""

    selections = artifacts.read_rows(m_release, "selection")
    stages = {row["stage"] for row in selections}
    assert {"rsi", "fold"} <= stages
    for row in selections:
        if row["stage"] == "fold":
            fold = folds[row["fold"]]
            assert row["selected"] == 1
            assert row["selection_through"] is None or row["selection_through"] <= fold["selection_through"]
            assert row["metric_name"] in {"mean_rank_ic", "market_ic"}
        else:
            assert row["selected"] in (0, 1)

    slice_rows = artifacts.read_rows(m_release, "slice_ref")
    assert {row["purpose"] for row in slice_rows} == {"fit", "score"}
    assert {row["table_name"] for row in slice_rows} >= {"bars", "membership", "factor_value"}
    manifests = list((tmp_path / "work_training" / "training" / "demo-training").rglob("slice.json"))
    assert len(manifests) >= len(slice_rows)
    for row in slice_rows:
        assert len(row["manifest_sha256"]) == 64 and row["rows"] > 0
    assert str(tmp_path) not in (m_release / "manifest.json").read_text(encoding="utf-8")
    for table_name in table_names:
        for row in artifacts.read_rows(m_release, table_name):
            assert str(tmp_path) not in json.dumps(row, sort_keys=True)


def test_training_maturity_isolation_under_future_report_revision(chain, tmp_path):
    demo, base_f, root = chain
    days = demo.days
    fold = TrainingFold(
        fold="fold_0",
        fit_start=demo.ts(30),
        fit_through=demo.ts(40),
        selection_through=demo.ts(40),
        score_start=demo.ts(45),
        score_end_excl=demo.ts(60),
        as_of=demo.ts(70),
    )
    variant = publish_demo(tmp_path / "variant_releases", version="2025.2", revision_profit=999.0)
    variant_f = run_mining(
        variant.d1, variant.d2,
        work_dir=tmp_path / "work_variant_mining",
        out_root=tmp_path / "variant_artifacts",
        name="variant_factors",
        version="2025.2",
        domain=DOMAIN,
        folds=mining_folds(days),
        run_id="variant-mining",
        horizon=1,
        budget=2,
        seed=7,
    )
    base_m = _run_training(demo, base_f, tmp_path, folds=(fold,), run_id="base-training",
                           name="base_models", version="2025.1")
    variant_m = _run_training(
        variant, variant_f, tmp_path, folds=(fold,), run_id="variant-training",
        name="variant_models", version="2025.2", d1=variant.d1,
    )
    base_states = {
        row["trial"]: row for row in artifacts.read_rows(base_m, "model_state") if row["fold"] == fold.fold
    }
    variant_states = {
        row["trial"]: row for row in artifacts.read_rows(variant_m, "model_state") if row["fold"] == fold.fold
    }
    assert base_states.keys() == variant_states.keys()
    for trial in base_states:
        assert base_states[trial]["state_sha256"] == variant_states[trial]["state_sha256"]
        assert base_states[trial]["state_json"] == variant_states[trial]["state_json"]
    base_pred = {
        (row["trial"], row["sid"], row["signal_at"]): row["score"]
        for row in artifacts.read_rows(base_m, "prediction")
        if row["output"] == "security_score"
    }
    variant_pred = {
        (row["trial"], row["sid"], row["signal_at"]): row["score"]
        for row in artifacts.read_rows(variant_m, "prediction")
        if row["output"] == "security_score"
    }
    assert set(base_pred) == set(variant_pred)
    # Predictions made before the revision becomes known are identical; later
    # predictions may change because the revised report is then visible.
    revision_at = "2025-03-10T20:00:00.000000Z"
    before_revision = [key for key in base_pred if key[2] < revision_at]
    after_revision = [key for key in base_pred if key[2] >= revision_at]
    assert before_revision and after_revision
    assert all(base_pred[key] == variant_pred[key] for key in before_revision)
    # The revised report becomes visible during the score window, changing later
    # predictions while the fold's frozen model state stays identical.
    assert any(base_pred[key] != variant_pred[key] for key in after_revision)
    # State was frozen before score_start and never sees the later revision.
    for row in artifacts.read_rows(base_m, "model_state"):
        assert row["fit_through"] == fold.fit_through
        assert row["selection_through"] == fold.selection_through
        assert row["selection_through"] < fold.score_start


def test_training_d_only_features_errors_budget_and_idempotency(chain, tmp_path):
    demo, f_release, _ = chain
    d_only = run_training(
        demo.d1, None,
        work_dir=tmp_path / "work_donly",
        out_root=tmp_path / "art_donly",
        name="d_only_models",
        version="2025.1",
        domain=DOMAIN,
        folds=training_folds(demo.days),
        run_id="d-only",
        horizon=1,
        budget=1,
        seed=5,
        features=["d1:close", "d1:volume"],
    )
    doc = artifacts.describe(d_only)
    assert doc["kind"] == "model"
    assert {ref["alias"] for ref in doc["inputs"]} == {"d1"}
    states = artifacts.read_rows(d_only, "model_state")
    assert len(states) == 2
    assert {json.loads(row["state_json"])["feature_names"][0] for row in states} == {"d1:close"}
    prediction = artifacts.read_rows(d_only, "prediction")
    assert {row["trial"] for row in prediction} == {"trial_0"}
    assert {row["output"] for row in prediction} == {"security_score"}
    assert {row["model"] for row in prediction} == {"linear_rank"}
    assert all(row["is_oos"] == 1 for row in prediction)
    slice_rows = artifacts.read_rows(d_only, "slice_ref")
    assert "factor_value" not in {row["table_name"] for row in slice_rows}

    with pytest.raises(ValueError) as exc:
        run_training(demo.d1, None, work_dir=tmp_path / "w1", out_root=tmp_path / "a1",
                     name="x", version="1", domain=DOMAIN, folds=training_folds(demo.days),
                     run_id="x", features=None)
    assert str(exc.value) == "FEATURES_REQUIRED"
    with pytest.raises(ValueError) as exc:
        run_training(demo.d1, None, work_dir=tmp_path / "w2", out_root=tmp_path / "a2",
                     name="x", version="1", domain=DOMAIN, folds=training_folds(demo.days),
                     run_id="x", features=["factor:MOM_20"])
    assert str(exc.value) == "F_REQUIRED"
    with pytest.raises(ValueError) as exc:
        _run_training(demo, f_release, tmp_path / "bad", domain=dict(DOMAIN, market="HK"),
                      name="bad", version="1", run_id="bad")
    assert "DOMAIN_MISMATCH" in str(exc.value)
    bad_fold = TrainingFold(
        fold="fold_0", fit_start=demo.ts(30), fit_through=demo.ts(40),
        selection_through=demo.ts(50), score_start=demo.ts(45),
        score_end_excl=demo.ts(60), as_of=demo.ts(70),
    )
    with pytest.raises(ValueError) as exc:
        _run_training(demo, f_release, tmp_path / "bad2", folds=(bad_fold,),
                      name="bad", version="1", run_id="bad")
    assert str(exc.value) == "INVALID_WINDOW"

    # Budget=1 rerun publishes the same release (idempotent).
    kwargs = dict(
        work_dir=tmp_path / "work_b1", out_root=tmp_path / "art_b1",
        name="b1", version="2025.1", domain=DOMAIN,
        folds=training_folds(demo.days), run_id="b1", horizon=1, budget=1, seed=7,
    )
    first = run_training(demo.d1, f_release, **kwargs)
    first_sha = artifacts.describe(first)["release_sha256"]
    second = run_training(demo.d1, f_release, **kwargs)
    assert second == first
    assert artifacts.describe(second)["release_sha256"] == first_sha
    assert {row["trial"] for row in artifacts.read_rows(first, "prediction")} == {"trial_0"}

def test_research_mode_and_feature_coverage(chain,tmp_path,monkeypatch):
    from factorlab.io import slices
    demo, factors, _ = chain
    seen=[]
    original=slices.read_slice
    def inspect(path, **kwargs):
        seen.append((kwargs.get("consumer"),kwargs.get("expected_digest"),path.parent.name))
        return original(path, **kwargs)
    monkeypatch.setattr(slices,"read_slice",inspect)
    model=_run_training(demo,factors,tmp_path)
    assert seen and all(mode=="research" and pin==digest for mode,pin,digest in seen)
    rows=artifacts.read_rows(model,"joint_coverage")
    assert {row["stage"] for row in rows}=={"fit","score"}
    assert len(rows)==4
    labels=artifacts.read_rows(model,"label_value")
    for row in rows:
        assert row["expected"]==sum(r["fold"]==row["fold"] and r["stage"]==row["stage"] for r in labels)
        assert 0<row["valid"]<=row["expected"]
        assert json.loads(row["details"])["ratio"]==pytest.approx(row["valid"]/row["expected"])
    with pytest.raises(ValueError,match="RSI_STATE_MISMATCH"):
        _run_training(demo,factors,tmp_path,name="changed",features=["d1:close"])


def test_missing_input_is_not_trainable(chain,tmp_path):
    demo, factors, _ = chain
    with pytest.raises(ValueError,match="FEATURE_UNAVAILABLE"):
        _run_training(demo,factors,tmp_path,features=["factor:ABSENT"])
    assert not list(tmp_path.rglob("rsi_state.json"))
