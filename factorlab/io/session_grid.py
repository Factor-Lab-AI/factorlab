"""Bind an optional frozen daily calendar to price slices without inferring prices."""

from __future__ import annotations

from .causal import members_as_of, parse_instant, select_latest

SESSION_COLUMNS = ("bar_end", "open_at", "available_at")


def daily_projection(doc, bar_columns, membership_columns):
    """Pin sessions when declared. Older datasets retain their bars-only calendar."""
    projection = {"bars": list(bar_columns), "membership": list(membership_columns)}
    for table in doc["tables"]:
        if table["name"] != "sessions":
            continue
        clock = table.get("clock") or {}
        fields = {c["name"]: c["type"] for c in table["columns"]}
        if (
            table["key"] != ["bar_end"]
            or clock.get("event") != "bar_end"
            or clock.get("known") != "available_at"
            or any(fields.get(key) != "instant" for key in SESSION_COLUMNS)
        ):
            raise ValueError("INVALID_SESSION_SCHEMA")
        projection["sessions"] = list(SESSION_COLUMNS)
    return projection


def session_specs(specs):
    """Mirror each price slice's source, window, purpose and SHA."""
    return [
        (source, "sessions", purpose, start, end, event, interval, SESSION_COLUMNS, pin)
        for source, table, purpose, start, end, event, interval, _, pin in specs
        if table == "bars"
    ]


def known_sessions(sessions, cutoff):
    """Knowable trading sessions up to ``cutoff`` for forward label clocks.

    Missing-price days stay in the sequence. Sessions whose close or calendar
    availability is after the cutoff do not participate; the latest visible
    revision of each ``bar_end`` supplies the planned open time.
    """
    cutoff_dt = parse_instant(cutoff)
    visible = []
    for row in sessions:
        for field in ("bar_end", "open_at", "available_at"):
            if field not in row:
                raise ValueError("MISSING_FIELD")
        end = parse_instant(row["bar_end"])
        open_at = parse_instant(row["open_at"])
        known = parse_instant(row["available_at"])
        if known > cutoff_dt or end > cutoff_dt:
            continue
        if open_at >= end or known > end:
            raise ValueError("INVALID_SESSION_CLOCK")
        visible.append(dict(row))
    latest = select_latest(
        visible, key_fields=("bar_end",), known_col="available_at", as_of=cutoff
    )
    return sorted(latest, key=lambda row: parse_instant(row["bar_end"]))


def align_bars(bars, sessions, membership):
    """Make each scheduled close visible even when no quote has arrived.

    A null placeholder is visible at close only for securities that are members
    at that close using membership revisions known by then. A later actual
    price revision supersedes it only at its own availability. Never change the
    source slice.
    """
    schedule = {}
    previous_end = None
    for row in sorted(sessions, key=lambda s: s["bar_end"]):
        end = parse_instant(row["bar_end"])
        start = parse_instant(row["open_at"])
        if (
            start >= end
            or (previous_end is not None and previous_end >= start)
            or parse_instant(row["available_at"]) > end
        ):
            raise ValueError("INVALID_SESSION_CLOCK")
        previous_end = end
        schedule[row["bar_end"]] = row

    aligned = []
    present = set()
    for bar in bars:
        end = bar["bar_end"]
        if end not in schedule:
            continue
        session = schedule[end]
        known = max(bar["available_at"], session["available_at"])
        aligned.append({**bar, "open_at": session["open_at"], "available_at": known})
        if known <= end:
            present.add((bar["sid"], end))

    membership_rows = list(membership)
    active_by_end = {
        end: members_as_of(membership_rows, end) for end in schedule
    }
    for sid in sorted({sid for active in active_by_end.values() for sid in active}):
        for end, session in schedule.items():
            if sid in active_by_end[end] and (sid, end) not in present:
                aligned.append(
                    {
                        "sid": sid,
                        "bar_end": end,
                        "open_at": session["open_at"],
                        "available_at": end,
                        "open": None,
                        "close": None,
                        "volume": None,
                    }
                )
    return aligned
