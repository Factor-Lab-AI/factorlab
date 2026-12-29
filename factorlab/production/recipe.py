"""Load, validate and normalize user L1 production recipes (TOML or dict)."""
from __future__ import annotations

import hashlib
import math
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import ProductionError
from .refresh import RefreshPlan, parse_refresh
from .sources import canonical_json

TYPES = ("text", "int64", "float64", "instant", "blob")
DOMAIN_KEYS = ("market", "id_space", "universe", "calendar", "timezone")
RESERVED_TABLES = frozenset(
    {"input_ref", "root_ref", "source_snapshot", "calibration", "quality_issue"})
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")
_PRODUCT_TOKEN = re.compile(r"^[\w-][\w.\-+]*$", re.UNICODE)
_FREQUENCY = re.compile(r"^(event|[1-9]\d*(s|m|h|d))$")
_MINUTE = re.compile(r"^([1-9]\d*)m$")
_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

STANDARD_COLUMNS = {
    "sid": {"type": "text", "nullable": False, "semantic": "security_id"},
    "issuer_id": {"type": "text", "nullable": False, "semantic": "issuer_id"},
    "bar_end": {"type": "instant", "nullable": False, "semantic": "bar_end"},
    "period_end": {"type": "instant", "nullable": False, "semantic": "period_end"},
    "start": {"type": "instant", "nullable": False, "semantic": "start"},
    "end_excl": {"type": "instant", "nullable": True, "semantic": "end_excl"},
    "available_at": {"type": "instant", "nullable": False, "semantic": "first_usable"},
    "close": {"type": "float64", "nullable": True, "semantic": "close"},
    "open": {"type": "float64", "nullable": True, "semantic": "open"},
    "high": {"type": "float64", "nullable": True, "semantic": "high"},
    "low": {"type": "float64", "nullable": True, "semantic": "low"},
    "volume": {"type": "float64", "nullable": True, "semantic": "volume"},
    "amount": {"type": "float64", "nullable": True, "semantic": "amount"},
    "net_profit": {"type": "float64", "nullable": True, "semantic": "net_profit"},
    "currency": {"type": "text", "nullable": True, "semantic": "currency"},
}

_PRODUCT_KEYS = frozenset({
    "name", "version", "start", "end_excl", "timezone", "calendar", "refresh",
    "revision_lookback_sessions", "quality_policy", "market", "id_space", "universe",
    "domain", "calibration", "capabilities", "retention", "producer",
})
_TABLE_KEYS = frozenset({
    "name", "source", "frequency", "key", "columns", "mapping", "clock", "domain",
    "sessions", "bar_semantics", "units", "role", "grain", "expected_symbols",
    "expected_rows", "expected_sessions", "warmup_days",
})
_COLUMN_KEYS = frozenset({"type", "nullable", "semantic", "unit", "basis", "min", "max"})
_CALIBRATION_KEYS = ("min_valid_rows", "max_quarantine_ratio", "max_missing_ratio")
_DEFAULT_CALIBRATION = {
    "min_valid_rows": 1, "max_quarantine_ratio": 1.0, "max_missing_ratio": 1.0}


@dataclass(frozen=True, slots=True)
class ColumnSpec:
    name: str
    type: str
    nullable: bool
    semantic: str | None = None
    unit: str | None = None
    basis: str | None = None
    min_value: int | float | None = None
    max_value: int | float | None = None


@dataclass(frozen=True, slots=True)
class ClockSpec:
    event: str
    known: str
    rule: str = "source_timestamp"


@dataclass(frozen=True, slots=True)
class TableRecipe:
    name: str
    source: str
    frequency: str
    key: tuple[str, ...]
    columns: tuple[ColumnSpec, ...]
    mapping: dict[str, str]
    clock: ClockSpec
    domain: dict[str, str]
    sessions: tuple[tuple[str, str], ...]
    bar_semantics: str | None
    expected_symbols: tuple[str, ...]
    expected_rows: int | None
    role: str
    grain: str
    units: dict[str, str]
    expected_sessions: tuple[str, ...]
    warmup_days: int

    @property
    def minute_interval(self) -> int | None:
        match = _MINUTE.fullmatch(self.frequency)
        return int(match.group(1)) if match else None


@dataclass(frozen=True, slots=True)
class ProductSpec:
    name: str
    version: str
    start: str
    end_excl: str
    timezone: str
    calendar: str
    refresh: str | None
    refresh_plan: RefreshPlan | None
    revision_lookback_sessions: int | None
    quality_policy: str
    domain: dict[str, str]
    calibration: dict
    capabilities: tuple[str, ...]
    retention: object
    producer: dict[str, str]


