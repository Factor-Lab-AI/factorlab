"""Exercise the detached L2/L3 business assets with independent numeric examples."""

from datetime import date, timedelta
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

import pytest

from factorlab.api import model_from_json
from factorlab.io.artifacts import read_rows

from .test_layer_skills_browser import apply_examples, cli

ROOT = Path(__file__).resolve().parents[2]
FACTORS = ROOT / "skills/factorlab-factors/assets"
MODELS = ROOT / "skills/factorlab-models/assets"


def model_plugin():
    return runpy.run_path(str(MODELS / "return_score.py"))["build"]()


def test_ridge_feature_order_and_frozen_prediction():
    plugin = model_plugin()
    features = ("factor:z", "factor:a")
    # Centered columns [-1,-1,1,1] and [-2,2,-2,2] are orthogonal.
    # X'Y = (8,-24), so ridge 4 gives slopes (8/8,-24/20).
    rows = [(0, 10, 11), (0, 14, 5), (2, 10, 15), (2, 14, 9),
            (None, 700, 900), (900, 500, None)]
    samples = [dict(features={"factor:a": a, "factor:z": z}, label=y) for z, a, y in rows]
    state = plugin.fit(samples, features, {"ridge": 4.0}, {})
    assert state.feature_names == features
    assert state.mean == (1.0, 12.0)
    assert state.intercept == 10.0
    assert state.weights == pytest.approx((1.0, -1.2), abs=1e-12)
    frozen = model_from_json(json.dumps(state.to_state_dict()), registry={plugin.name: plugin})
    inputs = [dict(sid=sid, signal_at="2025-02-04T16:00:00Z",
                   features={"factor:a": a, "factor:z": z})
              for sid, z, a in (("X", 2, 10), ("Y", None, 10), ("Z", None, None))]
    outputs = plugin.predict(frozen, inputs)
    assert outputs == plugin.predict(state, inputs)
    assert [row["score"] for row in outputs] == pytest.approx([13.4, 12.4, 10.0], abs=1e-12)
    assert [row["reason"] for row in outputs] == ["OK", "IMPUTED", "IMPUTED"]


def test_ridge_single_feature_and_missing_training_rows():
    plugin = model_plugin()
    rows = [dict(features={"factor:z": z}, label=y) for z, y in [(None, 7), (0, 11), (2, 15)]]
    state = plugin.fit(rows, ("factor:z",), {"ridge": 2.0}, {})
    assert state.weights == pytest.approx((1.0,), abs=1e-12)
    with pytest.raises(ValueError, match="INSUFFICIENT_TRAINING_PAIRS"):
        plugin.fit(rows[:2], ("factor:z",), {"ridge": 2.0}, {})
    with pytest.raises(ValueError, match="INVALID_VARIANCE"):
        plugin.fit([rows[1], rows[1]], ("factor:z",), {"ridge": 0.0}, {})
    for invalid in (True, -0.1, float("nan")):
        with pytest.raises(ValueError, match="INVALID_RIDGE"):
            plugin.fit(rows, ("factor:z",), {"ridge": invalid}, {})


def test_intraday_return_matches_each_visible_member_with_or_without_a_price():
    plugin = runpy.run_path(str(FACTORS / "intraday_return.py"))["build"]()
    at = "2025-01-07T16:00:00Z"
    data = {
        "membership": [dict(sid=sid, start=at, end_excl=None, available_at=at)
                       for sid in ("X", "Y", "Z")],
        "bars": [dict(sid="X", bar_end=at, available_at=at, open=100, close=110),
                 dict(sid="Y", bar_end=at, available_at=at, open=100, close=None)],
    }
    priced, missing_close, no_bar = plugin.compute(data, [at], {"scale": 2})
    assert priced["value"] == pytest.approx(0.2, abs=1e-12)
    assert [missing_close["sid"], no_bar["sid"]] == ["Y", "Z"]
    assert all(row["value"] is None and row["reason"] == "MISSING_INPUT"
               for row in (missing_close, no_bar))


