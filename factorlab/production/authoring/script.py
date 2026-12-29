"""Controlled production module rendering for authored DailyData."""
from __future__ import annotations

import re

from factorlab.api import DailyData

from .engine import _normalize_data
from .recipe import validate_recipe

_PLACEHOLDER = re.compile(r"@@(?:NAME|VERSION|DOMAIN|CURRENCY|RULES)@@")

_TEMPLATE = '''"""Generated controlled FactorLab L1 production module."""

from __future__ import annotations

import csv
from pathlib import Path

from factorlab.api import DailyData

NAME = @@NAME@@
VERSION = @@VERSION@@
DOMAIN = @@DOMAIN@@
CURRENCY = @@CURRENCY@@
RULES = @@RULES@@

_FIELDS = {
    "sessions": ("open_at", "bar_end", "available_at"),
    "membership": ("sid", "start", "end_excl", "available_at"),
    "bars": (
        "sid", "bar_end", "available_at", "open_at", "open_available_at",
        "open", "close", "volume", "execution_open", "split_ratio",
    ),
    "reports": ("sid", "period_end", "available_at", "net_profit"),
}
_NUMERIC = {"open", "close", "execution_open", "split_ratio", "net_profit"}


def _read(table: str) -> list[dict]:
    fields = _FIELDS[table]
    path = Path(__file__).resolve().parent.parent / "data" / f"{table}.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream, strict=True))
    if not rows or tuple(rows[0]) != fields:
        raise ValueError("PRODUCTION_INPUT_INVALID")
    result = []
    for values in rows[1:]:
        if len(values) != len(fields):
            raise ValueError("PRODUCTION_INPUT_INVALID")
        row = {}
        for field, text in zip(fields, values):
            if field == "sid":
                if not text or not text.strip():
                    raise ValueError("PRODUCTION_INPUT_INVALID")
                row[field] = text
            elif field == "volume":
                if not text.isdigit():
                    raise ValueError("PRODUCTION_INPUT_INVALID")
                row[field] = int(text)
            elif field in _NUMERIC:
                if text == "" and field == "close":
                    row[field] = None
                else:
                    row[field] = float(text)
            elif field == "end_excl":
                row[field] = None if text == "" else text
            else:
                if not text:
                    raise ValueError("PRODUCTION_INPUT_INVALID")
                row[field] = text
        result.append(row)
    return result


def build() -> DailyData:
    data_dir = Path(__file__).resolve().parent.parent / "data"
    reports = _read("reports") if (data_dir / "reports.csv").is_file() else None
    return DailyData(
        NAME, VERSION, dict(DOMAIN), CURRENCY,
        _read("sessions"), _read("membership"), _read("bars"), reports,
    )
'''


def _literal(value: object) -> str:
    if value is None:
        return "None"
    if value is True:
        return "True"
    if value is False:
        return "False"
    if type(value) is int:
        return str(value)
    if isinstance(value, str):
        return ascii(value)
    if isinstance(value, list):
        return "[" + ", ".join(_literal(item) for item in value) + "]"
    if isinstance(value, dict):
        items = []
        for key in sorted(value):
            items.append(f"{_literal(key)}: {_literal(value[key])}")
        return "{" + ", ".join(items) + "}"
    raise TypeError(f"unsupported literal type: {type(value).__name__}")


def render_script(data: DailyData, recipe: dict) -> str:
    """Return a deterministic, small production module reading local inputs."""
    normalized = _normalize_data(data)
    parsed = validate_recipe(recipe, None)
    rules: dict[str, object] = {}
    for key in ("days", "append_days", "delay_minutes", "start", "rebuild"):
        if key in parsed:
            rules[key] = parsed[key]
    if "symbols" in parsed:
        rules["symbols"] = list(parsed["symbols"])
    if "rename" in parsed:
        rules["rename_targets"] = sorted(set(parsed["rename"].values()))
    replacements = {
        "@@NAME@@": _literal(normalized.name),
        "@@VERSION@@": _literal(normalized.version),
        "@@DOMAIN@@": _literal(dict(normalized.domain)),
        "@@CURRENCY@@": _literal(normalized.currency),
        "@@RULES@@": _literal(rules),
    }
    def substitute(match: re.Match[str]) -> str:
        return replacements[match.group(0)]

    return _PLACEHOLDER.sub(substitute, _TEMPLATE)
