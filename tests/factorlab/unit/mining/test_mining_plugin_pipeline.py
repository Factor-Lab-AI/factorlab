"""Focused tests for the L2 plugin registry, causal supply and traceability."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from factorlab.io import artifacts
from factorlab.io.causal import members_as_of, parse_instant
from factorlab.mining.factors import FactorPlugin
from factorlab.mining.pipeline import MiningFold, run_mining
from tests.factorlab.unit.mining.synthetic import (
    DOMAIN,
    SIDS,
    mining_folds,
    publish_demo,
)


def _custom_plugin(
    name: str,
    *,
    version: str = "1.2",
    requires: tuple[str, ...] = ("bars", "membership"),
    params: dict | None = None,
    calls: list[dict] | None = None,
    description: str | None = None,
    compute=None,
) -> FactorPlugin:
    if compute is None:
        def compute(data, signals, plugin_params):
            if calls is not None:
                calls.append({
                    "keys": tuple(data.keys()),
                    "signals": list(signals),
                    "params": dict(plugin_params),
                    "data": {
                        key: [dict(row) for row in rows]
                        for key, rows in data.items()
                    },
                })
            rows: list[dict] = []
            for signal in signals:
                for sid in sorted(members_as_of(data.get("membership", ()), signal)):
                    bars = [row for row in data.get("bars", ()) if row["sid"] == sid]
                    value = float(len(bars)) if bars else None
                    rows.append({
                        "name": name,
                        "sid": sid,
                        "signal_at": signal,
                        "available_at": signal,
                        "value": value,
                        "reason": "OK" if bars else "NO_BARS",
                    })
            return rows

    return FactorPlugin(
        name=name,
        version=version,
        kind="price",
        code_version=f"{name.lower()}-v1",
        description=description or f"custom factor {name}",
        requires=requires,
        default_params={} if params is None else dict(params),
        compute=compute,
    )


def _seed_run(demo, tmp_path: Path, **overrides):
    kwargs = dict(
        work_dir=tmp_path / "work",
        out_root=tmp_path / "out",
        name="custom_factors",
        version="1.0",
        domain=DOMAIN,
        folds=mining_folds(demo.days),
        run_id="custom-mining",
        horizon=1,
        budget=1,
        seed=3,
    )
    kwargs.update(overrides)
    return kwargs


def test_custom_pure_price_registry_replaces_defaults_and_supplies_only_visible_data(tmp_path):
    demo = publish_demo(tmp_path / "releases")
    calls: list[dict] = []
    plugin = _custom_plugin("drift", params={"lookback": 20}, calls=calls)
    release = run_mining(
        demo.d1,
        None,
        registry={plugin.name: plugin},
        **_seed_run(demo, tmp_path),
    )
    doc = artifacts.describe(release)
    assert doc["kind"] == "factor"
    assert {ref["alias"] for ref in doc["inputs"]} == {"d1"}

    defs = artifacts.read_rows(release, "factor_def")
    assert [row["name"] for row in defs] == ["drift"]
    assert json.loads(defs[0]["requires"]) == ["bars", "membership"]
    assert json.loads(defs[0]["params"]) == {"lookback": 20}
    assert defs[0]["version"] == "1.2"

    values = artifacts.read_rows(release, "factor_value")
    assert {row["name"] for row in values} == {"drift"}
    assert values
    for row in values:
        assert row["available_at"] == row["signal_at"]
        assert row["sid"] in SIDS
        if row["value"] is not None:
            assert row["value"] >= 0.0
        assert row["reason"]

    trials = artifacts.read_rows(release, "trial")
    assert len(trials) == 1
    trial = trials[0]
    assert trial["trial_id"] == "trial_0"
    assert trial["plugin"] == "drift"
    assert trial["plugin_version"] == "1.2"
    assert trial["parent"] == ""
    assert trial["hypothesis"] == "custom factor drift"
    assert json.loads(trial["params"]) == {"lookback": 20}
    assert trial["status"] == "completed"
    assert trial["failure"] == ""
    inputs = json.loads(trial["inputs"])
    assert any(item == f"d1:{demo.d1_sha256}" for item in inputs)
    assert not any(item.startswith("d2:") for item in inputs)

    run_row = artifacts.read_rows(release, "run")[0]
    assert run_row["d2_sha256"] == ""
    config = json.loads(run_row["config_json"])
    assert [item["name"] for item in config["candidates"]] == ["drift"]
    assert config["candidates"][0]["version"] == "1.2"
    assert config["candidates"][0]["params"] == {"lookback": 20}
    assert config["candidates"][0]["requires"] == ["bars", "membership"]

    slice_rows = artifacts.read_rows(release, "slice_ref")
    assert {row["table_name"] for row in slice_rows} >= {"bars", "membership"}
    assert "reports" not in {row["table_name"] for row in slice_rows}
    assert {row["purpose"] for row in slice_rows if row["table_name"] == "bars"} == {
        "warmup", "signal", "settlement"
    }
    manifests = list((tmp_path / "work" / "mining" / "custom-mining").rglob("slice.json"))
    assert len(manifests) >= len(slice_rows)

    assert calls
    signals_seen = {call["signals"][0] for call in calls}
    day40 = demo.ts(40)
    assert day40 in signals_seen
    for call in calls:
        assert len(call["signals"]) == 1
        assert set(call["keys"]) == {"bars", "membership"}
        assert call["params"] == {"lookback": 20}
        signal = parse_instant(call["signals"][0])
        for row in call["data"]["bars"]:
            assert parse_instant(row["available_at"]) <= signal
            assert parse_instant(row["bar_end"]) <= signal
        for row in call["data"]["membership"]:
            assert parse_instant(row["available_at"]) <= signal
            assert parse_instant(row["start"]) <= signal
    day40_call = next(call for call in calls if call["signals"] == [day40])
    hidden_revision = [
        row for row in day40_call["data"]["bars"]
        if row["sid"] == "S1"
        and row["bar_end"] == day40
        and parse_instant(row["available_at"]) > parse_instant(day40)
    ]
    assert hidden_revision == []


def test_custom_registry_order_budget_and_missing_required_input(tmp_path):
    demo = publish_demo(tmp_path / "releases")
    first = _custom_plugin("Z_FIRST")
    second = _custom_plugin("A_SECOND", version="2.0")
    registry = {first.name: first, second.name: second}

    one = run_mining(
        demo.d1, None, registry=registry,
        **_seed_run(demo, tmp_path / "one", budget=1, run_id="budget-1"),
    )
    assert [row["name"] for row in artifacts.read_rows(one, "factor_def")] == ["Z_FIRST"]
    assert {row["name"] for row in artifacts.read_rows(one, "factor_value")} == {"Z_FIRST"}
    trials_one = artifacts.read_rows(one, "trial")
    assert [row["plugin"] for row in trials_one] == ["Z_FIRST"]
    config_one = json.loads(artifacts.read_rows(one, "run")[0]["config_json"])
    assert [item["name"] for item in config_one["candidates"]] == ["Z_FIRST", "A_SECOND"]

    two = run_mining(
        demo.d1, None, registry=registry,
        **_seed_run(demo, tmp_path / "two", budget=2, run_id="budget-2"),
    )
    assert {row["name"] for row in artifacts.read_rows(two, "factor_value")} == {
        "Z_FIRST", "A_SECOND"
    }
    trials_two = artifacts.read_rows(two, "trial")
    assert [(row["trial_id"], row["plugin"]) for row in trials_two] == [
        ("trial_0", "Z_FIRST"), ("trial_1", "A_SECOND")
    ]
    assert all(row["parent"] == "" for row in trials_two)

    # A candidate outside the budget does not make its source a required input.
    report = _custom_plugin("REPORT_ONLY", requires=("reports", "membership"),
                            params={"mode": "report"})
    mixed = {first.name: first, report.name: report}
    only_first = run_mining(
        demo.d1, None, registry=mixed,
        **_seed_run(demo, tmp_path / "mixed", budget=1, run_id="mixed-1"),
    )
    assert {row["name"] for row in artifacts.read_rows(only_first, "factor_value")} == {"Z_FIRST"}
    assert "reports" not in {
        row["table_name"] for row in artifacts.read_rows(only_first, "slice_ref")
    }

    # Missing required report library is rejected before any work/out side effect.
    for registry_case, run_id, code in (
        (None, "missing-default", "MISSING_REQUIRED_INPUT"),
        (mixed, "missing-mixed", "MISSING_REQUIRED_INPUT"),
    ):
        work = tmp_path / f"work-{run_id}"
        out = tmp_path / f"out-{run_id}"
        kwargs = _seed_run(
            demo, tmp_path / "unused", budget=2, run_id=run_id,
            work_dir=work, out_root=out,
        )
        try:
            run_mining(demo.d1, None, registry=registry_case, **kwargs)
        except ValueError as exc:
            assert code in str(exc)
        else:
            assert False, "expected missing required input rejection"
        assert not work.exists()
        assert not out.exists()

    unknown = _custom_plugin("UNKNOWN_SOURCE", requires=("bars", "membership", "sentiment"))
    work = tmp_path / "work-unknown"
    out = tmp_path / "out-unknown"
    kwargs = _seed_run(
        demo, tmp_path / "unused", budget=1, run_id="unknown",
        work_dir=work, out_root=out,
    )
    try:
        run_mining(demo.d1, None, registry={unknown.name: unknown}, **kwargs)
    except ValueError as exc:
        assert "MISSING_REQUIRED_INPUT" in str(exc)
    else:
        assert False, "expected unknown required source rejection"
    assert not work.exists()
    assert not out.exists()


def test_invalid_factor_output_is_isolated_and_recovery_rejects_changed_registry(tmp_path):
    demo = publish_demo(tmp_path / "releases")

    def bad_compute(data, signals, params):
        signal = signals[0]
        return [{
            "name": "BAD_OUTPUT",
            "sid": next(iter(sorted(members_as_of(data["membership"], signal)))),
            "signal_at": signal,
            "available_at": signal,
            "value": float("nan"),
            "reason": "OK",
        }]

    bad = _custom_plugin("BAD_OUTPUT", compute=bad_compute)
    work = tmp_path / "work-bad-only"
    out = tmp_path / "out-bad-only"
    kwargs = _seed_run(
        demo, tmp_path / "bad-only", budget=1, run_id="bad-only",
        work_dir=work, out_root=out,
    )
    try:
        run_mining(demo.d1, None, registry={bad.name: bad}, **kwargs)
    except ValueError as exc:
        assert "NO_SUCCESSFUL_CANDIDATES" in str(exc)
    else:
        assert False, "expected failed candidate not to publish a release"
    assert not out.exists()

    good = _custom_plugin("GOOD_PX", params={"lookback": 20})
    mixed = run_mining(
        demo.d1, None, registry={bad.name: bad, good.name: good},
        **_seed_run(demo, tmp_path / "mixed-bad", budget=2, run_id="mixed-bad"),
    )
    trials = artifacts.read_rows(mixed, "trial")
    assert [(row["trial_id"], row["plugin"], row["status"]) for row in trials] == [
        ("trial_0", "BAD_OUTPUT", "failed"),
        ("trial_1", "GOOD_PX", "completed"),
    ]
    assert "INVALID_FACTOR_OUTPUT" in trials[0]["failure"]
    assert [row["name"] for row in artifacts.read_rows(mixed, "factor_def")] == ["GOOD_PX"]
    assert {row["name"] for row in artifacts.read_rows(mixed, "factor_value")} == {"GOOD_PX"}

    trace = _custom_plugin("TRACE_PX", params={"lookback": 20})
    kwargs = _seed_run(
        demo, tmp_path / "trace", budget=1, run_id="trace",
        work_dir=tmp_path / "trace-work", out_root=tmp_path / "trace-out",
    )
    first = run_mining(demo.d1, None, registry={trace.name: trace}, **kwargs)
    first_sha = artifacts.describe(first)["release_sha256"]
    again = run_mining(demo.d1, None, registry={trace.name: trace}, **kwargs)
    assert again == first
    assert artifacts.describe(again)["release_sha256"] == first_sha

    changed = _custom_plugin("TRACE_PX", params={"lookback": 19})
    try:
        run_mining(demo.d1, None, registry={changed.name: changed}, **kwargs)
    except ValueError as exc:
        assert str(exc) == "RSI_STATE_MISMATCH"
    else:
        assert False, "expected changed registry recovery to reject"
