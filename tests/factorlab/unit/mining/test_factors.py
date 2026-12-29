"""Unit tests for L2 factor plugins: causal MOM_20 and report net-profit YoY."""
from __future__ import annotations

import pytest

from factorlab.mining.factors import factor_plugins, implementation_sha256


def _ts(day: int) -> str:
    return f"2025-01-{day:02d}T21:00:00.000000Z"


def _bar(sid, day, close, available_at=None, open_=None):
    return {
        "sid": sid,
        "bar_end": _ts(day),
        "available_at": _ts(day) if available_at is None else available_at,
        "open": close if open_ is None else open_,
        "close": close,
        "volume": 100.0,
    }


def _membership(sid, start="2024-06-01", end_excl=None, available_at="2024-06-01T00:00:00.000000Z"):
    return {"sid": sid, "start": start, "end_excl": end_excl, "available_at": available_at}


def test_mom20_plugin_is_causal_and_keeps_expected_member_denominator():
    bars = []
    for day in range(1, 23):
        bars.append(_bar("S1", day, 100.0 + day))
        bars.append(_bar("S2", day, 200.0 - day))
    # A late revision of S1's signal-day bar is not visible at signal_at.
    bars.append(_bar("S1", 22, 999.0, available_at=_ts(23)))
    membership = [
        _membership("S1"),
        _membership("S2"),
        _membership("S3", end_excl="2025-01-05"),
        _membership("S4", start="2025-01-22"),
    ]
    plugin = factor_plugins()["MOM_20"]
    assert plugin.requires == ("bars", "membership")
    rows = plugin.compute({"bars": bars, "membership": membership}, [_ts(22)], dict(plugin.default_params))
    assert [row["sid"] for row in rows] == ["S1", "S2", "S4"]
    s1 = rows[0]
    assert s1["name"] == "MOM_20"
    assert s1["signal_at"] == _ts(22) and s1["available_at"] == _ts(22)
    assert s1["reason"] == "OK"
    assert s1["value"] == pytest.approx(122.0 / 102.0 - 1.0, abs=1e-12)
    s2 = rows[1]
    assert s2["value"] == pytest.approx((200.0 - 22) / (200.0 - 2) - 1.0, abs=1e-12)
    s4 = rows[2]
    assert (s4["value"], s4["reason"]) == (None, "MISSING_INPUT")


def test_mom20_uses_revision_visible_at_signal_and_missing_bar_reason():
    bars = []
    for day in range(1, 21):
        bars.append(_bar("S1", day, 100.0))
    # Revision of the signal-day bar known before signal_at is visible; a later
    # revision available after signal_at must be ignored.
    bars.append(_bar("S1", 21, 110.0, available_at=_ts(21)))
    bars.append(_bar("S1", 21, 120.0, available_at=_ts(22)))
    membership = [_membership("S1"), _membership("S2")]
    bars.append(_bar("S2", 1, 100.0))
    for day in range(2, 22):
        if day != 11:
            bars.append(_bar("S2", day, 100.0))
    rows = factor_plugins()["MOM_20"].compute(
        {"bars": bars, "membership": membership}, [_ts(21)], {"lookback": 20}
    )
    by_sid = {row["sid"]: row for row in rows}
    assert by_sid["S1"]["reason"] == "OK"
    assert by_sid["S1"]["value"] == pytest.approx(110.0 / 100.0 - 1.0, abs=1e-12)
    assert (by_sid["S2"]["value"], by_sid["S2"]["reason"]) == (None, "MISSING_INPUT")


def test_report_plugin_uses_visible_revisions_prior_year_and_emits_missing_rows():
    reports = [
        {"sid": "S1", "period_end": "2023-09-30T00:00:00.000000Z", "available_at": "2023-10-25T20:00:00.000000Z", "net_profit": 100.0},
        {"sid": "S1", "period_end": "2024-09-30T00:00:00.000000Z", "available_at": "2024-10-25T20:00:00.000000Z", "net_profit": 120.0},
        {"sid": "S1", "period_end": "2024-09-30T00:00:00.000000Z", "available_at": "2025-01-10T20:00:00.000000Z", "net_profit": 150.0},
        {"sid": "S2", "period_end": "2024-09-30", "available_at": "2024-10-25T20:00:00.000000Z", "net_profit": 80.0},
    ]
    membership = [
        _membership("S1"),
        _membership("S2"),
        _membership("S3"),
        _membership("S4", end_excl="2025-01-05"),
    ]
    plugin = factor_plugins()["REPORT_NP_YOY"]
    assert plugin.requires == ("reports", "membership")
    signals = ["2025-01-02T21:00:00.000000Z", "2025-01-15T21:00:00.000000Z"]
    rows = plugin.compute({"reports": reports, "membership": membership}, signals,
                          dict(plugin.default_params))
    by_key = {(row["sid"], row["signal_at"]): row for row in rows}
    assert set(by_key) == {
        ("S1", signals[0]), ("S1", signals[1]),
        ("S2", signals[0]), ("S2", signals[1]),
        ("S3", signals[0]), ("S3", signals[1]),
        ("S4", signals[0]),
    }
    assert (by_key[("S4", signals[0])]["value"], by_key[("S4", signals[0])]["reason"]) == (
        None, "NO_VISIBLE_REPORT"
    )
    before = by_key[("S1", signals[0])]
    assert before["name"] == "REPORT_NP_YOY"
    assert before["available_at"] == signals[0]
    assert before["reason"] == "OK"
    assert before["value"] == pytest.approx(120.0 / 100.0 - 1.0, abs=1e-12)
    after = by_key[("S1", signals[1])]
    assert after["value"] == pytest.approx(150.0 / 100.0 - 1.0, abs=1e-12)
    assert by_key[("S2", signals[0])]["reason"] == "NO_PRIOR_YEAR_REPORT"
    assert (by_key[("S3", signals[0])]["value"], by_key[("S3", signals[0])]["reason"]) == (
        None, "NO_VISIBLE_REPORT"
    )


def test_implementation_digest_is_deterministic_and_param_sensitive():
    plugin = factor_plugins()["MOM_20"]
    first = implementation_sha256(plugin, {"lookback": 20})
    assert len(first) == 64 and int(first, 16) >= 0
    assert implementation_sha256(plugin, {"lookback": 20}) == first
    assert implementation_sha256(plugin, {"lookback": 19}) != first
    assert set(factor_plugins()) == {"MOM_20", "REPORT_NP_YOY"}


def test_mom_rejects_unsupported_lookback():
    plugin = factor_plugins()["MOM_20"]
    with pytest.raises(ValueError) as exc:
        plugin.compute({"bars": [], "membership": []}, [], {"lookback": 19})
    assert str(exc.value) == "PARAM_MISMATCH"
