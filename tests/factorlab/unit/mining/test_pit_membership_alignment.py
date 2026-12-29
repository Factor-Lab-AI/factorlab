"""Regression tests for point-in-time membership alignment before L2 plugins.

Review item 1: null price placeholders produced by ``align_bars`` must only
appear for securities that were members and knowable at each session, so
future or late-known membership revisions cannot change earlier plugin input.
"""

from __future__ import annotations

import json

import pytest

from factorlab.io import artifacts
from factorlab.io.causal import members_as_of, parse_instant, session_grid, visible_bars
from factorlab.io.session_grid import align_bars
from factorlab.mining.factors import FactorPlugin
from factorlab.mining.pipeline import run_mining
from tests.factorlab.unit.mining.synthetic import DOMAIN, mining_folds, publish_demo

T0 = "2024-06-01T00:00:00.000000Z"
T1 = "2025-01-02T21:00:00.000000Z"
T2 = "2025-01-03T21:00:00.000000Z"
T3 = "2025-01-06T21:00:00.000000Z"


def _session(end: str) -> dict:
    return {
        "bar_end": end,
        "open_at": f"{end[:10]}T14:30:00.000000Z",
        "available_at": end,
    }


def _bar(sid: str, end: str, *, available_at: str | None = None, close: float = 10.0) -> dict:
    return {
        "sid": sid,
        "bar_end": end,
        "available_at": end if available_at is None else available_at,
        "open": close - 1.0,
        "close": close,
        "volume": 100.0,
    }


def _canonical(rows) -> list[str]:
    return sorted(json.dumps(row, sort_keys=True, separators=(",", ":")) for row in rows)


def _rows_for(aligned, sid: str, end: str, available_at: str | None = None) -> list[dict]:
    found = [row for row in aligned if row["sid"] == sid and row["bar_end"] == end]
    if available_at is not None:
        found = [row for row in found if row["available_at"] == available_at]
    return found


SESSIONS = (_session(T1), _session(T2), _session(T3))


def test_align_bars_hides_future_member_before_its_start_and_known_time():
    membership = [
        {"sid": "A", "start": T0, "end_excl": None, "available_at": T0},
        {"sid": "B", "start": T2, "end_excl": None, "available_at": T2},
    ]
    aligned = align_bars([], SESSIONS, membership)
    # A future member must not create an empty row in an earlier session.
    assert not [row for row in aligned if row["sid"] == "B" and row["bar_end"] == T1]
    for end in (T2, T3):
        placeholder, = _rows_for(aligned, "B", end)
        assert placeholder["available_at"] == end
        assert placeholder["open"] is None
        assert placeholder["close"] is None
        assert placeholder["volume"] is None
    assert {row["bar_end"] for row in aligned if row["sid"] == "A"} == {T1, T2, T3}


def test_align_bars_keeps_eligible_missing_mask_and_late_bar_revision():
    membership = [{"sid": "A", "start": T0, "end_excl": None, "available_at": T0}]
    bars = [
        _bar("A", T1, close=10.0),
        _bar("A", T2, available_at=T3, close=11.0),
    ]
    aligned = align_bars(bars, SESSIONS, membership)
    t1, = _rows_for(aligned, "A", T1)
    assert t1["available_at"] == T1 and t1["close"] == 10.0
    placeholder, = _rows_for(aligned, "A", T2, available_at=T2)
    assert placeholder["open"] is None
    assert placeholder["close"] is None
    assert placeholder["volume"] is None
    late, = _rows_for(aligned, "A", T2, available_at=T3)
    assert late["close"] == 11.0
    t3, = _rows_for(aligned, "A", T3, available_at=T3)
    assert t3["close"] is None and t3["volume"] is None


@pytest.mark.parametrize("late_kind", ["late_member", "late_correction"])
def test_align_bars_late_known_membership_never_changes_earlier_rows(late_kind):
    base = [
        {"sid": "A", "start": T0, "end_excl": None, "available_at": T0},
        {"sid": "B", "start": T2, "end_excl": None, "available_at": T2},
    ]
    variant = [dict(row) for row in base]
    if late_kind == "late_member":
        variant.append({"sid": "D", "start": T1, "end_excl": None, "available_at": T3})
    else:
        variant.append({"sid": "A", "start": T0, "end_excl": T2, "available_at": T3})
    base_aligned = align_bars([], SESSIONS, base)
    variant_aligned = align_bars([], SESSIONS, variant)
    cutoff = parse_instant(T3)
    base_early = [row for row in base_aligned if parse_instant(row["bar_end"]) < cutoff]
    variant_early = [row for row in variant_aligned if parse_instant(row["bar_end"]) < cutoff]
    assert _canonical(variant_early) == _canonical(base_early)
    if late_kind == "late_member":
        known, = _rows_for(variant_aligned, "D", T3)
        assert known["available_at"] == T3 and known["close"] is None
    else:
        assert _rows_for(variant_aligned, "A", T3) == []
        assert _rows_for(base_aligned, "A", T3)