def test_momentum_uses_actual_sessions_and_revisions_visible_at_signal():
    module = FACTORS / "momentum.py"
    assert module.is_file(), "The L2 skill needs an executable rolling-window factor"
    plugin = runpy.run_path(str(module))["build"]()
    first = date(2025, 1, 6)
    days = [first + timedelta(days=i) for i in range(32)]
    clock = [f"{day}T16:00:00Z" for day in days if day.weekday() < 5]
    data = {
        "sessions": [dict(bar_end=t, available_at=clock[0]) for t in clock],
        "membership": [dict(sid=sid, start=clock[0], end_excl=None, available_at=clock[0])
                       for sid in ("X", "Y", "Z")],
        "bars": [dict(sid=sid, bar_end=t, available_at=t,
                      close=None if (sid, i) == ("Z", 8) else 99.0 + i)
                 for sid in ("X", "Y", "Z") for i, t in enumerate(clock)
                 if (sid, i) != ("Y", 8)],
    }
    data["membership"].append(dict(sid="W", start=clock[0], end_excl=None, available_at=clock[22]))
    data["bars"].append(dict(sid="X", bar_end=clock[1], available_at=clock[22], close=900.0))
    signal = clock[21]
    early = plugin.compute(data, [clock[19]], plugin.default_params)
    assert len(early) == 3 and all(row["reason"] == "INSUFFICIENT_HISTORY" for row in early)
    current = plugin.compute(data, [signal], plugin.default_params)
    assert [row["sid"] for row in current] == ["X", "Y", "Z"]
    assert current[0]["value"] == pytest.approx(0.2, abs=1e-12)
    assert current[0]["available_at"] == signal
    assert all(row["value"] is None and row["reason"] == "MISSING_INPUT" for row in current[1:])
    short = plugin.compute(data, [signal], {"lookback": 5})
    assert [row["value"] for row in short] == pytest.approx([120 / 115 - 1] * 3, abs=1e-12)
    for invalid in (0, True, 2.5):
        with pytest.raises(ValueError, match="INVALID_LOOKBACK"):
            plugin.compute(data, [signal], {"lookback": invalid})


def test_two_skill_factors_reproduce_installed_project_predictions(wheel, tmp_path):
    project = tmp_path / "features"
    subprocess.run([sys.executable, "-I", ROOT / "skills/factorlab-init/scripts/create.py",
                    project, "--wheel", wheel, "--offline"], cwd=tmp_path, check=True, timeout=180)
    original = cli(project, "verify")
    apply_examples(project)
    shutil.copyfile(FACTORS / "momentum.py", project / "factors/momentum.py")
    with (project / "factorlab.toml").open("a") as manifest:
        manifest.write("\n" + (FACTORS / "momentum.toml").read_text())
    shutil.copyfile(MODELS / "research_multi.toml", project / "configs/research.toml")
    assert cli(project, "check")["plugins"]["factors"] == ["intraday_return", "momentum"]
    run = cli(project, "run")
    assert run["fills"] > 0 and run["run_id"] != original["run_id"]
    assert cli(project, "verify", "--run", run["run_id"]) == run
    assert cli(project, "verify", "--run", original["run_id"]) == original
    published = project / "artifacts/runs" / run["run_id"] / "published"

    def table(kind, name):
        key, = [key for key in run["releases"] if key.startswith(kind + "/")]
        return read_rows(published / key, name, expected_sha=run["releases"][key])

    factors = {}
    for row in table("factor", "factor_value"):
        key = row["sid"], row["signal_at"]
        factors.setdefault(key, {})["factor:" + row["name"]] = row["value"]
    plugin = model_plugin()
    states = table("model", "model_state")
    predictions = table("model", "prediction")
    assert {state["fold"] for state in states} == {"search", "decision"}
    for state in states:
        model = model_from_json(state["state_json"], registry={plugin.name: plugin})
        assert model.feature_names == ("factor:intraday_return", "factor:momentum")
        scored = [row for row in predictions if row["state_sha256"] == state["state_sha256"]]
        assert scored
        for row in scored:
            sid, at = row["sid"], row["signal_at"]
            inputs = [dict(sid=sid, signal_at=at, features=factors[sid, at])]
            output, = plugin.predict(model, inputs)
            assert output["score"] == pytest.approx(row["score"], abs=1e-12)
