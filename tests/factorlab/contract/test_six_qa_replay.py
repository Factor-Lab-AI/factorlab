"""Independent L5 accounting, boundary and durable replay checks."""
from __future__ import annotations

import pytest

from factorlab.simulation import replay
from factorlab.simulation.account import SimulationAccount
from factorlab.simulation.errors import SimulationError

T0 = "2026-01-05T14:30:00Z"
T1 = "2026-01-06T14:30:00Z"
T2 = "2026-01-07T14:30:00Z"
T3 = "2026-01-08T14:30:00Z"


def _request():
    return dict(
        request_id="qa-ledger", initial_cash=1000, fee_bps=20, slippage_bps=0,
        benchmark="QA",
        events=[
            dict(at=T0, event_id="missing", prices={}, benchmark=100),
            dict(at=T1, event_id="fill", prices={"A": 100}, benchmark=100),
            dict(at=T2, event_id="split", prices={"A": 55}, splits={"A": 2}, benchmark=102),
        ],
        targets=[dict(at="2026-01-02T21:00:00Z", target_id="target-A", weights={"A": 0.5}),
                 dict(at=T0, target_id="retry-A", weights={"A": 0.5})],
    )


def test_fees_missing_price_and_split_reconcile():
    report = replay(_request())
    assert [n["nav"] for n in report["nav"]] == pytest.approx([1000, 999, 1049])
    fill, = report["fills"]
    assert (fill["at"], fill["target_id"]) == (T1, "retry-A")
    assert (fill["quantity"], fill["price"], fill["fee"]) == pytest.approx((5, 100, 1))
    assert report["cash"] == pytest.approx(499)
    assert report["positions"]["A"]["quantity"] == pytest.approx(10)


def test_reopened_ledger_does_not_duplicate_split_or_fee(tmp_path):
    request = _request()
    path = tmp_path / "qa.sqlite"
    account = SimulationAccount.create(path, account_id="qa")
    assert account.command("start", {k: request[k] for k in
                           ("initial_cash", "fee_bps", "slippage_bps", "benchmark")}, "open")["ok"]
    for target in request["targets"]:
        assert account.submit_target(target)["ok"]
    for event in request["events"]:
        assert account.process_event(event)["ok"]
    reopened = SimulationAccount.open(path)
    for event in request["events"][1:]:
        assert reopened.process_event(event)["ok"]
    assert [row["event_id"] for row in reopened.events()] == ["missing", "fill", "split"]
    fill, = reopened.fills()
    assert (fill["seq"], fill["target_id"], fill["fee"]) == (2, "retry-A", 1)
    assert [row["nav"] for row in reopened.nav()] == pytest.approx([1000, 999, 1049])
    assert [row["amount"] for row in reopened.cash_flows() if row["kind"] == "fee"] == [-1]


def test_historical_replay_has_half_open_end():
    request = _request()
    request["end_excl"] = T2
    request["events"] = request["events"][:2]
    report = replay(request)
    assert [row["at"] for row in report["nav"]] == [T0, T1]
    assert report["final_nav"] == pytest.approx(999)


def test_historical_replay_rejects_conflicting_event_id():
    request = _request()
    request["events"].append(dict(at=T3, event_id="split", prices={"A": 56}, benchmark=103))
    with pytest.raises(SimulationError, match="EVENT_CONFLICT"):
        replay(request)


@pytest.mark.parametrize("boundary", ["start", "end_excl"])
def test_untrimmed_event_rejected_without_ledger_side_effect(tmp_path, boundary):
    request = _request()
    request["start"] = T0 if boundary == "end_excl" else T1
    request["end_excl"] = T2 if boundary == "end_excl" else T3
    with pytest.raises(SimulationError, match="EVENT_OUT_OF_RANGE"):
        replay(request)

    account = SimulationAccount.create(tmp_path / "bounded.sqlite", account_id="qa")
    config = {k: request[k] for k in
              ("initial_cash", "fee_bps", "slippage_bps", "benchmark", "start", "end_excl")}
    assert account.command("start", config, "open")["ok"]
    assert account.submit_target(request["targets"][1])["ok"]
    assert account.process_event(request["events"][1])["ok"]

    def snapshot():
        return (account.status(), account.events(), account.orders(), account.fills(),
                account.cash_flows(), account.nav(), account.positions(), account.benchmark())

    before = snapshot()
    rejected = request["events"][2 if boundary == "end_excl" else 0]
    with pytest.raises(SimulationError, match="EVENT_OUT_OF_RANGE"):
        account.process_event(rejected)
    assert snapshot() == before
