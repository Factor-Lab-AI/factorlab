"""Strict parsing of L1 authoring CSV inputs."""
from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Mapping

from factorlab.io.causal import format_instant, parse_instant

REQUIRED_FILES = ("sessions.csv", "membership.csv", "bars.csv")
OPTIONAL_FILES = ("reports.csv",)
ALLOWED_FILES = REQUIRED_FILES + OPTIONAL_FILES
COLUMNS = {
    "sessions": ("open_at", "bar_end", "available_at"),
    "membership": ("sid", "start", "end_excl", "available_at"),
    "bars": (
        "sid", "bar_end", "available_at", "open_at", "open_available_at",
        "open", "close", "volume", "execution_open", "split_ratio",
    ),
    "reports": ("sid", "period_end", "available_at", "net_profit"),
}

_INSTANT_COLUMNS = frozenset(
    {
        "open_at", "bar_end", "available_at", "open_available_at",
        "start", "end_excl", "period_end",
    }
)
_ALL_COLUMNS = frozenset(
    column for columns in COLUMNS.values() for column in columns
)
_UINT_PATTERN = re.compile(r"[0-9]+")
_FLOAT_PATTERN = re.compile(
    r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
)
_MAX_VOLUME = 2**63


def _invalid(
    file_name: str | None = None,
    line: int | None = None,
    column: str | None = None,
) -> ValueError:
    message = "PRODUCTION_INPUT_INVALID"
    if file_name is not None:
        message += f": {file_name}"
    if line is not None:
        message += f" line {line}"
    if column is not None:
        message += f" column {column}"
    return ValueError(message)


def _parse_sid(value: str, file_name: str, line: int) -> str:
    if not value or value.isspace():
        raise _invalid(file_name, line, "sid")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise _invalid(file_name, line, "sid")
    return value


def _parse_instant(
    value: str,
    file_name: str,
    line: int,
    column: str,
    *,
    allow_empty: bool = False,
) -> str | None:
    if value == "":
        if allow_empty:
            return None
        raise _invalid(file_name, line, column)
    try:
        return format_instant(parse_instant(value))
    except (OverflowError, TypeError, ValueError):
        raise _invalid(file_name, line, column) from None


def _parse_volume(value: str, file_name: str, line: int) -> int:
    if _UINT_PATTERN.fullmatch(value) is None:
        raise _invalid(file_name, line, "volume")
    digits = value.lstrip("0")
    if len(digits) > 19:
        raise _invalid(file_name, line, "volume")
    number = int(digits or "0")
    if number >= _MAX_VOLUME:
        raise _invalid(file_name, line, "volume")
    return number


def _parse_float(
    value: str,
    file_name: str,
    line: int,
    column: str,
    *,
    allow_empty: bool = False,
    positive: bool = False,
) -> float | None:
    if value == "":
        if allow_empty:
            return None
        raise _invalid(file_name, line, column)
    if _FLOAT_PATTERN.fullmatch(value) is None:
        raise _invalid(file_name, line, column)
    number = float(value)
    if not math.isfinite(number):
        raise _invalid(file_name, line, column)
    if positive and number <= 0.0:
        raise _invalid(file_name, line, column)
    return number


def _convert_cell(
    column: str, value: str, file_name: str, line: int
) -> str | int | float | None:
    if column == "sid":
        return _parse_sid(value, file_name, line)
    if column in _INSTANT_COLUMNS:
        return _parse_instant(
            value, file_name, line, column, allow_empty=column == "end_excl"
        )
    if column == "volume":
        return _parse_volume(value, file_name, line)
    if column == "net_profit":
        return _parse_float(value, file_name, line, column)
    return _parse_float(
        value,
        file_name,
        line,
        column,
        allow_empty=column == "close",
        positive=True,
    )


