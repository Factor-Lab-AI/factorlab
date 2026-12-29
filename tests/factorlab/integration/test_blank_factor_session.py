"""Lookbacks must count scheduled sessions even if the whole market has no rows."""
import json

import pytest

from factorlab.io.artifacts import read_rows
from factorlab.mining.pipeline import MiningFold, run_mining
from tests.factorlab.integration.test_blank_label_session import scenario


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    base = tmp_path_factory.mktemp("windows")
    data, run, _ = scenario(base / "business", 24, 1)
    times = [s["bar_end"] for s in data.sessions]
    fold = MiningFold("fit", times[0], times[20], times[50], times[56], times[56])
    momentum = run_mining(
        run.release("dataset"), name="momentum", work_dir=base / "work", out_root=base / "pub",
        run_id="momentum", version="1", domain=data.domain, folds=[fold], budget=1,
    )
    return data, times, {"starter": run.release("factor"), "builtin": momentum}


@pytest.mark.parametrize("kind,width,missing", [
    ("starter", 5, "INCOMPLETE_WINDOW"), ("builtin", 20, "MISSING_INPUT"),
], ids=["starter", "builtin"])
def test_gap_stays_inside_the_declared_window(sample, kind, width, missing):
    _, times, releases = sample
    values = read_rows(releases[kind], "factor_value")
    observed = {(r["sid"], r["signal_at"]): (r["value"], r["reason"]) for r in values
                if times[24] <= r["signal_at"] <= times[24 + width]}
    expected = {(sid, times[i]): (None, missing)
                for sid in "ABCD" for i in range(25, 25 + width)}
    assert observed == expected


@pytest.mark.parametrize("kind,width", [("starter", 5), ("builtin", 20)])
def test_first_full_window_after_the_gap_uses_original_prices(sample, kind, width):
    data, times, releases = sample
    values = read_rows(releases[kind], "factor_value")
    for sid in "ABCD":
        closes = {b["bar_end"]: b["close"] for b in data.bars if b["sid"] == sid}
        for stop in (23, 25 + width):
            row, = (r for r in values if r["sid"] == sid and r["signal_at"] == times[stop])
            assert row["reason"] == "OK"
            assert row["value"] == pytest.approx(
                closes[times[stop]] / closes[times[stop - width]] - 1, rel=0, abs=1e-12)


@pytest.mark.parametrize("kind", ["starter", "builtin"])
def test_release_records_calendar_dependency(sample, kind):
    _, _, releases = sample
    definition, = read_rows(releases[kind], "factor_def")
    assert set(json.loads(definition["requires"])) == {"bars", "membership", "sessions"}
