"""Trailing close return over consecutive trading sessions."""

from factorlab.api import FactorPlugin, members_as_of, session_grid, visible_bars

NAME = "momentum"


def compute(data: dict, signals: list[str], params: dict) -> list[dict]:
    lookback = params["lookback"]
    if type(lookback) is not int or lookback < 1:
        raise ValueError("INVALID_LOOKBACK")

    rows = []
    for at in signals:
        grid = session_grid(data["sessions"], at)
        # A calendar can already include announced sessions after the signal.
        stop = grid.index(at) + 1
        window = grid[max(0, stop - lookback - 1):stop]
        panel = visible_bars(data["bars"], at)
        for sid in sorted(members_as_of(data["membership"], at)):
            prices = panel.get(sid, {})
            closes = [prices.get(day, {}).get("close") for day in window]
            value = None
            if len(window) < lookback + 1:
                reason = "INSUFFICIENT_HISTORY"
            elif None in closes:
                reason = "MISSING_INPUT"
            else:
                value = closes[-1] / closes[0] - 1
                reason = "OK"
            rows.append({
                "name": NAME, "sid": sid, "signal_at": at, "available_at": at,
                "value": value, "reason": reason,
            })
    return rows


def build() -> FactorPlugin:
    return FactorPlugin(NAME, "1.0", "momentum", "momentum-v1", "Trailing close return",
                        ("bars", "membership", "sessions"), {"lookback": 20}, compute)