@dataclass(frozen=True, slots=True)
class SourceDecl:
    name: str
    priority: int | None
    columns: dict[str, dict]


@dataclass(frozen=True, slots=True)
class Recipe:
    product: ProductSpec
    tables: tuple[TableRecipe, ...]
    sources: dict[str, SourceDecl]
    sha256: str


def _fail(code: str, message: str, **context):
    raise ProductionError(code, message, **context)


def _check_keys(data: Mapping, allowed: frozenset[str], prefix: str):
    for key in data:
        if not isinstance(key, str):
            _fail("INVALID_RECIPE", "recipe keys must be strings", field=prefix or "recipe")
        if key not in allowed:
            _fail("INVALID_RECIPE", "unsupported recipe key",
                  field=f"{prefix}.{key}" if prefix else key)


def _nonempty_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail("INVALID_RECIPE", "expected a non-empty string", field=field)
    return value


def _copy_json(value, field: str):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            _fail("INVALID_RECIPE", "recipe numbers must be finite", field=field)
        return value
    if isinstance(value, (list, tuple)):
        return [_copy_json(item, field) for item in value]
    if isinstance(value, Mapping):
        copied = {}
        for key, item in value.items():
            if not isinstance(key, str):
                _fail("INVALID_RECIPE", "recipe keys must be strings", field=field)
            copied[key] = _copy_json(item, field)
        return copied
    _fail("INVALID_RECIPE", "recipe values must be JSON-compatible", field=field)


def _load_toml(text: str, field: str):
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ProductionError("INVALID_RECIPE", "invalid TOML recipe", field=field) from exc


def load_recipe(recipe: object) -> Recipe:
    """Load a recipe from a dict, TOML text, or path to a TOML file."""
    if isinstance(recipe, Mapping):
        raw = _copy_json(recipe, "recipe")
    elif isinstance(recipe, (str, Path)):
        if isinstance(recipe, str) and ("\n" in recipe or recipe.lstrip().startswith("[")):
            raw = _load_toml(recipe, "recipe")
        else:
            path = Path(recipe)
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise ProductionError(
                    "INVALID_RECIPE", "recipe file cannot be read", field="recipe") from exc
            raw = _load_toml(text, "recipe")
    else:
        _fail("INVALID_RECIPE", "recipe must be a mapping, TOML text or path", field="recipe")
    if not isinstance(raw, Mapping):
        _fail("INVALID_RECIPE", "recipe root must be a mapping", field="recipe")
    try:
        sha256 = hashlib.sha256(canonical_json(raw).encode("utf-8")).hexdigest()
    except (TypeError, ValueError) as exc:
        raise ProductionError(
            "INVALID_RECIPE", "recipe must contain JSON-compatible values",
            field="recipe") from exc
    product, tables, sources = _parse_recipe(raw)
    return Recipe(product=product, tables=tables, sources=sources, sha256=sha256)


def _parse_recipe(raw: Mapping):
    _check_keys(raw, frozenset({"product", "tables", "sources"}), "")
    if "product" not in raw:
        _fail("INVALID_RECIPE", "recipe is missing product", field="product")
    product = _parse_product(raw["product"])
    sources = _parse_sources(raw.get("sources"))
    tables_raw = raw.get("tables")
    if not isinstance(tables_raw, list) or not tables_raw:
        _fail("INVALID_RECIPE", "recipe needs at least one table", field="tables")
    seen_names: set[str] = set()
    shared_units: dict[tuple[str, str], tuple[str, str, str]] = {}
    tables = []
    for index, table_raw in enumerate(tables_raw):
        table = _parse_table(
            table_raw, index, product, sources, shared_units, seen_names)
        tables.append(table)
    return product, tuple(tables), sources


