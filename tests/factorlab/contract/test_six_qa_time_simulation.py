"""Independently check slice boundaries and synthetic replay accounting."""

from __future__ import annotations

from pathlib import Path

import pytest


T0 = "2025-01-06T21:00:00.000000Z"
T1 = "2025-01-07T14:30:00.000000Z"
T2 = "2025-01-08T14:30:00.000000Z"
T3 = "2025-01-09T14:30:00.000000Z"


def test_slice_retains_visible_revisions_and_hides_future(tmp_path: Path) -> None:
    from factorlab.io.artifacts import Table, publish
    from factorlab.io.slices import materialize, read_slice

    columns = {"sid": "text", "period_end": "instant", "available_at": "instant", "net_profit": "float64"}
    rows = [
        dict(sid="A", period_end=T0, available_at=T1, net_profit=10.0),
        dict(sid="A", period_end=T0, available_at=T2, net_profit=20.0),
        dict(sid="A", period_end=T0, available_at=T3, net_profit=999.0),
        dict(sid="B", period_end=T1, available_at=T1, net_profit=30.0),
        dict(sid="C", period_end=T2, available_at=T2, net_profit=40.0),
    ]
    source = publish(tmp_path / "public", kind="dataset", name="filings", version="r1",
                     tables={"reports": Table(
                         columns, ("sid", "period_end", "available_at"), rows,
                         clock={"event": "period_end", "known": "available_at"},
                     )})
    identity = dict(layer="L2", run="qa", fold="fold-1", purpose="score")
    manifest = materialize(source, "reports", tmp_path / "work", **identity,
                           start=T0, end_excl=T2, as_of=T2, columns=list(columns),
                           time_col="period_end", key=("sid", "period_end"))
    observed = read_slice(manifest, **identity)
    assert len(observed) == 3
    assert {(r["sid"], r["period_end"], r["available_at"], r["net_profit"]) for r in observed} == {
        ("A", T0, T1, 10.0), ("A", T0, T2, 20.0), ("B", T1, T1, 30.0),
    }


def _request() -> dict:
    return dict(
        request_id="qa-replay", initial_cash=1000.0, fee_bps=20.0,
        slippage_bps=0.0, benchmark="qa-index",
        events=[
            dict(at=T0, prices={"A": 50.0}, benchmark=100.0),
            dict(at=T1, prices={"A": 100.0}, benchmark=100.0),
            dict(at=T2, prices={"A": 110.0}, benchmark=102.0),
        ],
        targets=[dict(at=T0, weights={"A": 0.5})],
    )


def test_replay_first_fill_is_strictly_later_and_charges_cost() -> None:
    from factorlab.simulation import replay

    report = replay(_request())
    assert len(report["fills"]) == 1
    assert len(report["nav"]) == 3
    # At T1 buy 5 at 100 plus a 1 fee. At T2 cash 499 plus 5 * 110 = 1049.
    assert report["total_return"] == pytest.approx(0.049, abs=1e-12)
    assert report["max_drawdown"] == pytest.approx(0.001, abs=1e-12)
    assert report["excess_return"] == pytest.approx(0.029, abs=1e-12)


def test_replay_missing_execution_price_cannot_fill_from_old_mark() -> None:
    from factorlab.simulation import replay

    request = _request()
    request["events"] = request["events"][:2]
    request["events"][1]["prices"] = {}
    report = replay(request)
    assert report["fills"] == []
    assert report["total_return"] == pytest.approx(0.0, abs=1e-12)


def test_replay_no_signal_and_constant_benchmark_has_no_sharpe() -> None:
    from factorlab.simulation import replay

    request = _request()
    request["targets"] = []
    for event in request["events"]:
        event["benchmark"] = 100.0
    report = replay(request)
    assert report["fills"] == []
    assert report["total_return"] == 0.0
    assert report["sharpe"] is None
