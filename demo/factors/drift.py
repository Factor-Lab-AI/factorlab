"""Five-session return with explicit missing observations."""

from __future__ import annotations

from factorlab.api import FactorPlugin, members_as_of, session_grid, visible_bars


def compute(data: dict, signals: list[str], params: dict) -> list[dict]:
    rows = []
    for at in signals:
        panel = visible_bars(data["bars"], at)
        width = params["lookback"] + 1
        # A calendar can be announced before its sessions have occurred.
        grid = session_grid(data.get("sessions", data["bars"]), at)
        stop = grid.index(at) + 1 if at in grid else 0
        times = grid[max(0, stop - width):stop]
        for sid in sorted(members_as_of(data["membership"], at)):
            series = [panel.get(sid, {}).get(t, {}).get("close") for t in times]
            valid = len(series) == width and times[-1] == at and all(series)
            rows.append(dict(name="drift", sid=sid, signal_at=at, available_at=at,
                             value=series[-1] / series[0] - 1 if valid else None,
                             reason="OK" if valid else "INCOMPLETE_WINDOW"))
    return rows


def build() -> FactorPlugin:
    return FactorPlugin("drift", "1.0", "price", "drift-v1", "Rolling return",
                        ("bars", "membership", "sessions"), {"lookback": 5}, compute)
