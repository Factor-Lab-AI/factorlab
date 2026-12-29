"""The starter accepts a pre-announced calendar and the legacy direct-call input."""
import runpy

import pytest


def test_drift_ends_each_window_at_its_signal_for_both_input_formats(tmp_path):
    """Direct callers may supply either pre-announced sessions or just old price rows."""
    from factorlab.scaffold import create

    root = tmp_path / "calendar"
    create(root)
    source = runpy.run_path(str(root / "production/prices.py"))["build"]()
    factor = runpy.run_path(str(root / "factors/drift.py"))["build"]()
    dates = [s["bar_end"] for s in source.sessions]
    bars = [dict(sid="X", bar_end=day, available_at=day, close=price)
            for day, price in zip(dates, [100, 90, 99, 109, 110, 121, 135])]
    data = {"membership": [dict(sid="X", start=dates[0], end_excl=None,
                                available_at=dates[0])], "bars": bars}
    inputs = {
        "legacy": data,
        "announced": {**data, "sessions": source.sessions},
        "empty": {**data, "sessions": []},
        "no_signal_session": {**data, "sessions": source.sessions[:5]},
        "one_gap": {**data, "bars": bars[1:], "sessions": source.sessions},
    }
    observed = {}
    for name, available in inputs.items():
        try:
            rows = factor.compute(available, dates[5:7], factor.default_params)
        except KeyError as exc:
            observed[name] = ("missing input", exc.args[0])
        else:
            observed[name] = [(r["signal_at"], r["value"], r["reason"]) for r in rows]
    valid = [(dates[5], pytest.approx(.21, rel=0, abs=1e-12), "OK"),
             (dates[6], pytest.approx(.50, rel=0, abs=1e-12), "OK")]
    missing = [(day, None, "INCOMPLETE_WINDOW") for day in dates[5:7]]
    assert observed == {
        "legacy": valid, "announced": valid, "empty": missing,
        "no_signal_session": missing, "one_gap": [missing[0], valid[1]],
    }
