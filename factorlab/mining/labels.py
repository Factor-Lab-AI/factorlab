"""L2 forward return labels using next-session open entry and exit open."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .causal import format_instant, members_as_of, parse_instant, select_latest, session_grid
from factorlab.io.session_grid import known_sessions


@dataclass(frozen=True, slots=True)
class LabelResult:
    value: float | None
    reason: str
    entry_at: str | None = None
    exit_at: str | None = None
    label_known_at: str | None = None


def _valid_numbers(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
        and float(value) > 0.0
    )


def forward_label(
    sid: str,
    signal_at: str,
    bars: Iterable[Mapping[str, Any]],
    membership: Iterable[Mapping[str, Any]],
    *,
    horizon: int = 1,
    known_as_of: str | None = None,
    sessions: Iterable[Mapping[str, Any]] | None = None,
) -> LabelResult:
    """Compute an H-session open-to-open forward label with an explicit cutoff."""
    if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon < 1:
        raise ValueError("INVALID_HORIZON")
    signal_dt = parse_instant(signal_at)
    if sid not in members_as_of(membership, signal_at):
        return LabelResult(None, "NOT_MEMBER")
    bar_rows = list(bars)
    if known_as_of is None:
        known_dt = max(
            (parse_instant(row["available_at"]) for row in bar_rows),
            default=None,
        )
        if known_dt is None:
            return LabelResult(None, "UNMATURED")
        cutoff = format_instant(known_dt)
    else:
        known_dt = parse_instant(known_as_of)
        cutoff = format_instant(known_dt)
    if sessions is None:
        calendar = session_grid(bar_rows, cutoff)
        planned_clock = None
    else:
        schedule = known_sessions(sessions, cutoff)
        calendar = [row["bar_end"] for row in schedule]
        planned_clock = {row["bar_end"]: row["open_at"] for row in schedule}
    session_instants = [parse_instant(value) for value in calendar]
    entry_index = next((i for i, moment in enumerate(session_instants) if moment > signal_dt), None)
    if entry_index is None:
        return LabelResult(None, "UNMATURED")
    exit_index = entry_index + horizon
    if exit_index >= len(calendar):
        return LabelResult(None, "UNMATURED")
    entry_at = calendar[entry_index]
    exit_at = calendar[exit_index]
    latest = select_latest(
        bar_rows,
        key_fields=("sid", "bar_end"),
        known_col="available_at",
        as_of=cutoff,
    )
    visible = {(row["sid"], row["bar_end"]): row for row in latest}

    def resolve_row(bar_end: str) -> tuple[Mapping[str, Any] | None, str]:
        found = visible.get((sid, bar_end))
        if found is not None:
            return found, "OK"
        for row in bar_rows:
            if row.get("sid") == sid and row.get("bar_end") == bar_end:
                if "available_at" in row and parse_instant(row["available_at"]) > known_dt:
                    return None, "UNMATURED"
                return None, "MISSING"
        return None, "MISSING"

    # Price lookup uses the close key, while the scheduled trade occurs at the open.
    if planned_clock is None:
        planned_entry = visible.get((sid, entry_at), {}).get("open_at")
        planned_exit = visible.get((sid, exit_at), {}).get("open_at")
    else:
        planned_entry = planned_clock[entry_at]
        planned_exit = planned_clock[exit_at]
    entry_row, entry_status = resolve_row(entry_at)
    if entry_status == "UNMATURED":
        return LabelResult(None, "UNMATURED")
    if entry_row is None or not _valid_numbers(entry_row.get("open")):
        return LabelResult(None, "MISSING_ENTRY", planned_entry, planned_exit)
    exit_row, exit_status = resolve_row(exit_at)
    if exit_status == "UNMATURED":
        return LabelResult(None, "UNMATURED")
    if exit_row is None or not _valid_numbers(exit_row.get("open")):
        return LabelResult(None, "MISSING_EXIT", planned_entry, planned_exit)
    entry_at = planned_entry or entry_at
    exit_at = planned_exit or exit_at
    known_candidates = [
        parse_instant(entry_row["available_at"]),
        parse_instant(exit_row["available_at"]),
        parse_instant(exit_at),
    ]
    label_known = format_instant(max(known_candidates))
    value = float(exit_row["open"]) / float(entry_row["open"]) - 1.0
    return LabelResult(value, "OK", entry_at, exit_at, label_known)
