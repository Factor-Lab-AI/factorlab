"""The execution print has its own visibility and never supplies a missing close."""
from datetime import date, timedelta
import json

import pytest

from factorlab.io.artifacts import read_rows
from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.scaffold import create
from factorlab.six.books import Books


def scenario(tmp_path, change):
    root = tmp_path / "project"
    create(root)
    path = root / "production/prices.py"
    path.write_text(path.read_text().replace("    domain =", "    " + change + "\n    domain ="))
    project = load_project(root)
    run = execute(project)
    (key, (sha, spec)), = run.plans().items()
    replay, = read_rows(run.release("simulation"), "replay")
    report = json.loads(replay["report"])
    events = spec["events"]
    calendar = project.source().sessions
    assert [e["at"] for e in events] == [d["open_at"] for d in calendar[41:55]]
    payload = dict(name="account", strategy=key, strategy_sha=sha, mode="replay",
                   start=events[0]["at"][:10],
                   end_excl=(date.fromisoformat(events[-1]["at"][:10]) + timedelta(days=1)).isoformat(),
                   initial_cash=100000, benchmark="A", symbols=[], frequency="1d",
                   fee_bps=3, slippage_bps=2)
    books = Books(run.root, tmp_path / "state", run.plans())
    started = books.command("start", payload, "first")
    assert started["ok"]
    for _ in events:
        books.tick()
    actual = books.detail(started["account_id"])
    assert actual["nav_history"] == report["nav"]
    assert [{k: v for k, v in f.items() if k != "row_trace"} for f in actual["fills"]] == report["fills"]
    return run, events[1], [f for f in actual["fills"] if f["at"] == events[1]["at"]]


@pytest.mark.parametrize("change", [
    'bars[102]["available_at"] = sessions[-1]["bar_end"]',
    'bars.append(dict(bars[102], close=888, available_at=sessions[53]["bar_end"]))',
])
def test_late_or_revised_close_preserves_first_known_open_in_business_replay(tmp_path, change):
    run, event, fills = scenario(tmp_path, change)
    assert event["prices"].get("B") == 41.6474
    trade, = (f for f in fills if f["sid"] == "B")
    assert trade["quantity"] == 1200 and trade["side"] == "buy"
    assert trade["fee"] == pytest.approx(1200 * 41.6474 * 1.0002 * .0003, abs=1e-12)
    assert trade["row_trace"]["execution"]["available_at"] == event["at"]
    bars = read_rows(run.release("dataset"), "bars")
    changed = [r for r in bars if r["open_at"] == event["at"] and r["sid"] == "B"]
    assert max(r["available_at"] for r in changed) > event["at"]
    # A separate, deduplicated open projection must not expose a late close.
    quotes = read_rows(run.release("dataset"), "execution")
    row, = (q for q in quotes if q["open_at"] == event["at"] and q["sid"] == "B")
    assert row["available_at"] == row["open_available_at"] == row["open_at"]
    assert "close" not in row and "volume" not in row
    assert row["execution_open"] == trade["price"]
    counts = {f["fold"]: json.loads(f["row_counts"]) for f in read_rows(run.release("strategy"), "fold")}
    assert counts["decision"]["execution"] == 56
    assert counts["decision"]["bars"] == (55 if len(changed) == 1 else 57)
    assert counts["search"]["execution"] == 48


def test_no_print_no_price_or_fill(tmp_path):
    run, event, fills = scenario(tmp_path, "bars.pop(102)")
    assert "B" not in event["prices"]
    assert {fill["sid"] for fill in fills} == {"C"}
    assert not any(row["open_at"] == event["at"] and row["sid"] == "B"
                   for row in read_rows(run.release("dataset"), "bars"))