def _parse_sources(raw) -> dict[str, SourceDecl]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        _fail("INVALID_RECIPE", "sources declaration must be a mapping", field="sources")
    parsed: dict[str, SourceDecl] = {}
    for name, decl in raw.items():
        if not isinstance(name, str) or not name.strip():
            _fail("INVALID_RECIPE", "source name must be a non-empty string", field="sources")
        prefix = f"sources.{name}"
        if not isinstance(decl, Mapping):
            _fail("INVALID_RECIPE", "source declaration must be a mapping", field=prefix)
        _check_keys(decl, frozenset({"priority", "units", "columns"}), prefix)
        priority = decl.get("priority")
        if priority is not None and (
                isinstance(priority, bool) or not isinstance(priority, int) or priority < 0):
            _fail("INVALID_RECIPE", "source priority must be a non-negative integer",
                  field=f"{prefix}.priority")
        columns: dict[str, dict] = {}
        units = decl.get("units")
        if units is not None:
            if not isinstance(units, Mapping):
                _fail("INVALID_RECIPE", "source units must be a mapping",
                      field=f"{prefix}.units")
            for field_name, unit in units.items():
                if not isinstance(field_name, str) or not field_name.strip():
                    _fail("INVALID_RECIPE", "source field names must be non-empty",
                          field=f"{prefix}.units")
                if not isinstance(unit, str) or not unit.strip():
                    _fail("INVALID_RECIPE", "source unit must be a non-empty string",
                          field=f"{prefix}.units.{field_name}")
                columns[field_name] = {"unit": unit}
        declared = decl.get("columns")
        if declared is not None:
            if not isinstance(declared, Mapping):
                _fail("INVALID_RECIPE", "source columns must be a mapping",
                      field=f"{prefix}.columns")
            for field_name, spec in declared.items():
                if not isinstance(field_name, str) or not field_name.strip():
                    _fail("INVALID_RECIPE", "source field names must be non-empty",
                          field=f"{prefix}.columns")
                options = {}
                if isinstance(spec, str):
                    options["type"] = spec
                elif isinstance(spec, Mapping):
                    _check_keys(spec, frozenset({"type", "unit"}), f"{prefix}.columns.{field_name}")
                    options = dict(spec)
                else:
                    _fail("INVALID_RECIPE", "source column declaration must be a type or mapping",
                          field=f"{prefix}.columns.{field_name}")
                if "type" in options and options["type"] not in TYPES:
                    _fail("UNSUPPORTED_COLUMN", "unsupported source column type",
                          source=name, field=field_name, type=options["type"])
                if "unit" in options and (
                        not isinstance(options["unit"], str) or not options["unit"].strip()):
                    _fail("INVALID_RECIPE", "source unit must be a non-empty string",
                          field=f"{prefix}.columns.{field_name}.unit")
                existing = columns.setdefault(field_name, {})
                if "unit" in options and "unit" in existing and existing["unit"] != options["unit"]:
                    _fail("UNIT_CONFLICT", "conflicting source column units",
                          source=name, field=field_name,
                          units=sorted({existing["unit"], options["unit"]}))
                existing.update(options)
        parsed[name] = SourceDecl(name=name, priority=priority, columns=columns)
    return parsed