def _validate_rename(rename: Mapping[str, str] | None) -> dict[str, str]:
    if rename is None:
        return {}
    if not isinstance(rename, Mapping):
        raise _invalid()
    validated: dict[str, str] = {}
    for source, target in rename.items():
        if not isinstance(source, str) or not isinstance(target, str):
            raise _invalid()
        if source == "" or target == "":
            raise _invalid()
        if target not in _ALL_COLUMNS:
            raise _invalid()
        validated[source] = target
    return validated


def _check_quotes(text: str, file_name: str) -> None:
    in_quotes = False
    field_start = True
    line = 1
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if in_quotes:
            if char == '"':
                if index + 1 < length and text[index + 1] == '"':
                    index += 2
                    continue
                in_quotes = False
                field_start = False
            elif char == "\n":
                line += 1
            index += 1
            continue
        if char == '"':
            if not field_start:
                raise _invalid(file_name, line)
            in_quotes = True
            field_start = False
        elif char == ",":
            field_start = True
        elif char in "\r\n":
            field_start = True
            if char == "\n":
                line += 1
        else:
            field_start = False
        index += 1


def _read_table(
    table: str, text: str
) -> tuple[list[str], list[tuple[int, list[str]]]]:
    file_name = f"{table}.csv"
    if text.startswith("\ufeff"):
        text = text[1:]
    if not text.strip():
        raise _invalid(file_name, 1)
    _check_quotes(text, file_name)
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = next(reader)
    except csv.Error:
        raise _invalid(file_name, 1) from None
    rows: list[tuple[int, list[str]]] = []
    while True:
        start_line = reader.line_num + 1
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error:
            raise _invalid(file_name, start_line) from None
        if len(row) != len(header):
            raise _invalid(file_name, start_line)
        rows.append((start_line, row))
    if not rows:
        raise _invalid(file_name, 1)
    return header, rows


def _map_header(
    table: str,
    header: list[str],
    rename_map: Mapping[str, str],
    file_name: str,
) -> list[str]:
    mapped = [rename_map.get(cell, cell) for cell in header]
    if len(set(mapped)) != len(mapped) or set(mapped) != set(COLUMNS[table]):
        raise _invalid(file_name, 1)
    return mapped


def _convert_rows(
    table: str,
    mapped: list[str],
    rows: list[tuple[int, list[str]]],
    file_name: str,
) -> list[dict]:
    converted_rows: list[dict] = []
    for line, row in rows:
        converted: dict = {}
        for column, cell in zip(mapped, row):
            converted[column] = _convert_cell(column, cell, file_name, line)
        converted_rows.append(
            {column: converted[column] for column in COLUMNS[table]}
        )
    return converted_rows


def parse_csv_inputs(
    files: Mapping[str, str], rename: Mapping[str, str] | None = None
) -> dict[str, list[dict] | None]:
    """Parse CSV text inputs into typed rows grouped by table."""
    if not isinstance(files, Mapping):
        raise _invalid()
    for name in files:
        if not isinstance(name, str) or name not in ALLOWED_FILES:
            raise _invalid()
    for _name, text in files.items():
        if not isinstance(text, str) or "\x00" in text:
            raise _invalid()
    for name in REQUIRED_FILES:
        if name not in files:
            raise ValueError("PRODUCTION_FILES_REQUIRED")
    rename_map = _validate_rename(rename)

    raw: dict[str, tuple[list[str], list[tuple[int, list[str]]]]] = {}
    for file_name in ALLOWED_FILES:
        if file_name in files:
            table = file_name[:-4]
            raw[table] = _read_table(table, files[file_name])

    header_cells: set[str] = set()
    for header, _rows in raw.values():
        header_cells.update(header)
    for source in rename_map:
        if source not in header_cells:
            raise _invalid()

    result: dict[str, list[dict] | None] = {
        "sessions": [],
        "membership": [],
        "bars": [],
        "reports": None,
    }
    for table in ("sessions", "membership", "bars", "reports"):
        if table not in raw:
            continue
        file_name = f"{table}.csv"
        header, rows = raw[table]
        mapped = _map_header(table, header, rename_map, file_name)
        result[table] = _convert_rows(table, mapped, rows, file_name)
    return result
