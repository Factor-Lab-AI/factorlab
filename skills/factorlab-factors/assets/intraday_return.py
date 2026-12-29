"""Compute one same-session open-to-close return per visible member and signal."""

from factorlab.api import FactorPlugin, members_as_of, visible_bars


def compute(data, signals, params):
    rows = []
    for signal in signals:
        panel = visible_bars(data["bars"], signal)
        for sid in sorted(members_as_of(data["membership"], signal)):
            bar = panel.get(sid, {}).get(signal, {})
            opening, closing = bar.get("open"), bar.get("close")
            value = None
            if opening is not None and closing is not None:
                value = params["scale"] * (closing / opening - 1)
            rows.append({
                "name": "intraday_return", "sid": sid, "signal_at": signal,
                "available_at": signal, "value": value,
                "reason": "MISSING_INPUT" if value is None else "OK",
            })
    return rows


def build() -> FactorPlugin:
    return FactorPlugin("intraday_return", "1.0", "price", "intraday-return-v1",
                        "Scaled intraday return", ("bars", "membership"), {"scale": 1}, compute)