def test_align_bars_effective_revision_applies_at_known_time_with_exclusive_end():
    membership = [
        {"sid": "C", "start": T0, "end_excl": None, "available_at": T0},
        {"sid": "C", "start": T0, "end_excl": T2, "available_at": T1},
    ]
    aligned = align_bars([], SESSIONS, membership)
    t1, = _rows_for(aligned, "C", T1)
    assert t1["available_at"] == T1 and t1["close"] is None
    assert _rows_for(aligned, "C", T2) == []
    assert _rows_for(aligned, "C", T3) == []


def _sessions_from_bars(bars: list[dict]) -> list[dict]:
    sessions = []
    seen: set[str] = set()
    for row in sorted(bars, key=lambda item: item["bar_end"]):
        end = row["bar_end"]
        if end in seen:
            continue
        seen.add(end)
        sessions.append({
            "bar_end": end,
            "open_at": f"{end[:10]}T14:30:00.000000Z",
            "available_at": end,
        })
    return sessions


def _publish_d1(root, *, version: str, bars: list[dict], membership: list[dict]):
    return artifacts.publish(
        root,
        kind="dataset",
        name="pit_demo_d1",
        version=version,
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
                rows=_sessions_from_bars(bars),
                role="session_calendar",
                grain="session",
                domain=DOMAIN,
                frequency="1d",
                clock={"event": "bar_end", "known": "available_at"},
            ),
        },
        producer={"id": "test.pit_synthetic_d1", "version": "1.0"},
        quality={"status": "pass", "policy": "synthetic_test"},
        capabilities=["daily_open_close", "pit_membership", "sessions"],
    )


@pytest.fixture(scope="module")
def synthetic_releases(tmp_path_factory):
    root = tmp_path_factory.mktemp("pit-releases")
    demo = publish_demo(root / "source", version="2025.1")
    bars = artifacts.read_rows(demo.d1, "bars")
    membership = artifacts.read_rows(demo.d1, "membership")
    base_d1 = _publish_d1(root / "base", version="2025.1", bars=bars, membership=membership)
    extra = [
        {"sid": "B", "start": demo.ts(70), "end_excl": None, "available_at": demo.ts(70)},
        {"sid": "L", "start": demo.ts(50), "end_excl": None, "available_at": demo.ts(80)},
    ]
    variant_d1 = _publish_d1(
        root / "variant",
        version="2025.1-variant",
        bars=bars,
        membership=[*membership, *extra],
    )
    return demo, base_d1, variant_d1


def _probe_plugin(name: str, calls: list[dict]) -> FactorPlugin:
    def compute(data, signals, params):
        rows: list[dict] = []
        for signal in signals:
            bar_rows = [dict(row) for row in data.get("bars", ())]
            member_rows = [dict(row) for row in data.get("membership", ())]
            calls.append({
                "signal": signal,
                "bars": bar_rows,
                "membership": member_rows,
            })
            panel = visible_bars(bar_rows, signal)
            sessions = session_grid(bar_rows, signal)
            latest = sessions[-1] if sessions else None
            visible_sids = sorted(
                sid for sid, by_end in panel.items()
                if latest is not None and latest in by_end
            )
            value = float(len(visible_sids)) if latest is not None else None
            for sid in sorted(members_as_of(member_rows, signal)):
                rows.append({
                    "name": name,
                    "sid": sid,
                    "signal_at": signal,
                    "available_at": signal,
                    "value": value,
                    "reason": "OK",
                })
        return rows

    return FactorPlugin(
        name=name,
        version="1.0",
        kind="price",
        code_version=f"{name.lower()}-v1",
        description="visible bar cross-section probe",
        requires=("bars", "membership"),
        default_params={},
        compute=compute,
    )


