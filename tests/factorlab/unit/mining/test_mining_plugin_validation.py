"""Focused validation tests for L2 plugin supply and invalid outputs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from factorlab.io import artifacts
from factorlab.io.causal import members_as_of
from factorlab.mining import pipeline as mining_pipeline
from factorlab.mining.factors import FactorPlugin
from factorlab.mining.pipeline import run_mining
from tests.factorlab.unit.mining.synthetic import (
    DOMAIN,
    SIDS,
    mining_folds,
    publish_demo,
)


def _plugin(name: str, compute, *, requires=("bars", "membership"), version="1.0") -> FactorPlugin:
    return FactorPlugin(
        name=name,
        version=version,
        kind="price",
        code_version=f"{name.lower()}-v1",
        description=f"plugin {name}",
        requires=tuple(requires),
        default_params={},
        compute=compute,
    )


def _good_compute(name: str):
    def compute(data, signals, params):
        rows = []
        for signal in signals:
            for sid in sorted(members_as_of(data["membership"], signal)):
                rows.append({
                    "name": name,
                    "sid": sid,
                    "signal_at": signal,
                    "available_at": signal,
                    "value": float(SIDS.index(sid) + 1),
                    "reason": "OK",
                })
        return rows
    return compute


def _bad_compute(name: str):
    def compute(data, signals, params):
        signal = signals[0]
        members = sorted(members_as_of(data["membership"], signal))
        sid = members[0]
        base = {
            "name": name,
            "sid": sid,
            "signal_at": signal,
            "available_at": signal,
            "value": 1.0,
            "reason": "OK",
        }
        if name == "BAD_NONE":
            return None
        if name == "BAD_SCALAR":
            return [1]
        if name == "BAD_MISSING":
            row = dict(base)
            row.pop("reason")
            return [row]
        if name == "BAD_NAME":
            return [dict(base, name="OTHER")]
        if name == "BAD_SID":
            return [dict(base, sid="NOPE")]
        if name == "BAD_DUP":
            return [base, dict(base)]
        if name == "BAD_SIGNAL":
            return [dict(base, signal_at="2000-01-01T00:00:00.000000Z")]
        if name == "BAD_AVAIL":
            return [dict(base, available_at="2099-01-01T00:00:00.000000Z")]
        if name == "BAD_VALUE":
            return [dict(base, value=True)]
        if name == "BAD_NAN":
            return [dict(base, value=float("nan"))]
        if name == "BAD_REASON":
            return [dict(base, reason="")]
        raise AssertionError(name)
    return compute


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return publish_demo(tmp_path_factory.mktemp("validation-demo") / "releases")


def test_invalid_factor_outputs_are_isolated_and_coded(demo, tmp_path):
    bad_names = [
        "BAD_NONE", "BAD_SCALAR", "BAD_MISSING", "BAD_NAME", "BAD_SID",
        "BAD_DUP", "BAD_SIGNAL", "BAD_AVAIL", "BAD_VALUE", "BAD_NAN", "BAD_REASON",
    ]
    registry = {
        name: _plugin(name, _bad_compute(name))
        for name in bad_names
    }
    registry["GOOD"] = _plugin("GOOD", _good_compute("GOOD"))
    release = run_mining(
        demo.d1,
        None,
        registry=registry,
        work_dir=tmp_path / "work",
        out_root=tmp_path / "out",
        name="validation_factors",
        version="1.0",
        domain=DOMAIN,
        folds=mining_folds(demo.days),
        run_id="validation",
        horizon=1,
        budget=len(registry),
        seed=1,
    )
    trials = artifacts.read_rows(release, "trial")
    by_plugin = {row["plugin"]: row for row in trials}
    assert len(trials) == len(bad_names) + 1
    assert set(by_plugin) == {*bad_names, "GOOD"}
    for name in bad_names:
        row = by_plugin[name]
        assert row["status"] == "failed"
        assert "INVALID_FACTOR_OUTPUT" in row["failure"]
        assert row["selected"] == 0
    assert by_plugin["GOOD"]["status"] == "completed"
    assert by_plugin["GOOD"]["failure"] == ""
    assert by_plugin["GOOD"]["selected"] == 1
    assert [row["name"] for row in artifacts.read_rows(release, "factor_def")] == ["GOOD"]
    values = artifacts.read_rows(release, "factor_value")
    assert values and {row["name"] for row in values} == {"GOOD"}


def test_visible_source_filters_events_and_reports_missing_fields():
    signal = "2025-01-02T21:00:00.000000Z"

    def visible(token, data):
        try:
            return mining_pipeline._visible_source(token, data, signal)
        except Exception as exc:
            assert False, f"_visible_source failed: {type(exc).__name__}: {exc}"

    bars = [
        {"sid": "S1", "bar_end": signal, "available_at": signal, "close": 1.0},
        {"sid": "S1", "bar_end": signal, "available_at": "2025-01-03T21:00:00.000000Z", "close": 2.0},
        {"sid": "S1", "bar_end": "2025-01-03T21:00:00.000000Z", "available_at": signal, "close": 3.0},
    ]
    assert visible("bars", {"factor_bars": bars}) == [bars[0]]
    sessions = [
        {"bar_end": signal, "open_at": "2025-01-02T14:30:00.000000Z", "available_at": signal},
        {"bar_end": "2025-01-03T21:00:00.000000Z", "open_at": "2025-01-03T14:30:00.000000Z",
         "available_at": signal},
    ]
    assert visible("sessions", {"factor_sessions": sessions}) == [sessions[0]]
    reports = [
        {"sid": "S1", "period_end": "2025-01-02", "available_at": signal, "net_profit": 1.0},
        {"sid": "S1", "period_end": "2025-01-03", "available_at": signal, "net_profit": 2.0},
        {"sid": "S1", "period_end": "2025-01-02T00:00:00.000000Z",
         "available_at": "2025-01-03T20:00:00.000000Z", "net_profit": 3.0},
    ]
    assert visible("reports", {"reports": reports}) == [reports[0]]
    members = [
        {"sid": "S1", "start": "2025-01-02", "end_excl": None, "available_at": signal},
        {"sid": "S2", "start": "2025-01-03", "end_excl": None, "available_at": signal},
        {"sid": "S3", "start": "2025-01-03T00:00:00.000000Z", "end_excl": None,
         "available_at": signal},
    ]
    assert visible("membership", {"membership": members}) == [members[0]]

    def missing(token, data):
        try:
            mining_pipeline._visible_source(token, data, signal)
        except ValueError as exc:
            assert str(exc) == "MISSING_FIELD"
        except Exception as exc:
            assert False, f"unexpected {type(exc).__name__}: {exc}"
        else:
            assert False, "expected MISSING_FIELD"

    missing("bars", {"factor_bars": [{"sid": "S1", "bar_end": signal}]})
    missing("bars", {"factor_bars": [{"sid": "S1", "available_at": signal}]})
    missing("reports", {"reports": [{"sid": "S1", "available_at": signal}]})
    missing("reports", {"reports": [{"sid": "S1", "period_end": "2025-99-99",
                                     "available_at": signal}]})
    missing("membership", {"membership": [{"sid": "S1", "available_at": signal}]})


def test_sessions_projection_and_missing_sessions_rejection(demo, tmp_path):
    bars = artifacts.read_rows(demo.d1, "bars")
    membership = artifacts.read_rows(demo.d1, "membership")
    sessions = []
    seen = set()
    for row in bars:
        end = row["bar_end"]
        if end in seen:
            continue
        seen.add(end)
        sessions.append({
            "bar_end": end,
            "open_at": f"{end[:10]}T14:30:00.000000Z",
            "available_at": end,
        })
    d1 = artifacts.publish(
        tmp_path / "sessions-releases",
        kind="dataset",
        name="sessions_d1",
        version="1.0",
        tables={
            "bars": artifacts.Table(
                columns={
                    "sid": "text",
                    "bar_end": "instant",
                    "available_at": "instant",
                    "close": "float64",
                    "open": {"type": "float64", "nullable": True},
                    "volume": "float64",
                },
                key=("sid", "bar_end", "available_at"),
                rows=bars,
                role="market_bar",
                grain="security_time",
                domain=DOMAIN,
                frequency="1d",
                clock={"event": "bar_end", "known": "available_at"},
            ),
            "membership": artifacts.Table(
                columns={
                    "sid": "text",
                    "start": "instant",
                    "end_excl": {"type": "instant", "nullable": True},
                    "available_at": "instant",
                },
                key=("sid", "start", "available_at"),
                rows=membership,
                role="universe_membership",
                grain="security_interval",
                domain=DOMAIN,
                frequency="event",
                clock={"event": "start", "known": "available_at"},
            ),
            "sessions": artifacts.Table(
                columns={
                    "bar_end": "instant",
                    "open_at": "instant",
                    "available_at": "instant",
                },
                key=("bar_end",),
                rows=sessions,
                role="session_calendar",
                grain="session",
                domain=DOMAIN,
                frequency="1d",
                clock={"event": "bar_end", "known": "available_at"},
            ),
        },
        producer={"id": "test.sessions", "version": "1.0"},
        quality={"status": "pass", "policy": "synthetic_test"},
        capabilities=["sessions"],
    )
    calls = []

    def compute(data, signals, params):
        calls.append((set(data), signals[0], [dict(row) for row in data["sessions"]]))
        signal = signals[0]
        return [{
            "name": "SESS_PX",
            "sid": sid,
            "signal_at": signal,
            "available_at": signal,
            "value": float(len(data["sessions"])),
            "reason": "OK",
        } for sid in sorted(members_as_of(data["membership"], signal))]

    plugin = _plugin("SESS_PX", compute, requires=("bars", "membership", "sessions"))
    release = run_mining(
        d1,
        None,
        registry={plugin.name: plugin},
        work_dir=tmp_path / "sessions-work",
        out_root=tmp_path / "sessions-out",
        name="sessions_factors",
        version="1.0",
        domain=DOMAIN,
        folds=mining_folds(demo.days),
        run_id="sessions",
        budget=1,
        seed=1,
    )
    assert {row["name"] for row in artifacts.read_rows(release, "factor_value")} == {"SESS_PX"}
    assert "sessions" in {
        row["table_name"] for row in artifacts.read_rows(release, "slice_ref")
    }
    assert calls
    for keys, signal, rows in calls:
        assert keys == {"bars", "membership", "sessions"}
        assert all(row["bar_end"] <= signal for row in rows)

    bad = _plugin("NEEDS_SESSIONS", _good_compute("NEEDS_SESSIONS"), requires=("sessions",))
    work = tmp_path / "missing-work"
    out = tmp_path / "missing-out"
    try:
        run_mining(
            demo.d1,
            None,
            registry={bad.name: bad},
            work_dir=work,
            out_root=out,
            name="missing_sessions",
            version="1.0",
            domain=DOMAIN,
            folds=mining_folds(demo.days),
            run_id="missing-sessions",
            budget=1,
            seed=1,
        )
    except ValueError as exc:
        assert "MISSING_REQUIRED_INPUT" in str(exc)
    else:
        assert False, "expected missing sessions rejection"
    assert not work.exists()
    assert not out.exists()


def test_budget_beyond_candidate_plan_stops_cleanly(demo, tmp_path):
    plugin = _plugin("SINGLE", _good_compute("SINGLE"))
    release = run_mining(
        demo.d1,
        None,
        registry={plugin.name: plugin},
        work_dir=tmp_path / "work",
        out_root=tmp_path / "out",
        name="budget_extra",
        version="1.0",
        domain=DOMAIN,
        folds=mining_folds(demo.days),
        run_id="budget-extra",
        budget=5,
        seed=1,
    )
    trials = artifacts.read_rows(release, "trial")
    assert [(row["trial_id"], row["plugin"]) for row in trials] == [("trial_0", "SINGLE")]
    run_row = artifacts.read_rows(release, "run")[0]
    assert run_row["used"] == 1
    assert run_row["stop_reason"] == "NO_CANDIDATES"
    assert {row["name"] for row in artifacts.read_rows(release, "factor_value")} == {"SINGLE"}
