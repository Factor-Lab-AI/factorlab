"""Replay, model reload and row-level trace with arbitrary project plugins."""

from datetime import datetime, timedelta, date
import json

import pytest

from factorlab.io.artifacts import read_rows
from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.scaffold import create
from factorlab.six.books import Books
from factorlab.six.trace import enrich
from factorlab.training.plugins import model_from_json


def fixture(tmp_path, add_reports=False, raw=False):
    root = tmp_path / "alpha"
    create(root)
    if add_reports:
        src = root / "production/prices.py"
        src.write_text(src.read_text().replace(
            'sessions, membership, bars)',
            'sessions, membership, bars, [dict(sid=s, period_end="2024-12-25T00:00:00Z", '
            'available_at=start, net_profit=12.0) for s in "ABCD"])'))
        factor = root / "factors/drift.py"
        factor.write_text(factor.read_text().replace('"bars", "membership"', '"bars", "membership", "reports"'))
    if raw:
        config = root / "configs/research.toml"
        config.write_text(config.read_text().replace("factor:drift", "d1:close"))
    project = load_project(root)
    run = execute(project)
    key, (sha, spec) = next(iter(run.plans().items()))
    task = {**spec, "strategy": key, "strategy_sha": sha}
    replay, = read_rows(run.release("simulation"), "replay")
    return project, run, task, json.loads(replay["report"])


@pytest.mark.parametrize("reports, raw", [(False, False), (True, False), (False, True)])
def test_arbitrary_registered_features_can_be_traced_and_predictions_reloaded(tmp_path, reports, raw):
    project, run, task, report = fixture(tmp_path, reports, raw)
    rows = enrich(run.root, task, {"fills": report["fills"]})
    assert rows and all(r["row_trace"]["complete"] for r in rows), rows[0]["row_trace"]
    states = read_rows(run.release("model"), "model_state")
    plugin = project.models["trend_score"]
    for fill in rows:
        row = fill["row_trace"]
        assert row["project"]["run_id"] == run.summary["run_id"]
        assert len(row["datasets"]) == 1 + reports
        assert bool(row["reports"]) == reports
        assert all(r["available_at"] <= row["decision"]["at"] for r in row["bars"] + row["reports"])
        assert "state_json" not in json.dumps(row)
        pred = row["prediction"]
        frozen = next(s for s in states if s["fold"] == pred["fold"])
        model = model_from_json(frozen["state_json"], registry=project.models)
        if raw:
            assert not row["factors"]
            features = row["raw_features"]
        else:
            factor, = row["factors"]
            assert factor["name"] == "drift"
            assert factor["value"] == pytest.approx(row["bars"][-1]["close"] / row["bars"][-6]["close"] - 1, abs=1e-12)
            features = {"factor:drift": factor["value"]}
        estimate, = plugin.predict(model, [dict(sid=fill["sid"], features=features, signal_at=pred["signal_at"])])
        assert estimate["score"] == pytest.approx(pred["score"], abs=1e-12)
    bad = dict(task, project={**task["project"], "run_id": "0" * 64})
    assert not enrich(run.root, bad, {"fills": rows[:1]})[0]["row_trace"]["complete"]


def start(task, mode):
    return dict(name="account", mode=mode, strategy=task["strategy"], strategy_sha=task["strategy_sha"],
                start=task["events"][0]["at"][:10],
                end_excl=(date.fromisoformat(task["events"][-1]["at"][:10]) + timedelta(days=1)).isoformat(),
                initial_cash=task["initial_cash"], benchmark=task["benchmark"], symbols=[], frequency="1d",
                fee_bps=task["fee_bps"], slippage_bps=task["slippage_bps"])


def test_books_restart_vs_sealed_batch(tmp_path):
    project, run, task, report = fixture(tmp_path)
    def open_books():
        return Books(run.root, tmp_path / "state", run.plans())

    books = open_books()
    payload = start(task, "replay")
    result = books.command("start", payload, "begin")
    assert result["ok"]
    for index in range(len(task["events"]) + 1):
        if index == 3:
            books = open_books()
            assert books.command("start", payload, "begin") == result
        books.tick()
    detail = books.detail(result["account_id"])
    assert detail["state"] == "stopped" and detail["seq"] == len(task["events"])
    assert detail["nav_history"] == report["nav"]
    assert [{k: v for k, v in f.items() if k != "row_trace"} for f in detail["fills"]] == report["fills"]
    assert all(f["row_trace"]["complete"] for f in detail["fills"])


def test_daily_clock_honours_the_project_calendar(tmp_path):
    project, run, task, _ = fixture(tmp_path)
    clock = [datetime.fromisoformat("2025-12-25T12:00:00+00:00")]
    books = Books(run.root, tmp_path / "state", run.plans(), clock=lambda: clock[0])
    result = books.command("start", start(task, "daily"), "daily")
    assert result["ok"]
    for day, seq in [(25, 1), (25, 1), (26, 2), (27, 2), (28, 2), (29, 3)]:
        clock[0] = clock[0].replace(day=day)
        books.tick()
        assert books.detail(result["account_id"])["seq"] == seq
