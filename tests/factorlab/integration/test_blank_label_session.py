"""A session exists independently of prices and eligibility, including during fit."""

from dataclasses import replace

import pytest

from factorlab.io.artifacts import read_rows
from factorlab.project import load_project
from factorlab.runs import execute, verify
from factorlab.scaffold import create


def scenario(root, gap, horizon, *, length=60):
    create(root)
    source = root / "production/prices.py"
    text = source.read_text().replace("< 60", f"< {length}")
    text = text.replace("    domain =", f"""
    missing = sessions[{gap}]
    resume = sessions[{gap + 1}]["open_at"]
    bars = [b for b in bars if b["bar_end"] != missing["bar_end"]]
    membership = ([dict(m, end_excl=missing["open_at"]) for m in membership]
                  + [dict(m, start=resume) for m in membership])
    domain =""")
    source.write_text(text)
    config = root / "configs/research.toml"
    config.write_text(config.read_text().replace("horizon = 1", f"horizon = {horizon}"))
    project = load_project(root)
    model = project.models["trend_score"]
    seen = []

    def capture(samples, *args, **kwargs):
        seen.append({(r["sid"], r["signal_at"]): r["label"] for r in samples})
        return model.fit(samples, *args, **kwargs)

    project.models[model.name] = replace(model, fit=capture)
    tape = project.source()
    run = execute(project)
    assert verify(root).summary == run.summary
    assert not any(b["bar_end"] == tape.sessions[gap]["bar_end"] for b in tape.bars)
    return tape, run, seen


def rows(run, layer, signal):
    return [r for r in read_rows(run.release(layer), "label_value") if r["signal_at"] == signal]


def prices(tape, sid, start, end):
    by_day = {r["open_at"]: r["open"] for r in tape.bars if r["sid"] == sid}
    return pytest.approx(by_day[end] / by_day[start] - 1, rel=0, abs=1e-12)


@pytest.mark.parametrize("gap,horizon,reason,end", [
    (55, 1, "MISSING_ENTRY", "2025-03-25"),
    (56, 1, "MISSING_EXIT", "2025-03-25"),
    (56, 2, "OK", "2025-03-26"),
], ids=["entry", "exit", "holding"])
def test_empty_session_keeps_its_slot(tmp_path, gap, horizon, reason, end):
    tape, run, _ = scenario(tmp_path / "business", gap, horizon)
    signal = "2025-03-21T16:00:00.000000Z"
    entry = "2025-03-24T09:00:00.000000Z"
    exit_ = end + "T09:00:00.000000Z"
    known = end + "T16:00:00.000000Z" if reason == "OK" else None
    actual = {}
    expected = {}
    for layer in ("factor", "model"):
        for row in rows(run, layer, signal):
            actual[layer, row["sid"]] = (
                row["entry_at"], row["exit_at"], row["reason"], row["value"],
                row["label_known_at"], row.get("usable"),
            )
        for sid in "ABCD":
            expected[layer, sid] = (
                entry, exit_, reason, prices(tape, sid, entry, exit_) if reason == "OK" else None,
                known, int(reason == "OK") if layer == "model" else None,
            )
    assert actual == expected


@pytest.mark.parametrize("horizon", [1, 2])
def test_fit_excludes_missing_prices_in_both_folds(tmp_path, horizon):
    tape, run, calls = scenario(tmp_path / "training", 12, horizon)
    grid = tape.sessions
    excluded = {grid[i]["bar_end"] for i in (11 - horizon, 11)}
    observed = [{at for _, at in samples} & excluded for samples in calls]
    assert observed == [set(), set()]
    for i, expected in [(11 - horizon, "MISSING_EXIT"), (11, "MISSING_ENTRY")]:
        signal = grid[i]["bar_end"]
        factor, model = rows(run, "factor", signal), rows(run, "model", signal)
        assert len(factor) == 4 and len(model) == 8
        assert {(r["stage"], r["fold"], r["usable"]) for r in model} == {
            ("fit", "search", 0), ("fit", "decision", 0)}
        for label in factor + model:
            assert (label["entry_at"], label["exit_at"]) == (
                grid[i + 1]["open_at"], grid[i + 1 + horizon]["open_at"])
            assert label["reason"] == expected
            assert label["value"] is None and label["label_known_at"] is None
    if horizon == 2:
        for samples in calls:
            for sid in "ABCD":
                assert samples[sid, grid[10]["bar_end"]] == prices(
                    tape, sid, grid[11]["open_at"], grid[13]["open_at"])


def test_minimal_tail_includes_the_empty_entry_session(tmp_path):
    _, run, _ = scenario(tmp_path / "tail", 55, 1, length=57)
    for kind in ("factor", "model"):
        labels = rows(run, kind, "2025-03-21T16:00:00.000000Z")
        assert len(labels) == 4
        assert {r["reason"] for r in labels} == {"MISSING_ENTRY"}
        assert all(r["exit_at"] == "2025-03-25T09:00:00.000000Z" for r in labels)
