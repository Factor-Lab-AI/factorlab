"""Controlled L1 authoring engine: make_data, from_snapshot, write_inputs."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date, timedelta
import math
from pathlib import Path
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from factorlab.api import DailyData
from factorlab.io.artifacts import describe, read_rows
from factorlab.io.causal import format_instant, parse_instant

from .csv_input import COLUMNS, parse_csv_inputs
from .recipe import (
    require_source, validate_name_version, validate_recipe,
)
from .sample import (
    DEFAULT_DAYS, DEFAULT_START, DEFAULT_SYMBOLS, DEMO_CURRENCY, DEMO_DOMAIN,
    build_synthetic, serialize_tables,
)

_DOMAIN_KEYS = frozenset({"market", "id_space", "universe", "calendar", "timezone"})
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_INT_MAX = 2 ** 63
_SESSION_COLUMNS = frozenset(COLUMNS["sessions"])
_MEMBERSHIP_COLUMNS = frozenset(COLUMNS["membership"])
_BAR_COLUMNS = frozenset(COLUMNS["bars"])
_REPORT_COLUMNS = frozenset(COLUMNS["reports"])


def _invalid(detail: str = "") -> None:
    raise ValueError("PRODUCTION_INPUT_INVALID" + (f": {detail}" if detail else ""))


def _scope(detail: str = "") -> None:
    raise ValueError("PRODUCTION_SCOPE" + (f": {detail}" if detail else ""))


def _unsupported(detail: str = "") -> None:
    raise ValueError("PRODUCTION_UNSUPPORTED" + (f": {detail}" if detail else ""))


def _check_sequence(rows: object, table: str) -> list:
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes, bytearray)):
        _invalid(f"{table} rows")
    if not rows:
        _invalid(f"{table} empty")
    return list(rows)


def _check_row(row: object, columns: frozenset[str], where: str) -> None:
    if not isinstance(row, Mapping) or set(row) != columns:
        _invalid(where)


def _sid(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _invalid(where)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        _invalid(where)
    return value


def _instant(value: object, where: str):
    try:
        dt = parse_instant(value)
        return format_instant(dt), dt
    except (ValueError, TypeError, OverflowError):
        _invalid(where)


def _float_value(value: object, where: str, *, positive: bool) -> float:
    if type(value) not in (int, float):
        _invalid(where)
    number = float(value)
    if not math.isfinite(number) or (positive and number <= 0):
        _invalid(where)
    return number


def _volume_value(value: object, where: str) -> int:
    if type(value) is not int or not 0 <= value < _INT_MAX:
        _invalid(where)
    return value


def _validate_meta(domain: object, currency: object) -> tuple[dict[str, str], str]:
    if not isinstance(domain, Mapping) or set(domain) != _DOMAIN_KEYS:
        _invalid("domain")
    result: dict[str, str] = {}
    for key in ("market", "id_space", "universe", "calendar", "timezone"):
        value = domain[key]
        if not isinstance(value, str) or not value.strip():
            _invalid("domain")
        result[key] = value
    try:
        ZoneInfo(result["timezone"])
    except (ZoneInfoNotFoundError, ValueError):
        _invalid("domain")
    if not isinstance(currency, str) or not _CURRENCY_RE.fullmatch(currency):
        _invalid("currency")
    return result, currency


def _normalize_sessions(rows: object, zone: ZoneInfo):
    normalized = []
    seen_keys: set[str] = set()
    seen_dates: set[date] = set()
    grid: dict[str, str] = {}
    for index, row in enumerate(_check_sequence(rows, "sessions"), 1):
        where = f"sessions row {index}"
        _check_row(row, _SESSION_COLUMNS, where)
        open_s, open_dt = _instant(row["open_at"], f"{where} open_at")
        bar_s, bar_dt = _instant(row["bar_end"], f"{where} bar_end")
        avail_s, avail_dt = _instant(row["available_at"], f"{where} available_at")
        if not (avail_dt <= open_dt < bar_dt):
            _invalid(f"{where} time order")
        if bar_s in seen_keys:
            _invalid("sessions duplicate key")
        seen_keys.add(bar_s)
        local_date = bar_dt.astimezone(zone).date()
        if local_date in seen_dates:
            _invalid("sessions duplicate date")
        seen_dates.add(local_date)
        grid[bar_s] = open_s
        normalized.append({
            "open_at": open_s, "bar_end": bar_s, "available_at": avail_s,
        })
    normalized.sort(key=lambda item: item["bar_end"])
    return normalized, grid


def _normalize_membership(rows: object):
    normalized = []
    seen: set[tuple[str, str, str]] = set()
    for index, row in enumerate(_check_sequence(rows, "membership"), 1):
        where = f"membership row {index}"
        _check_row(row, _MEMBERSHIP_COLUMNS, where)
        sid = _sid(row["sid"], f"{where} sid")
        start_s, start_dt = _instant(row["start"], f"{where} start")
        avail_s, _ = _instant(row["available_at"], f"{where} available_at")
        if row["end_excl"] is None:
            end_s = None
        else:
            end_s, end_dt = _instant(row["end_excl"], f"{where} end_excl")
            if end_dt <= start_dt:
                _invalid(f"{where} end_excl")
        key = (sid, start_s, avail_s)
        if key in seen:
            _invalid("membership duplicate key")
        seen.add(key)
        normalized.append({
            "sid": sid, "start": start_s, "end_excl": end_s, "available_at": avail_s,
        })
    normalized.sort(key=lambda item: (item["sid"], item["start"], item["available_at"]))
    return normalized


def _normalize_bars(rows: object, grid: dict[str, str]):
    normalized = []
    seen: set[tuple[str, str, str]] = set()
    prints: dict[tuple[str, str], tuple[float, float, float]] = {}
    for index, row in enumerate(_check_sequence(rows, "bars"), 1):
        where = f"bars row {index}"
        _check_row(row, _BAR_COLUMNS, where)
        sid = _sid(row["sid"], f"{where} sid")
        bar_s, bar_dt = _instant(row["bar_end"], f"{where} bar_end")
        open_s, open_dt = _instant(row["open_at"], f"{where} open_at")
        available_s, available_dt = _instant(row["available_at"], f"{where} available_at")
        open_avail_s, _ = _instant(row["open_available_at"], f"{where} open_available_at")
        if grid.get(bar_s) != open_s or open_s != open_avail_s:
            _invalid(f"{where} session grid")
        if available_dt < bar_dt:
            _invalid(f"{where} available_at")
        opening = _float_value(row["open"], f"{where} open", positive=True)
        execution_open = _float_value(
            row["execution_open"], f"{where} execution_open", positive=True
        )
        split_ratio = _float_value(row["split_ratio"], f"{where} split_ratio", positive=True)
        if row["close"] is None:
            closing = None
        else:
            closing = _float_value(row["close"], f"{where} close", positive=True)
        volume = _volume_value(row["volume"], f"{where} volume")
        key = (sid, bar_s, available_s)
        if key in seen:
            _invalid("bars duplicate key")
        seen.add(key)
        print_key = (sid, open_s)
        values = (execution_open, split_ratio, opening)
        if print_key in prints and prints[print_key] != values:
            _invalid(f"{where} opening print changed")
        prints[print_key] = values
        normalized.append({
            "sid": sid, "bar_end": bar_s, "available_at": available_s,
            "open_at": open_s, "open_available_at": open_avail_s,
            "open": opening, "close": closing, "volume": volume,
            "execution_open": execution_open, "split_ratio": split_ratio,
        })
    normalized.sort(key=lambda item: (item["sid"], item["bar_end"], item["available_at"]))
    return normalized


def _normalize_reports(rows: object):
    if rows is None:
        return None
    normalized = []
    seen: set[tuple[str, str, str]] = set()
    for index, row in enumerate(_check_sequence(rows, "reports"), 1):
        where = f"reports row {index}"
        _check_row(row, _REPORT_COLUMNS, where)
        sid = _sid(row["sid"], f"{where} sid")
        period_s, period_dt = _instant(row["period_end"], f"{where} period_end")
        avail_s, avail_dt = _instant(row["available_at"], f"{where} available_at")
        if avail_dt < period_dt:
            _invalid(f"{where} available_at")
        profit = _float_value(row["net_profit"], f"{where} net_profit", positive=False)
        key = (sid, period_s, avail_s)
        if key in seen:
            _invalid("reports duplicate key")
        seen.add(key)
        normalized.append({
            "sid": sid, "period_end": period_s, "available_at": avail_s,
            "net_profit": profit,
        })
    normalized.sort(key=lambda item: (item["sid"], item["period_end"], item["available_at"]))
    return normalized


def _normalize_data(data: object) -> DailyData:
    if not isinstance(data, DailyData):
        _invalid("data")
    name, version = data.name, data.version
    if not isinstance(name, str) or not name.strip():
        _invalid("name")
    if not isinstance(version, str) or not version.strip():
        _invalid("version")
    domain, currency = _validate_meta(data.domain, data.currency)
    zone = ZoneInfo(domain["timezone"])
    sessions, grid = _normalize_sessions(data.sessions, zone)
    membership = _normalize_membership(data.membership)
    bars = _normalize_bars(data.bars, grid)
    reports = _normalize_reports(data.reports)
    return DailyData(
        name, version, domain, currency, sessions, membership, bars, reports
    )


def _require_base_meta(base: object) -> tuple[dict[str, str], str]:
    if not isinstance(base, DailyData):
        _invalid("base")
    return _validate_meta(base.domain, base.currency)


def _parse_start(value: object) -> date:
    if value is None:
        return DEFAULT_START
    return date.fromisoformat(value)


def _shift_delay(bars: list[dict], delay_minutes: int) -> list[dict]:
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in bars:
        groups.setdefault((row["sid"], row["bar_end"]), []).append(row)
    shifted: list[dict] = []
    try:
        for (_, bar_end), rows in groups.items():
            parsed = [(row, parse_instant(row["available_at"])) for row in rows]
            old_base = min(dt for _, dt in parsed)
            new_base = parse_instant(bar_end) + timedelta(minutes=delay_minutes)
            delta = new_base - old_base
            for row, available_dt in parsed:
                updated = dict(row)
                updated["available_at"] = format_instant(available_dt + delta)
                shifted.append(updated)
    except (OverflowError, TypeError, ValueError):
        _invalid("delay_minutes")
    return shifted


def _append_synthetic(
    base: DailyData, append_days: int, explicit_delay: int | None = None
) -> DailyData:
    if base.domain.get("market") != "SYN":
        _scope("synthetic append requires SYN")
    if base.domain.get("calendar") != "WEEKDAYS" or base.domain.get("timezone") != "UTC":
        _unsupported("synthetic append sequence")
    symbols = sorted({row["sid"] for row in base.membership})
    if not 1 <= len(symbols) <= 32:
        _unsupported("synthetic append sequence")
    if {row["sid"] for row in base.bars} != set(symbols):
        _unsupported("synthetic append sequence")
    try:
        start_date = date.fromisoformat(base.sessions[0]["bar_end"][:10])
        count = len(base.sessions)
        expected = build_synthetic(
            "check", "1", DEMO_DOMAIN, base.currency, count, symbols, start_date, 0
        )
        extended = build_synthetic(
            "check", "1", DEMO_DOMAIN, base.currency, count + append_days,
            symbols, start_date, 0,
        )
    except (OverflowError, ValueError):
        _unsupported("synthetic append sequence")
    if [dict(row) for row in base.sessions] != expected.sessions:
        _unsupported("synthetic append sequence")
    if [dict(row) for row in base.membership] != expected.membership:
        _unsupported("synthetic append sequence")
    expected_pairs = {
        (row["sid"], row["bar_end"]): row for row in expected.bars
    }
    earliest: dict[tuple[str, str], dict] = {}
    for row in base.bars:
        key = (row["sid"], row["bar_end"])
        current = earliest.get(key)
        if current is None or row["available_at"] < current["available_at"]:
            earliest[key] = row
    if set(earliest) != set(expected_pairs):
        _unsupported("synthetic append sequence")
    for key, row in earliest.items():
        reference = expected_pairs[key]
        for field in (
            "sid", "bar_end", "open_at", "open_available_at", "open", "close",
            "volume", "execution_open", "split_ratio",
        ):
            if row[field] != reference[field]:
                _unsupported("synthetic append sequence")
    if explicit_delay is not None:
        new_delay = timedelta(minutes=explicit_delay)
    else:
        delays = {
            parse_instant(row["available_at"]) - parse_instant(key[1])
            for key, row in earliest.items()
        }
        if len(delays) != 1:
            _unsupported("inconsistent synthetic close delay; set delay_minutes explicitly")
        new_delay = next(iter(delays))
    session_index = {
        row["bar_end"]: index for index, row in enumerate(extended.sessions)
    }
    new_sessions = [dict(row) for row in extended.sessions[count:]]
    new_bars = [
        dict(row) for row in extended.bars
        if session_index[row["bar_end"]] >= count
    ]
    if new_delay:
        try:
            for row in new_bars:
                row["available_at"] = format_instant(
                    parse_instant(row["available_at"]) + new_delay
                )
        except (OverflowError, TypeError, ValueError):
            _invalid("available_at")
    return DailyData(
        base.name, base.version, dict(base.domain), base.currency,
        [dict(row) for row in base.sessions] + new_sessions,
        [dict(row) for row in base.membership],
        [dict(row) for row in base.bars] + new_bars,
        None if base.reports is None else [dict(row) for row in base.reports],
    )


def supports_append(base: DailyData, count: int, delay: int | None = None) -> bool:
    """Check the requested scope locally with the same rules as preview; expose no rows."""
    if not 1 <= count <= 365 or len(base.sessions) + count > 3650:
        return False
    if len(base.bars) + count * len({m["sid"] for m in base.membership}) > 20000:
        return False
    try:
        _append_synthetic(base, count, delay)
    except ValueError:
        return False
    return True


def make_data(
    source: str,
    files: dict[str, str],
    base: DailyData,
    recipe: dict,
    name: str,
    version: str,
) -> DailyData:
    """Build a new DailyData snapshot from a controlled source and recipe."""
    source = require_source(source)
    name, version = validate_name_version(name, version)
    base_domain, base_currency = _require_base_meta(base)
    parsed = validate_recipe(recipe, source)
    if source != "csv":
        if not isinstance(files, Mapping) or len(files):
            _invalid("files")
    elif not isinstance(files, Mapping):
        _invalid("files")

    if source in ("sample", "example"):
        if base_domain["market"] != "SYN":
            _scope("fabricated source prices require SYN")
        days = parsed.get("days", DEFAULT_DAYS)
        symbols = parsed.get("symbols", list(DEFAULT_SYMBOLS))
        start = _parse_start(parsed.get("start"))
        delay = parsed.get("delay_minutes", 0)
        try:
            generated = build_synthetic(
                name, version, dict(DEMO_DOMAIN), DEMO_CURRENCY,
                days, symbols, start, delay,
            )
        except (OverflowError, ValueError):
            _invalid("start")
        if source == "sample":
            return _normalize_data(generated)
        files_generated = serialize_tables(generated)
        rows = parse_csv_inputs(files_generated, None)
        example = DailyData(
            name, version, base_domain, base_currency,
            rows["sessions"], rows["membership"], rows["bars"], None,
        )
        return _normalize_data(example)

    if source == "csv":
        rows = parse_csv_inputs(files, parsed.get("rename"))
        data = DailyData(
            name, version, base_domain, base_currency,
            rows["sessions"], rows["membership"], rows["bars"], rows["reports"],
        )
        normalized = _normalize_data(data)
        if "delay_minutes" in parsed:
            shifted = replace(
                normalized, bars=_shift_delay(normalized.bars, parsed["delay_minutes"])
            )
            normalized = _normalize_data(shifted)
        return normalized

    current = _normalize_data(DailyData(
        name, version, base_domain, base_currency,
        base.sessions, base.membership, base.bars, base.reports,
    ))
    if "append_days" in parsed:
        if len(current.sessions) + parsed["append_days"] > 3650:
            _invalid("append_days")
        current = _append_synthetic(
            current, parsed["append_days"], parsed.get("delay_minutes")
        )
    if "delay_minutes" in parsed:
        current = replace(
            current, bars=_shift_delay(current.bars, parsed["delay_minutes"])
        )
    return _normalize_data(current)


def from_snapshot(prices: Path, reports: Path | None = None) -> DailyData:
    """Reconstruct a DailyData snapshot from verified published releases."""
    if not isinstance(prices, (str, Path)):
        _invalid("prices")
    if reports is not None and not isinstance(reports, (str, Path)):
        _invalid("reports")
    try:
        prices_path = Path(prices)
        doc = describe(prices_path)
        tables = {table["name"]: table for table in doc["tables"]}
        for name in ("sessions", "membership", "bars"):
            if name not in tables:
                _invalid("prices snapshot")
        bars_meta = tables["bars"]
        domain = bars_meta.get("domain")
        columns = {column["name"]: column for column in bars_meta.get("columns", [])}
        unit = ""
        for column_name in ("close", "open", "execution_open"):
            candidate = columns.get(column_name, {}).get("unit")
            if isinstance(candidate, str) and candidate:
                unit = candidate
                break
        if not unit.endswith("/share"):
            _invalid("prices snapshot currency")
        currency = unit[: -len("/share")]
        sessions = read_rows(prices_path, "sessions")
        membership = read_rows(prices_path, "membership")
        bars = read_rows(prices_path, "bars")
        report_rows = None
        if reports is not None:
            reports_path = Path(reports)
            report_doc = describe(reports_path)
            report_tables = {table["name"]: table for table in report_doc["tables"]}
            if "reports" not in report_tables:
                _invalid("reports snapshot")
            report_rows = read_rows(reports_path, "reports")
        data = DailyData(
            doc["name"], doc["version"], domain, currency,
            sessions, membership, bars, report_rows,
        )
        return _normalize_data(data)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        if str(exc).split(":", 1)[0].startswith("PRODUCTION_"):
            raise
        _invalid("snapshot")


def write_inputs(project_root: Path, data: DailyData) -> None:
    """Write deterministic normalized CSV inputs under project_root/data."""
    normalized = _normalize_data(data)
    if not isinstance(project_root, (str, Path)):
        _invalid("project_root")
    root = Path(project_root)
    if root.is_symlink():
        _scope("project root link")
    if root.exists():
        if not root.is_dir():
            _scope("project root")
    else:
        try:
            root.mkdir(parents=True)
        except OSError:
            _scope("project root")
    data_dir = root / "data"
    if data_dir.is_symlink():
        _scope("data directory link")
    if data_dir.exists() and not data_dir.is_dir():
        _scope("data directory")
    payloads = serialize_tables(normalized)
    if data_dir.exists():
        entries = {entry.name for entry in data_dir.iterdir()}
        if entries - set(payloads):
            _scope("unexpected data files")
    else:
        try:
            data_dir.mkdir()
        except OSError:
            _scope("data directory")
    for name in payloads:
        target = data_dir / name
        if target.is_symlink():
            _scope("data file link")
        if target.exists() and not target.is_file():
            _scope("data file")
    for name, text in payloads.items():
        target = data_dir / name
        try:
            with target.open("w", encoding="utf-8", newline="") as stream:
                stream.write(text)
        except OSError:
            _scope("data file")