def _drift_plugin(name: str) -> FactorPlugin:
    def compute(data, signals, params):
        lookback = params["lookback"]
        rows: list[dict] = []
        for at in signals:
            panel = visible_bars(data["bars"], at)
            width = lookback + 1
            times = session_grid(data["bars"], at)[-width:]
            for sid in sorted(members_as_of(data["membership"], at)):
                series = [panel.get(sid, {}).get(t, {}).get("close") for t in times]
                valid = len(series) == width and times[-1] == at and all(series)
                rows.append({
                    "name": name,
                    "sid": sid,
                    "signal_at": at,
                    "available_at": at,
                    "value": series[-1] / series[0] - 1 if valid else None,
                    "reason": "OK" if valid else "INCOMPLETE_WINDOW",
                })
        return rows

    return FactorPlugin(
        name=name,
        version="1.0",
        kind="price",
        code_version=f"{name.lower()}-v1",
        description="drift replica over visible bars",
        requires=("bars", "membership"),
        default_params={"lookback": 5},
        compute=compute,
    )


def _run_custom(demo, d1, tmp_path, plugin: FactorPlugin, run_id: str):
    return run_mining(
        d1,
        None,
        registry={plugin.name: plugin},
        work_dir=tmp_path / f"{run_id}-work",
        out_root=tmp_path / f"{run_id}-out",
        name="pit_custom_factors",
        version="1.0",
        domain=DOMAIN,
        folds=mining_folds(demo.days),
        run_id=run_id,
        horizon=1,
        budget=1,
        seed=3,
    )


def test_run_mining_plugin_inputs_exclude_future_and_late_known_members(
    synthetic_releases, tmp_path
):
    demo, base_d1, variant_d1 = synthetic_releases
    base_calls: list[dict] = []
    variant_calls: list[dict] = []
    base_plugin = _probe_plugin("PANEL_PROBE", base_calls)
    variant_plugin = _probe_plugin("PANEL_PROBE", variant_calls)
    base_release = _run_custom(demo, base_d1, tmp_path / "base", base_plugin, "probe-base")
    variant_release = _run_custom(
        demo, variant_d1, tmp_path / "variant", variant_plugin, "probe-variant"
    )

    join_at = parse_instant(demo.ts(70))
    known_at = parse_instant(demo.ts(80))
    base_by_signal = {call["signal"]: call for call in base_calls}
    variant_by_signal = {call["signal"]: call for call in variant_calls}
    assert base_by_signal and set(base_by_signal) == set(variant_by_signal)
    for signal, call in variant_by_signal.items():
        moment = parse_instant(signal)
        if moment < known_at:
            assert not [row for row in call["bars"] if row["sid"] == "L"], signal
            assert not [row for row in call["membership"] if row["sid"] == "L"], signal
        if moment < join_at:
            assert not [row for row in call["bars"] if row["sid"] == "B"], signal
            assert not [row for row in call["membership"] if row["sid"] in {"B", "L"}], signal
            base_call = base_by_signal[signal]
            assert _canonical(call["bars"]) == _canonical(base_call["bars"]), signal
            assert _canonical(call["membership"]) == _canonical(base_call["membership"]), signal

    def _values(release):
        return {
            (row["name"], row["sid"], row["signal_at"]): row
            for row in artifacts.read_rows(release, "factor_value")
        }

    base_values = _values(base_release)
    variant_values = _values(variant_release)
    early_base = {
        key: value for key, value in base_values.items() if parse_instant(key[2]) < join_at
    }
    early_variant = {
        key: value for key, value in variant_values.items() if parse_instant(key[2]) < join_at
    }
    assert early_variant == early_base

    for sid, first_index in (("B", 70), ("L", 80)):
        signals = sorted(
            (
                key[2] for key in variant_values
                if key[0] == "PANEL_PROBE" and key[1] == sid
            ),
            key=parse_instant,
        )
        assert signals == [demo.ts(index) for index in range(first_index, 96)], sid
        assert all(variant_values[("PANEL_PROBE", sid, signal)]["reason"] == "OK" for signal in signals)
    day70 = variant_by_signal[demo.ts(70)]
    b_rows = [row for row in day70["bars"] if row["sid"] == "B"]
    assert len(b_rows) == 1
    assert b_rows[0]["bar_end"] == demo.ts(70)
    assert b_rows[0]["available_at"] == demo.ts(70)
    assert b_rows[0]["open"] is None and b_rows[0]["close"] is None and b_rows[0]["volume"] is None
    assert not [row for row in variant_by_signal[demo.ts(69)]["bars"] if row["sid"] == "B"]
    day80 = variant_by_signal[demo.ts(80)]
    l_rows = [row for row in day80["bars"] if row["sid"] == "L"]
    assert len(l_rows) == 1
    assert l_rows[0]["bar_end"] == demo.ts(80)
    assert l_rows[0]["available_at"] == demo.ts(80)
    assert l_rows[0]["open"] is None and l_rows[0]["close"] is None
    assert not [row for row in variant_by_signal[demo.ts(79)]["bars"] if row["sid"] == "L"]


