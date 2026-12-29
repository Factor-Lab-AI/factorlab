"""Publish a calibrated, project-owned daily feed through the standard L1 port."""

from __future__ import annotations

import math
import re
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from factorlab.io.causal import format_instant, parse_instant
from factorlab.scaffold import ProjectError

from .pipeline import produce

if TYPE_CHECKING:
    from factorlab.api import DailyData

_FIELDS = {
    "sessions": dict(open_at="instant", bar_end="instant", available_at="instant"),
    "membership": dict(sid="text", start="instant", end_excl="instant", available_at="instant"),
    "bars": dict(sid="text", bar_end="instant", available_at="instant", open_at="instant",
                 open_available_at="instant", open="float64", close="float64", volume="int64",
                 execution_open="float64", split_ratio="float64"),
    "reports": dict(sid="text", period_end="instant", available_at="instant", net_profit="float64"),
}
_EVENTS = {"sessions": "bar_end", "bars": "bar_end", "membership": "start", "reports": "period_end"}
_DOMAIN = {"market", "calendar", "timezone", "id_space", "universe"}


def _require(valid: bool) -> None:
    if not valid:
        raise ProjectError("INVALID_DAILY_DATA")


def _table(name: str, currency: str) -> dict:
    event = _EVENTS[name]
    table = dict(name=name, source=name, frequency="1d" if name == "bars" else "event",
                 key=["sid", event, "available_at"], clock=dict(event=event, known="available_at"),
                 columns={k: dict(type=t, nullable=k in ("end_excl", "close"))
                          for k, t in _FIELDS[name].items()})
    if name == "sessions":
        table.update(grain="session", key=["bar_end"])
    if name == "bars":
        for field in ("open", "close", "execution_open"):
            table["columns"][field].update(unit=currency + "/share",
                                           basis="raw" if field == "execution_open" else "initial_share")
    return table


def _rows(table: dict, rows) -> list[dict]:
    _require(bool(rows))
    seen = set()
    result = []
    for original in rows:
        _require(isinstance(original, dict) and original.keys() == table["columns"].keys())
        row = dict(original)
        for field, spec in table["columns"].items():
            value = row[field]
            if spec["nullable"] and value is None:
                continue
            if spec["type"] == "instant":
                row[field] = format_instant(parse_instant(value))
            elif spec["type"] == "text":
                _require(isinstance(value, str) and bool(value.strip()))
            elif spec["type"] == "int64":
                _require(type(value) is int and 0 <= value < 2 ** 63)
            else:
                _require(type(value) in (float, int) and math.isfinite(value)
                         and (field == "net_profit" or value > 0))
        key = tuple(row[k] for k in table["key"])
        _require(key not in seen)
        seen.add(key)
        result.append(row)
    return result


def _validate(rows: dict, zone: ZoneInfo) -> list[str]:
    grid = {}
    dates = set()
    for row in rows["sessions"]:
        _require(row["available_at"] <= row["open_at"] < row["bar_end"])
        grid[row["bar_end"]] = row["open_at"]
        dates.add(parse_instant(row["bar_end"]).astimezone(zone).date().isoformat())
    _require(len(dates) == len(grid))
    for row in rows["membership"]:
        _require(row["end_excl"] is None or row["end_excl"] > row["start"])
    prints = {}
    for row in rows["bars"]:
        _require(grid.get(row["bar_end"]) == row["open_at"] == row["open_available_at"]
                 and row["bar_end"] <= row["available_at"])
        key = row["sid"], row["open_at"]
        values = row["execution_open"], row["split_ratio"], row["open"]
        _require(prints.setdefault(key, values) == values)
    for row in rows.get("reports", ()):
        _require(row["period_end"] <= row["available_at"])
    return sorted(dates)


def _execution(bars: list[dict], currency: str) -> tuple[dict, list[dict]]:
    """One immutable opening print per session. The close may arrive much later."""
    spec = _table("bars", currency)
    spec.update(name="execution", source="execution", frequency="event")
    # bar_end identifies the trading session in a daily fold. Only the open is visible.
    for field in ("close", "volume"):
        del spec["columns"][field]
    prints = {}
    for bar in bars:
        key = (bar["sid"], bar["bar_end"])
        if key not in prints:
            row = {k: bar[k] for k in spec["columns"]}
            row["available_at"] = bar["open_available_at"]
            prints[key] = row
    return spec, list(prints.values())


def publish_daily(root: Path, data: DailyData) -> tuple[Path, Path | None]:
    """Validate both feeds before publication. The caller owns the staging directory."""
    try:
        _require(set(data.domain) == _DOMAIN and bool(re.fullmatch("[A-Z]{3}", data.currency)))
        zone = ZoneInfo(data.domain["timezone"])
        tables = {k: _table(k, data.currency) for k in _FIELDS if k != "reports" or data.reports is not None}
        rows = {name: _rows(spec, getattr(data, name)) for name, spec in tables.items()}
        dates = _validate(rows, zone)
        tables["bars"].update(expected_sessions=dates,
                              expected_symbols=sorted({r["sid"] for r in rows["bars"]}))
        events = [parse_instant(row[_EVENTS[key]]).astimezone(zone).date()
                  for key, group in rows.items() for row in group]
        product = dict(version=data.version, start=min(events).isoformat(),
                       end_excl=(max(events) + timedelta(days=1)).isoformat(),
                       calibration={"max_quarantine_ratio": 0}, quality_policy="daily.v1", **data.domain)

        def publish(name: str, keys: tuple[str, ...]) -> Path:
            recipe = {"product": dict(product, name=name), "tables": [tables[k] for k in keys]}
            return produce(root, recipe, {k: rows[k] for k in keys})

        tables["execution"], rows["execution"] = _execution(rows["bars"], data.currency)
        prices = publish(data.name, ("bars", "membership", "sessions", "execution"))
        reports = publish(data.name + "_reports", ("reports",)) if "reports" in rows else None
        return prices, reports
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise ProjectError("INVALID_DAILY_DATA") from None
