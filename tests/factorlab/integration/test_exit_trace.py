"""Zero-weight exits must prove the removal as well as the original position."""
from copy import deepcopy
import json

import pytest

from factorlab.io.artifacts import read_rows
from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.scaffold import create
from factorlab.six.trace import enrich


def sell_scenario(tmp_path, cause, split=False):
    root = tmp_path / "project"
    create(root)
    producer = root / "production/prices.py"
    edits = []
    if cause == "NON_MEMBER":
        edits.append('membership[1]["end_excl"] = sessions[42]["bar_end"]')
    else:
        model = root / "models/regression.py"
        code = ('row["sid"] == "B" and row["signal_at"].startswith("2025-03-05")')
        action = "score = None" if cause == "MISSING_SCORE" else "continue"
        model.write_text(model.read_text().replace(
            "        result.append", f"        if {code}:\n            {action}\n        result.append"))
    if split:
        edits.extend(['bars[103]["split_ratio"] = 2.0', 'bars[103]["execution_open"] /= 2.0'])
    producer.write_text(producer.read_text().replace(
        "    domain =", "".join("    " + s + "\n" for s in edits) + "    domain ="))
    run = execute(load_project(root))
    (key, (pin, plan)), = run.plans().items()
    task = {**plan, "strategy": key, "strategy_sha": pin}
    entry, = read_rows(run.release("simulation"), "replay")
    report = json.loads(entry["report"])
    return run.root, task, report


def removal(root, task, status):
    rows = enrich(root, task, status)
    sale, = (f for f in rows if f["sid"] == "B" and f["at"] == task["events"][2]["at"])
    assert sale["side"] == "sell"
    return sale, sale["row_trace"]


@pytest.mark.parametrize("cause", ["NON_MEMBER", "MISSING_SCORE", "NO_PREDICTION"])
@pytest.mark.parametrize("split", [False, True])
def test_legitimate_sale_without_a_score(tmp_path, cause, split):
    root, task, report = sell_scenario(tmp_path, cause, split)
    first, = (r for r in report["fills"] if r["sid"] == "B" and r["at"] == task["events"][1]["at"])
    assert first["quantity"] == 1200
    sale, trace = removal(root, task, report)
    assert trace["complete"], trace["reason"]
    assert trace["decision"]["decision_id"] == sale["target_id"]
    assert "B" not in json.loads(trace["decision"]["weights"])
    assert trace["project"]["run_id"] == task["project"]["run_id"]
    assert trace["exit"]["reason"] == cause
    assert trace["exit"]["position_before"] == sale["quantity"] == (2400 if split else 1200)
    assert trace["exit"]["prior_fill_ids"] == [first["fill_id"]]
    assert trace["exit"]["order_id"] == sale["order_id"]
    assert trace["execution"]["execution_open"] == sale["price"]
    assert trace["execution"]["open_at"] == sale["at"] > trace["decision"]["at"]
    if cause == "NON_MEMBER":
        assert trace["membership"]["end_excl"] == sale["target_at"]
    elif cause == "MISSING_SCORE":
        assert trace["prediction"]["score"] is None
        assert trace["model_state"]["state_sha256"] == trace["prediction"]["state_sha256"]
    else:
        assert not trace.get("prediction")
    assert removal(root, task, {"fills": report["fills"]})[1]["complete"]


@pytest.mark.parametrize("change", ["buy", "order", "time", "quantity", "duplicate", "price"])
def test_missing_exit_evidence_still_reports_a_gap(tmp_path, change):
    root, task, report = sell_scenario(tmp_path, "NON_MEMBER")
    report = deepcopy(report)
    prior = next(f for f in report["fills"] if f["sid"] == "B")
    sale = next(f for f in report["fills"] if f["sid"] == "B" and f["at"] == task["events"][2]["at"])
    if change == "buy":
        report["fills"].remove(prior)
    elif change == "duplicate":
        report["fills"].insert(0, dict(prior))
    elif change == "order":
        sale["order_id"] += "-wrong"
    elif change == "time":
        prior["target_at"] = sale["at"]
    elif change == "price":
        sale["price"] += 1
    else:
        sale["quantity"] += 1
    assert not removal(root, task, report)[1]["complete"]


def test_account_uses_the_same_removal_evidence(tmp_path):
    from factorlab.six.books import Books

    root, task, _ = sell_scenario(tmp_path, "NON_MEMBER", split=True)
    books = Books(root, tmp_path / "account", {task["strategy"]: (task["strategy_sha"], task)})
    payload = dict(name="exit", mode="replay", strategy=task["strategy"], strategy_sha=task["strategy_sha"],
                   start="2025-03-04", end_excl="2025-03-22", initial_cash=100000,
                   benchmark="A", symbols=[], frequency="1d", fee_bps=3, slippage_bps=2)
    result = books.command("start", payload, "begin")
    assert result["ok"]
    for _ in range(3):
        books.tick()
    account = books.detail(result["account_id"])
    sell, = (r for r in account["fills"] if r["sid"] == "B" and r["side"] == "sell")
    assert sell["row_trace"]["complete"]
    assert sell["row_trace"]["exit"]["position_before"] == 2400