def test_default_plugins_keep_historical_values_and_missing_session_mask(
    synthetic_releases, tmp_path
):
    demo, base_d1, variant_d1 = synthetic_releases
    kwargs = dict(
        work_dir=tmp_path / "work",
        out_root=tmp_path / "out",
        version="1.0",
        domain=DOMAIN,
        folds=mining_folds(demo.days),
        horizon=1,
        budget=2,
        seed=7,
    )
    base_release = run_mining(
        base_d1,
        demo.d2,
        name="pit_default_base",
        run_id="default-base",
        **kwargs,
    )
    variant_kwargs = dict(kwargs, work_dir=tmp_path / "variant-work", out_root=tmp_path / "variant-out")
    variant_release = run_mining(
        variant_d1,
        demo.d2,
        name="pit_default_variant",
        run_id="default-variant",
        **variant_kwargs,
    )
    base_values = artifacts.read_rows(base_release, "factor_value")
    variant_values = artifacts.read_rows(variant_release, "factor_value")
    assert {row["name"] for row in variant_values} == {"MOM_20", "REPORT_NP_YOY"}
    cutoff = parse_instant(demo.ts(70))
    base_early = {
        (row["name"], row["sid"], row["signal_at"]): row
        for row in base_values if parse_instant(row["signal_at"]) < cutoff
    }
    variant_early = {
        (row["name"], row["sid"], row["signal_at"]): row
        for row in variant_values if parse_instant(row["signal_at"]) < cutoff
    }
    assert variant_early == base_early

    bars = artifacts.read_rows(variant_d1, "bars", columns=["sid", "bar_end"])
    s2_ends = {row["bar_end"] for row in bars if row["sid"] == "S2"}
    missing = [index for index in range(len(demo.days)) if demo.ts(index) not in s2_ends]
    assert missing, "synthetic fixture must retain an S2 missing session"
    missing_index = missing[0]
    mom_s2 = {
        row["signal_at"]: row for row in variant_values
        if row["name"] == "MOM_20" and row["sid"] == "S2"
    }
    assert mom_s2
    session_index = {demo.ts(index): index for index in range(len(demo.days))}
    for signal_at, row in mom_s2.items():
        index = session_index[signal_at]
        if missing_index <= index <= missing_index + 20:
            assert row["value"] is None, (index, row)
            assert row["reason"] == "MISSING_INPUT", (index, row)
        else:
            assert row["value"] is not None, (index, row)
            assert row["reason"] == "OK", (index, row)
    recovered = demo.ts(missing_index + 21)
    assert recovered in mom_s2 and mom_s2[recovered]["value"] is not None


def test_business_drift_replica_is_stable_until_future_members_become_visible(
    synthetic_releases, tmp_path
):
    demo, base_d1, variant_d1 = synthetic_releases
    base_plugin = _drift_plugin("drift")
    variant_plugin = _drift_plugin("drift")
    base_release = _run_custom(demo, base_d1, tmp_path / "base", base_plugin, "drift-base")
    variant_release = _run_custom(
        demo, variant_d1, tmp_path / "variant", variant_plugin, "drift-variant"
    )
    base_values = artifacts.read_rows(base_release, "factor_value")
    variant_values = artifacts.read_rows(variant_release, "factor_value")
    cutoff = parse_instant(demo.ts(70))
    base_early = {
        (row["sid"], row["signal_at"]): row
        for row in base_values if parse_instant(row["signal_at"]) < cutoff
    }
    variant_early = {
        (row["sid"], row["signal_at"]): row
        for row in variant_values if parse_instant(row["signal_at"]) < cutoff
    }
    assert variant_early == base_early
    for sid, first_index in (("B", 70), ("L", 80)):
        late = {
            row["signal_at"]: row for row in variant_values if row["sid"] == sid
        }
        assert sorted(late, key=parse_instant) == [
            demo.ts(index) for index in range(first_index, 96)
        ]
        assert all(row["value"] is None for row in late.values())
        assert all(row["reason"] == "INCOMPLETE_WINDOW" for row in late.values())
