"""Calibrate mapped rows against recipe time, interval, range, key and grid rules."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from .errors import ProductionError
from .fields import coerce_value, parse_instant
from .minute_grid import classify_local_time, grid_slots
from .recipe import ColumnSpec, ProductSpec, TableRecipe
from .sources import SourceSnapshot, canonical_json


@dataclass(frozen=True, slots=True)
class TableResult:
    """Calibrated rows and machine-readable diagnostics for one recipe table."""

    rows: Iterable[dict]
    issues: tuple[dict, ...]
    summary: dict
    coverage: dict


def _display(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value)


def _detail(spec: ColumnSpec, reason: str) -> str:
    if reason == "NULL_VALUE":
        return "value is required"
    if reason == "TYPE_ERROR":
        return f"expected {spec.type}"
    if reason == "NON_FINITE":
        return "non-finite number"
    if reason == "RANGE_ERROR":
        if spec.min_value is not None or spec.max_value is not None:
            return f"min={spec.min_value}, max={spec.max_value}"
        return f"outside {spec.type} range"
    return reason


def _key_text(table: TableRecipe, raw_mapped: dict) -> str:
    return canonical_json({key: raw_mapped.get(key) for key in table.key})


def _key_dict(table: TableRecipe, coerced: dict) -> dict:
    return {key: coerced[key] for key in table.key}


def _window(product: ProductSpec):
    return parse_instant(product.start), parse_instant(product.end_excl)


@lru_cache(maxsize=64)
def _calendar_sessions(calendar: str, start_iso: str,
                       end_excl_iso: str) -> tuple[date, ...]:
    import exchange_calendars

    if start_iso >= end_excl_iso:
        return ()
    end_last = (date.fromisoformat(end_excl_iso) - timedelta(days=1)).isoformat()
    calendar_obj = exchange_calendars.get_calendar(calendar)
    index = calendar_obj.sessions_in_range(start_iso, end_last)
    return tuple(stamp.date() for stamp in index)


def _resolve_expected_sessions(table: TableRecipe, start_dt, end_dt, local_tz):
    if table.expected_sessions:
        return (
            tuple(date.fromisoformat(day) for day in table.expected_sessions),
            "expected_sessions",
        )
    calendar = table.domain.get("calendar")
    start_date = start_dt.astimezone(local_tz).date()
    end_local = end_dt.astimezone(local_tz)
    if (end_local.hour, end_local.minute, end_local.second,
            end_local.microsecond) == (0, 0, 0, 0):
        end_date_excl = end_local.date()
    else:
        end_date_excl = end_local.date() + timedelta(days=1)
    try:
        sessions = _calendar_sessions(
            calendar, start_date.isoformat(), end_date_excl.isoformat())
    except Exception as exc:
        raise ProductionError(
            "EXPECTED_SESSIONS_MISSING",
            "expected sessions cannot be resolved; declare expected_sessions "
            "or a supported calendar",
            table=table.name, calendar=calendar, field="expected_sessions",
        ) from exc
    return sessions, "calendar"


def calibrate_table(table: TableRecipe, snapshot: SourceSnapshot,
                    product: ProductSpec) -> TableResult:
    """Map, validate, quarantine and sort one table's source snapshot."""
    specs_by_name = {spec.name: spec for spec in table.columns}
    if snapshot.fields:
        for spec in table.columns:
            source_field = table.mapping.get(spec.name, spec.name)
            if source_field not in snapshot.fields:
                raise ProductionError(
                    "COLUMN_MISSING", "source is missing a mapped column",
                    source=snapshot.name, table=table.name,
                    column=spec.name, field=source_field,
                )
    start_dt, end_dt = _window(product)
    window_start = start_dt - timedelta(days=table.warmup_days)
    local_tz = ZoneInfo(table.domain["timezone"])
    id_column = next(
        (name for name in ("sid", "issuer_id") if name in specs_by_name), None)
    event_column = table.clock.event
    interval_end_column = (
        "end_excl" if event_column == "start" and "end_excl" in specs_by_name else None)
    minute = table.minute_interval
    end_of_bar = table.bar_semantics == "end"

    # An interval group (stable sid + start) is relevant when any valid version
    # intersects the window or is first known inside the window. Revisions that
    # shorten an open membership stay with the group instead of being filtered
    # out by their shortened interval alone.
    interval_groups: dict[tuple, bool] = {}
    if interval_end_column is not None and snapshot.rows:
        id_spec = specs_by_name.get(id_column) if id_column is not None else None
        event_spec = specs_by_name[event_column]
        end_spec = specs_by_name[interval_end_column]
        known_column = table.clock.known
        known_spec = specs_by_name.get(known_column)
        for raw_row in snapshot.rows:
            if id_spec is not None:
                id_ok, id_value, _ = coerce_value(
                    raw_row.get(table.mapping.get(id_column, id_column)), id_spec)
                if not id_ok:
                    continue
            else:
                id_value = None
            event_ok, event_value, _ = coerce_value(
                raw_row.get(table.mapping.get(event_column, event_column)), event_spec)
            if not event_ok or event_value is None:
                continue
            end_ok, end_value, _ = coerce_value(
                raw_row.get(table.mapping.get(interval_end_column, interval_end_column)),
                end_spec)
            if not end_ok:
                continue
            start_value_dt = parse_instant(event_value)
            end_value_dt = parse_instant(end_value) if end_value is not None else None
            intersects = (
                start_value_dt < end_dt
                and (end_value_dt is None or end_value_dt > window_start)
            )
            known_in_window = False
            if known_spec is not None:
                known_ok, known_value, _ = coerce_value(
                    raw_row.get(table.mapping.get(known_column, known_column)), known_spec)
                if known_ok and known_value is not None:
                    known_dt = parse_instant(known_value)
                    known_in_window = start_dt <= known_dt < end_dt
            group_key = (id_value, event_value)
            relevant = interval_groups.get(group_key, False)
            interval_groups[group_key] = relevant or intersects or known_in_window

    valid_rows: list[dict] = []
    issues: list[dict] = []
    seen_keys: dict[tuple, int] = {}
    observed_ids: set = set()
    source_rows = len(snapshot.rows)
    out_of_window = 0
    in_window = 0
    quarantined = 0

    for index, raw_row in enumerate(snapshot.rows):
        raw_mapped = {
            spec.name: raw_row.get(table.mapping.get(spec.name, spec.name))
            for spec in table.columns
        }
        key_text = _key_text(table, raw_mapped)
        coerced: dict = {}
        row_errors: list[dict] = []
        for spec in table.columns:
            raw_value = raw_mapped[spec.name]
            ok, value, reason = coerce_value(raw_value, spec)
            if ok:
                coerced[spec.name] = value
            else:
                row_errors.append({
                    "table_name": table.name,
                    "row_index": index,
                    "reason": reason,
                    "field": spec.name,
                    "key": key_text,
                    "value": _display(raw_value),
                    "detail": _detail(spec, reason),
                })
        event_ok = event_column in coerced
        window_state: bool | None = None
        event_dt = None
        if event_ok:
            event_dt = parse_instant(coerced[event_column])
            if interval_end_column is not None:
                if interval_end_column in coerced and (
                        id_column is None or id_column in coerced):
                    group_key = (
                        None if id_column is None else coerced[id_column],
                        coerced[event_column])
                    window_state = interval_groups.get(group_key, False)
            else:
                window_state = window_start <= event_dt < end_dt
        if window_state is False:
            out_of_window += 1
            continue
        if window_state is True:
            in_window += 1
            if id_column is not None and id_column in coerced:
                observed_ids.add(coerced[id_column])
        if row_errors:
            issues.extend(row_errors)
            quarantined += 1
            continue
        if window_state is None:
            continue

        if minute is not None:
            local = event_dt.astimezone(local_tz)
            grid_reason = classify_local_time(
                local.hour, local.minute,
                seconds=local.second, microsecond=local.microsecond,
                sessions=table.sessions, interval_minutes=minute,
                end_of_bar=end_of_bar,
            )
            if grid_reason != "ok":
                raise ProductionError(
                    "MINUTE_GRID", "minute bar timestamp is not on the declared grid",
                    table=table.name, field=event_column,
                    key=_key_dict(table, coerced), value=coerced[event_column],
                    reason=grid_reason,
                )

        key_tuple = tuple(coerced[key] for key in table.key)
        if key_tuple in seen_keys:
            raise ProductionError(
                "DUPLICATE_KEY", "duplicate primary key",
                table=table.name, fields=list(table.key),
                key=_key_dict(table, coerced), rows=[seen_keys[key_tuple], index],
            )
        seen_keys[key_tuple] = index
        valid_rows.append({spec.name: coerced[spec.name] for spec in table.columns})

    valid_rows.sort(key=lambda row: tuple(row[key] for key in table.key))
    actual = len(valid_rows)

    if table.frequency == "1d" or minute is not None:
        sessions, scope = _resolve_expected_sessions(
            table, start_dt, end_dt, local_tz)
        session_set = set(sessions)
        if id_column is not None:
            symbols = set(table.expected_symbols) if table.expected_symbols else observed_ids
        else:
            symbols = {None}
        per_day = (
            len(grid_slots(table.sessions, minute, end_of_bar=end_of_bar))
            if minute is not None else 1)
        expected = len(symbols) * len(sessions) * per_day
        covered: set = set()
        for row in valid_rows:
            local = parse_instant(row[event_column]).astimezone(local_tz)
            local_date = local.date()
            if local_date not in session_set:
                continue
            identity = None if id_column is None else row[id_column]
            if identity not in symbols:
                continue
            if minute is not None:
                covered.add((identity, local_date, local.hour * 60 + local.minute))
            else:
                covered.add((identity, local_date))
        missing = max(expected - len(covered), 0)
    elif table.expected_rows is not None:
        expected = table.expected_rows
        scope = "declared_rows"
        missing = max(expected - actual, 0)
    else:
        expected = in_window
        scope = "event_window"
        missing = max(expected - actual, 0)

    summary = {
        "table": table.name,
        "source": table.source,
        "frequency": table.frequency,
        "source_rows": source_rows,
        "out_of_window": out_of_window,
        "in_window": in_window,
        "expected": expected,
        "actual": actual,
        "missing": missing,
        "quarantined": quarantined,
        "status": "pass",
        "scope": scope,
    }
    coverage = {
        "expected": expected,
        "valid": actual,
        "missing": missing,
        "quarantined": quarantined,
        "scope": scope,
        "detail": "calibration",
    }
    return TableResult(
        rows=tuple(valid_rows), issues=tuple(issues), summary=summary, coverage=coverage)


def check_calibration(results, policy: dict) -> None:
    """Raise CALIBRATION_FAILED when any table misses its declared policy."""
    for result in results:
        summary = result.summary
        failed = []
        actual = summary["actual"]
        in_window = summary["in_window"]
        expected = summary["expected"]
        if actual < policy["min_valid_rows"]:
            failed.append("min_valid_rows")
        quarantine_ratio = (summary["quarantined"] / in_window) if in_window else 0.0
        if quarantine_ratio > policy["max_quarantine_ratio"]:
            failed.append("max_quarantine_ratio")
        missing_ratio = (summary["missing"] / expected) if expected else 0.0
        if missing_ratio > policy["max_missing_ratio"]:
            failed.append("max_missing_ratio")
        if failed:
            raise ProductionError(
                "CALIBRATION_FAILED", "calibration policy failed",
                table=summary["table"], failed=failed,
                expected=expected, actual=actual,
                quarantined=summary["quarantined"], missing=summary["missing"],
                issues=[dict(issue) for issue in result.issues[:5]],
            )