def _parse_product(raw) -> ProductSpec:
    if not isinstance(raw, Mapping):
        _fail("INVALID_RECIPE", "product must be a mapping", field="product")
    _check_keys(raw, _PRODUCT_KEYS, "product")
    for required in ("name", "version", "start", "end_excl", "timezone", "calendar"):
        if required not in raw:
            _fail("INVALID_RECIPE", "product is missing a required field",
                  field=f"product.{required}")
    name = _nonempty_str(raw["name"], "product.name")
    version = _nonempty_str(raw["version"], "product.version")
    for token, field in ((name, "product.name"), (version, "product.version")):
        if not _PRODUCT_TOKEN.fullmatch(token):
            _fail("INVALID_RECIPE", "invalid product name or version token", field=field)
    tz_name = _nonempty_str(raw["timezone"], "product.timezone")
    try:
        ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ProductionError(
            "INVALID_RECIPE", "unknown timezone", field="product.timezone") from exc
    calendar = _nonempty_str(raw["calendar"], "product.calendar")

    direct_domain: dict[str, str] = {}
    for key in ("market", "id_space", "universe"):
        if key in raw:
            direct_domain[key] = _nonempty_str(raw[key], f"product.{key}")
    declared_domain = raw.get("domain")
    if declared_domain is not None:
        if not isinstance(declared_domain, Mapping):
            _fail("INVALID_RECIPE", "product domain must be a mapping", field="product.domain")
        for key, value in declared_domain.items():
            if key not in DOMAIN_KEYS:
                _fail("INVALID_RECIPE", "unsupported domain key", field=f"product.domain.{key}")
            value = _nonempty_str(value, f"product.domain.{key}")
            if key in direct_domain and direct_domain[key] != value:
                _fail("INVALID_RECIPE", "conflicting product domain declaration",
                      field=f"product.domain.{key}")
            direct_domain[key] = value
    if "calendar" in direct_domain and direct_domain["calendar"] != calendar:
        _fail("INVALID_RECIPE", "product.domain.calendar conflicts with product.calendar",
              field="product.domain.calendar")
    if "timezone" in direct_domain and direct_domain["timezone"] != tz_name:
        _fail("INVALID_RECIPE", "product.domain.timezone conflicts with product.timezone",
              field="product.domain.timezone")
    domain = {key: direct_domain[key] for key in DOMAIN_KEYS if key in direct_domain}
    domain["calendar"] = calendar
    domain["timezone"] = tz_name
    domain = {key: domain[key] for key in DOMAIN_KEYS if key in domain}

    start = _parse_boundary(raw["start"], tz_name, "product.start")
    end_excl = _parse_boundary(raw["end_excl"], tz_name, "product.end_excl")
    if datetime.fromisoformat(start.replace("Z", "+00:00")) >= datetime.fromisoformat(
            end_excl.replace("Z", "+00:00")):
        _fail("INVALID_RECIPE", "product.start must be before product.end_excl",
              field="product.start/end_excl")

    refresh = None
    refresh_plan = None
    if "refresh" in raw and raw["refresh"] is not None:
        refresh_plan = parse_refresh(raw["refresh"])
        refresh = refresh_plan.expression

    lookback = raw.get("revision_lookback_sessions")
    if lookback is not None and (
            isinstance(lookback, bool) or not isinstance(lookback, int) or lookback < 0):
        _fail("INVALID_RECIPE", "revision_lookback_sessions must be a non-negative integer",
              field="product.revision_lookback_sessions")

    quality_policy = raw.get("quality_policy", "declared_v1")
    quality_policy = _nonempty_str(quality_policy, "product.quality_policy")

    calibration = dict(_DEFAULT_CALIBRATION)
    if "calibration" in raw:
        declared = raw["calibration"]
        if not isinstance(declared, Mapping):
            _fail("INVALID_RECIPE", "calibration policy must be a mapping",
                  field="product.calibration")
        for key, value in declared.items():
            if key not in _CALIBRATION_KEYS:
                _fail("INVALID_RECIPE", "unsupported calibration option",
                      field=f"product.calibration.{key}")
            if key == "min_valid_rows":
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    _fail("INVALID_RECIPE", "min_valid_rows must be a non-negative integer",
                          field="product.calibration.min_valid_rows")
            else:
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not (
                        0 <= float(value) <= 1):
                    _fail("INVALID_RECIPE", "ratio must be between 0 and 1",
                          field=f"product.calibration.{key}")
                value = float(value)
            calibration[key] = value

    capabilities_raw = raw.get("capabilities", ())
    if not isinstance(capabilities_raw, (list, tuple)) or any(
            not isinstance(item, str) or not item.strip() for item in capabilities_raw):
        _fail("INVALID_RECIPE", "capabilities must be a list of non-empty strings",
              field="product.capabilities")
    capabilities = tuple(capabilities_raw)

    retention = raw.get("retention")
    if retention is not None:
        retention = _copy_json(retention, "product.retention")

    producer_raw = raw.get("producer")
    producer = {"id": "factorlab.production", "version": "1.0"}
    if producer_raw is not None:
        if not isinstance(producer_raw, Mapping):
            _fail("INVALID_RECIPE", "producer must be a mapping", field="product.producer")
        _check_keys(producer_raw, frozenset({"id", "version"}), "product.producer")
        if "id" in producer_raw:
            producer["id"] = _nonempty_str(producer_raw["id"], "product.producer.id")
        if "version" in producer_raw:
            producer["version"] = _nonempty_str(producer_raw["version"], "product.producer.version")

    return ProductSpec(
        name=name, version=version, start=start, end_excl=end_excl,
        timezone=tz_name, calendar=calendar, refresh=refresh, refresh_plan=refresh_plan,
        revision_lookback_sessions=lookback, quality_policy=quality_policy,
        domain=domain, calibration=calibration, capabilities=capabilities,
        retention=retention, producer=producer,
    )


def _parse_boundary(value, tz_name: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail("INVALID_RECIPE", "start/end_excl must be an ISO date or timezone-aware instant",
              field=field)
    text = value.strip()
    try:
        if _DATE_ONLY.fullmatch(text):
            day = date.fromisoformat(text)
            local = datetime.combine(day, time(0, 0), tzinfo=ZoneInfo(tz_name))
            dt = local.astimezone(timezone.utc)
        else:
            dt = datetime.fromisoformat(text)
            if dt.tzinfo is None or dt.utcoffset() is None:
                raise ValueError("timezone required")
            dt = dt.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ProductionError(
            "INVALID_RECIPE", "invalid product time boundary", field=field) from exc
    return dt.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse_table(raw, index, product: ProductSpec, source_decls, shared_units, seen_names):
    prefix = f"tables[{index}]"
    if not isinstance(raw, Mapping):
        _fail("INVALID_RECIPE", "table entry must be a mapping", field=prefix)
    _check_keys(raw, _TABLE_KEYS, prefix)
    if "name" not in raw:
        _fail("INVALID_RECIPE", "table is missing name", field=f"{prefix}.name")
    name = raw["name"]
    if not isinstance(name, str) or not _IDENTIFIER.fullmatch(name):
        _fail("INVALID_RECIPE", "table name must be a SQL-safe identifier", field=f"{prefix}.name")
    if name in RESERVED_TABLES:
        _fail("INVALID_RECIPE", "table name is reserved", field=f"{prefix}.name")
    if name in seen_names:
        _fail("INVALID_RECIPE", "duplicate table name", field=f"{prefix}.name")
    seen_names.add(name)

    for required in ("source", "frequency", "key", "columns"):
        if required not in raw:
            _fail("INVALID_RECIPE", "table is missing a required field",
                  field=f"{prefix}.{required}")
    source = _nonempty_str(raw["source"], f"{prefix}.source")
    frequency = raw["frequency"]
    if not isinstance(frequency, str) or not _FREQUENCY.fullmatch(frequency):
        _fail("INVALID_RECIPE", "unsupported table frequency", field=f"{prefix}.frequency")

    key = _parse_key(raw["key"], name)
    columns, mapping = _parse_columns(
        raw["columns"], raw.get("mapping"), name, prefix, key, source, source_decls)
    specs_by_name = {spec.name: spec for spec in columns}
    for key_col in key:
        if key_col not in specs_by_name:
            _fail("INVALID_KEY", "key references an undeclared column",
                  table=name, column=key_col, fields=list(key))
        if specs_by_name[key_col].nullable:
            _fail("INVALID_KEY", "key columns cannot be nullable",
                  table=name, column=key_col, fields=list(key))

    table_units = _parse_units(raw.get("units"), specs_by_name, name, prefix)
    columns = _resolve_units(
        columns, mapping, table_units, source, source_decls, shared_units, name)
    specs_by_name = {spec.name: spec for spec in columns}

    clock = _parse_clock(raw.get("clock"), specs_by_name, name, key, prefix)
    domain = _parse_domain(raw.get("domain"), product.domain, prefix)

    minute_interval = _MINUTE.fullmatch(frequency)
    sessions: tuple[tuple[str, str], ...] = ()
    bar_semantics = raw.get("bar_semantics")
    if minute_interval:
        if "sessions" not in raw:
            _fail("TIME_SEMANTICS_MISSING", "minute table must declare sessions",
                  table=name, field="sessions", key=list(key))
        sessions = _parse_sessions(raw["sessions"], name)
        if bar_semantics is None:
            _fail("TIME_SEMANTICS_MISSING",
                  "minute table must declare bar_semantics",
                  table=name, field="bar_semantics", key=list(key))
        if bar_semantics not in ("start", "end"):
            _fail("INVALID_RECIPE", "bar_semantics must be start or end",
                  field=f"{prefix}.bar_semantics")
    elif "sessions" in raw or "bar_semantics" in raw:
        _fail("INVALID_RECIPE", "sessions and bar_semantics only apply to minute tables",
              field=f"{prefix}.sessions" if "sessions" in raw else f"{prefix}.bar_semantics")

    expected_symbols = raw.get("expected_symbols", ())
    if not isinstance(expected_symbols, (list, tuple)) or any(
            not isinstance(item, str) or not item.strip() for item in expected_symbols):
        _fail("INVALID_RECIPE", "expected_symbols must be a list of strings",
              field=f"{prefix}.expected_symbols")
    expected_symbols = tuple(expected_symbols)
    expected_rows = raw.get("expected_rows")
    if expected_rows is not None and (
            isinstance(expected_rows, bool) or not isinstance(expected_rows, int)
            or expected_rows < 0):
        _fail("INVALID_RECIPE", "expected_rows must be a non-negative integer",
              field=f"{prefix}.expected_rows")

    warmup_days = raw.get("warmup_days", 0)
    if isinstance(warmup_days, bool) or not isinstance(warmup_days, int) or warmup_days < 0:
        _fail("INVALID_RECIPE", "warmup_days must be a non-negative integer",
              field=f"{prefix}.warmup_days")

    expected_sessions_raw = raw.get("expected_sessions")
    expected_sessions: tuple[str, ...] = ()
    if expected_sessions_raw is not None:
        if not (frequency == "1d" or minute_interval is not None):
            _fail("INVALID_RECIPE", "expected_sessions only applies to daily/minute tables",
                  field=f"{prefix}.expected_sessions")
        if not isinstance(expected_sessions_raw, (list, tuple)) or not expected_sessions_raw:
            _fail("INVALID_RECIPE", "expected_sessions must be a non-empty date list",
                  field=f"{prefix}.expected_sessions")
        parsed_dates: list[date] = []
        for item in expected_sessions_raw:
            if not isinstance(item, str) or not _DATE_ONLY.fullmatch(item):
                _fail("INVALID_RECIPE", "expected_sessions entries must be YYYY-MM-DD",
                      field=f"{prefix}.expected_sessions")
            try:
                parsed_dates.append(date.fromisoformat(item))
            except ValueError as exc:
                raise ProductionError(
                    "INVALID_RECIPE", "invalid expected_sessions date",
                    field=f"{prefix}.expected_sessions") from exc
        if len(set(parsed_dates)) != len(parsed_dates):
            _fail("INVALID_RECIPE", "expected_sessions must be unique",
                  field=f"{prefix}.expected_sessions")
        tz = ZoneInfo(domain["timezone"])
        start_local = datetime.fromisoformat(
            product.start.replace("Z", "+00:00")).astimezone(tz)
        end_local_dt = datetime.fromisoformat(
            product.end_excl.replace("Z", "+00:00")).astimezone(tz)
        start_date = start_local.date()
        if (end_local_dt.hour, end_local_dt.minute, end_local_dt.second,
                end_local_dt.microsecond) == (0, 0, 0, 0):
            end_date_excl = end_local_dt.date()
        else:
            end_date_excl = end_local_dt.date() + timedelta(days=1)
        for parsed_day in parsed_dates:
            if not start_date <= parsed_day < end_date_excl:
                _fail("INVALID_RECIPE", "expected_sessions date is outside product window",
                      table=name, date=parsed_day.isoformat(),
                      field=f"{prefix}.expected_sessions")
        expected_sessions = tuple(sorted(day.isoformat() for day in parsed_dates))

    role = raw.get("role", "")
    if not isinstance(role, str):
        _fail("INVALID_RECIPE", "role must be a string", field=f"{prefix}.role")
    grain = raw.get("grain", "security_time")
    grain = _nonempty_str(grain, f"{prefix}.grain")

    return TableRecipe(
        name=name, source=source, frequency=frequency, key=key, columns=columns,
        mapping=mapping, clock=clock, domain=domain, sessions=sessions,
        bar_semantics=bar_semantics, expected_symbols=expected_symbols,
        expected_rows=expected_rows, role=role, grain=grain, units=table_units,
        expected_sessions=expected_sessions, warmup_days=warmup_days,
    )


def _parse_key(raw_key, table_name: str) -> tuple[str, ...]:
    if not isinstance(raw_key, (list, tuple)) or not raw_key or any(
            not isinstance(item, str) or not item.strip() for item in raw_key):
        _fail("INVALID_KEY", "key must be a non-empty list of column names",
              table=table_name, fields=raw_key if isinstance(raw_key, (list, tuple)) else [])
    if len(set(raw_key)) != len(raw_key):
        _fail("INVALID_KEY", "key columns must be unique",
              table=table_name, fields=list(raw_key))
    return tuple(raw_key)


def _parse_columns(raw_columns, raw_mapping, table_name: str, prefix: str,
                   key: tuple[str, ...], source: str, source_decls):
    specs: list[ColumnSpec] = []
    if isinstance(raw_columns, Mapping):
        if not raw_columns:
            _fail("INVALID_RECIPE", "columns must not be empty", field=f"{prefix}.columns")
        for col, raw_spec in raw_columns.items():
            if not isinstance(col, str) or not _IDENTIFIER.fullmatch(col):
                _fail("INVALID_RECIPE", "column name must be a SQL-safe identifier",
                      field=f"{prefix}.columns")
            if isinstance(raw_spec, str):
                if raw_spec not in TYPES:
                    _fail("UNSUPPORTED_COLUMN", "unsupported column type",
                          table=table_name, column=col, type=raw_spec)
                specs.append(ColumnSpec(
                    name=col, type=raw_spec, nullable=col not in key))
            elif isinstance(raw_spec, Mapping):
                _check_keys(raw_spec, _COLUMN_KEYS, f"{prefix}.columns.{col}")
                if "type" not in raw_spec:
                    _fail("UNSUPPORTED_COLUMN", "column spec must declare a type",
                          table=table_name, column=col, reason="missing_type")
                col_type = raw_spec["type"]
                if not isinstance(col_type, str) or col_type not in TYPES:
                    _fail("UNSUPPORTED_COLUMN", "unsupported column type",
                          table=table_name, column=col, type=col_type)
                nullable = raw_spec.get("nullable", col not in key)
                if not isinstance(nullable, bool):
                    _fail("INVALID_RECIPE", "nullable must be a boolean",
                          field=f"{prefix}.columns.{col}.nullable")
                extras = {}
                for option in ("semantic", "unit", "basis"):
                    if option in raw_spec:
                        extras[option] = _nonempty_str(
                            raw_spec[option], f"{prefix}.columns.{col}.{option}")
                min_value = raw_spec.get("min")
                max_value = raw_spec.get("max")
                if min_value is not None or max_value is not None:
                    if col_type not in ("int64", "float64"):
                        _fail("INVALID_RECIPE", "min/max only apply to numeric columns",
                              table=table_name, column=col, field=f"{prefix}.columns.{col}.min")
                    for bound_name, bound in (("min", min_value), ("max", max_value)):
                        if bound is not None and (
                                isinstance(bound, bool) or not isinstance(bound, (int, float))
                                or not math.isfinite(float(bound))):
                            _fail("INVALID_RECIPE", "range bounds must be finite numbers",
                                  table=table_name, column=col,
                                  field=f"{prefix}.columns.{col}.{bound_name}")
                    if col_type == "int64" and any(
                            bound is not None and not float(bound).is_integer()
                            for bound in (min_value, max_value)):
                        _fail("INVALID_RECIPE", "int64 bounds must be integral",
                              table=table_name, column=col, field=f"{prefix}.columns.{col}.min")
                    if (min_value is not None and max_value is not None
                            and min_value > max_value):
                        _fail("INVALID_RECIPE", "min must not exceed max",
                              table=table_name, column=col, field=f"{prefix}.columns.{col}.min")
                specs.append(ColumnSpec(
                    name=col, type=col_type, nullable=nullable,
                    semantic=extras.get("semantic"), unit=extras.get("unit"),
                    basis=extras.get("basis"), min_value=min_value, max_value=max_value,
                ))
            else:
                _fail("INVALID_RECIPE", "column spec must be a type or mapping",
                      field=f"{prefix}.columns.{col}")
    elif isinstance(raw_columns, (list, tuple)):
        if not raw_columns:
            _fail("INVALID_RECIPE", "columns must not be empty", field=f"{prefix}.columns")
        if any(not isinstance(col, str) for col in raw_columns):
            _fail("INVALID_RECIPE", "column names must be strings", field=f"{prefix}.columns")
        if len(set(raw_columns)) != len(raw_columns):
            _fail("INVALID_RECIPE", "duplicate column names", field=f"{prefix}.columns")
        for col in raw_columns:
            if not _IDENTIFIER.fullmatch(col):
                _fail("INVALID_RECIPE", "column name must be a SQL-safe identifier",
                      field=f"{prefix}.columns")
            standard = STANDARD_COLUMNS.get(col)
            if standard is None:
                _fail("UNSUPPORTED_COLUMN", "unknown standard column has no declared type",
                      table=table_name, column=col)
            specs.append(ColumnSpec(
                name=col, type=standard["type"],
                nullable=standard["nullable"] if col in standard else col not in key,
                semantic=standard.get("semantic"),
            ))
    else:
        _fail("INVALID_RECIPE", "columns must be a list or mapping", field=f"{prefix}.columns")

    column_names = {spec.name for spec in specs}
    mapping: dict[str, str] = {}
    if raw_mapping is not None:
        if not isinstance(raw_mapping, Mapping):
            _fail("INVALID_RECIPE", "mapping must be a mapping", field=f"{prefix}.mapping")
        for target, field_name in raw_mapping.items():
            if target not in column_names:
                _fail("UNSUPPORTED_COLUMN", "mapping targets an undeclared column",
                      table=table_name, column=target)
            if not isinstance(field_name, str) or not field_name.strip():
                _fail("INVALID_RECIPE", "mapped source field must be a non-empty string",
                      table=table_name, column=target, field=f"{prefix}.mapping.{target}")
            mapping[target] = field_name
    return tuple(specs), mapping


def _parse_units(raw_units, specs_by_name, table_name: str, prefix: str) -> dict[str, str]:
    if raw_units is None:
        return {}
    if not isinstance(raw_units, Mapping):
        _fail("INVALID_RECIPE", "units must be a mapping", field=f"{prefix}.units")
    units: dict[str, str] = {}
    for col, unit in raw_units.items():
        if col not in specs_by_name:
            _fail("UNSUPPORTED_COLUMN", "units reference an undeclared column",
                  table=table_name, column=col)
        units[col] = _nonempty_str(unit, f"{prefix}.units.{col}")
    return units


def _resolve_units(columns, mapping, table_units, source, source_decls,
                   shared_units, table_name):
    decl = source_decls.get(source)
    resolved: list[ColumnSpec] = []
    for spec in columns:
        source_field = mapping.get(spec.name, spec.name)
        declared = decl.columns.get(source_field, {}) if decl else {}
        candidates = []
        for unit in (spec.unit, table_units.get(spec.name), declared.get("unit")):
            if unit is not None:
                candidates.append(unit)
        shared_key = (source, source_field)
        if shared_key in shared_units:
            shared_unit, _, _ = shared_units[shared_key]
            candidates.append(shared_unit)
        distinct = sorted(set(candidates))
        if len(distinct) > 1:
            _fail("UNIT_CONFLICT", "conflicting units for one column",
                  table=table_name, column=spec.name, field=source_field,
                  source=source, units=distinct)
        unit = distinct[0] if distinct else None
        if unit is not None:
            shared_units.setdefault(shared_key, (unit, table_name, spec.name))
        resolved.append(replace(spec, unit=unit))
    return tuple(resolved)


def _parse_clock(raw_clock, specs_by_name, table_name: str, key: tuple[str, ...],
                 prefix: str) -> ClockSpec:
    if raw_clock is not None:
        if not isinstance(raw_clock, Mapping):
            _fail("INVALID_RECIPE", "clock must be a mapping", field=f"{prefix}.clock")
        _check_keys(raw_clock, frozenset({"event", "known", "rule"}), f"{prefix}.clock")
        event = raw_clock.get("event")
        known = raw_clock.get("known")
        if not isinstance(event, str) or not event.strip():
            _fail("TIME_SEMANTICS_MISSING", "clock must name an event column",
                  table=table_name, field="event", key=list(key))
        if not isinstance(known, str) or not known.strip():
            _fail("TIME_SEMANTICS_MISSING", "clock must name a known column",
                  table=table_name, field="known", key=list(key))
        rule = raw_clock.get("rule", "source_timestamp")
        rule = _nonempty_str(rule, f"{prefix}.clock.rule")
    else:
        event = next(
            (name for name in ("bar_end", "period_end", "start") if name in specs_by_name),
            None)
        if event is None:
            _fail("TIME_SEMANTICS_MISSING", "table has no identifiable event time column",
                  table=table_name, field="event", key=list(key))
        known = "available_at" if "available_at" in specs_by_name else None
        if known is None:
            _fail("TIME_SEMANTICS_MISSING", "table has no identifiable known time column",
                  table=table_name, field="known", key=list(key))
        rule = "source_timestamp"
    for role, column in (("event", event), ("known", known)):
        spec = specs_by_name.get(column)
        if spec is None or spec.type != "instant":
            _fail("TIME_SEMANTICS_MISSING",
                  "clock column must exist with instant type",
                  table=table_name, field=column, role=role, key=list(key))
    return ClockSpec(event=event, known=known, rule=rule)


def _parse_domain(raw_domain, product_domain, prefix: str) -> dict[str, str]:
    domain = dict(product_domain)
    if raw_domain is None:
        return domain
    if not isinstance(raw_domain, Mapping):
        _fail("INVALID_RECIPE", "table domain must be a mapping", field=f"{prefix}.domain")
    for key, value in raw_domain.items():
        if key not in DOMAIN_KEYS:
            _fail("INVALID_RECIPE", "unsupported domain key", field=f"{prefix}.domain.{key}")
        domain[key] = _nonempty_str(value, f"{prefix}.domain.{key}")
    if "timezone" in raw_domain:
        try:
            ZoneInfo(domain["timezone"])
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ProductionError(
                "INVALID_RECIPE", "unknown timezone", field=f"{prefix}.domain.timezone") from exc
    return domain


def _parse_sessions(raw_sessions, table_name: str):
    from .minute_grid import parse_sessions
    try:
        parsed = parse_sessions(raw_sessions)
    except (TypeError, ValueError) as exc:
        raise ProductionError(
            "INVALID_RECIPE", f"invalid minute sessions: {exc}",
            table=table_name, field="sessions") from exc
    return tuple(
        (f"{start // 60:02d}:{start % 60:02d}", f"{end // 60:02d}:{end % 60:02d}")
        for start, end in parsed
    )
