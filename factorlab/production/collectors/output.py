"""Validation of script results before transfer and again before publication."""

import math
import re
from datetime import datetime

from .schema import CollectorError, canonical, require

STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?Z)?")
MAX_BYTES = 32 << 20
INVALID = "INVALID_OUTPUT"


def _check_fields(types, row):
    for name, kind in types.items():
        value = row[name]
        if value is None:
            continue
        if kind == "INTEGER":
            require(type(value) is int and -(1 << 63) <= value < (1 << 63), INVALID)
        elif kind == "REAL":
            require(type(value) is int or type(value) is float and math.isfinite(value), INVALID)
            if type(value) is int:
                require(
                    value.bit_length() <= 1024
                    and abs(value) <= ((1 << 53) - 1) << 971
                    and float(value) == value,
                    INVALID,
                )
        else:
            require(
                type(value) is str
                and len(value) <= 4096
                and not re.search(r"[\0\ud800-\udfff]", value)
                and len(value.encode()) <= 4096,
                INVALID,
            )


def validate(spec: dict, rows: list[dict] | tuple[dict, ...], *, stream=None) -> tuple[str | None, str | None]:
    """Encode exact values on the child side. Adapt wide REALs only for local DB binding."""
    return _check(spec, rows, stream, stored=False)


def validate_stored(spec: dict, rows: list[dict]) -> tuple[str | None, str | None]:
    """SQLite REAL affinity can expand a valid integer's JSON representation."""
    return _check(spec, rows, None, stored=True)


def _check(spec, rows, stream, *, stored):
    require(type(rows) in (list, tuple) and len(rows) <= 100_000, INVALID)
    require(rows, INVALID if spec["expected_rows"] is None else "INCOMPLETE_OUTPUT")
    types = {col["name"]: col["type"] for col in spec["columns"]}
    size = 2
    seen = set()
    for row in rows:
        require(
            type(row) is dict and row.keys() == types.keys() and all(type(k) is str for k in row),
            INVALID,
        )
        for name in [*spec["keys"], spec["time_column"]]:
            if name is not None:
                require(
                    row[name] is not None and (type(row[name]) is not str or row[name].strip()),
                    INVALID,
                )
        _check_fields(types, row)
        key = tuple(row[k] for k in spec["keys"])
        require(key not in seen, INVALID)
        seen.add(key)
        if spec["time_column"]:
            stamp = row[spec["time_column"]]
            require(STAMP.fullmatch(stamp), INVALID)
            try:
                datetime.fromisoformat(stamp)
            except ValueError:
                raise CollectorError(INVALID) from None
        if spec["time_column"]:
            require(stamp.endswith("Z") == rows[0][spec["time_column"]].endswith("Z"), INVALID)
        if stored:
            require(all(row[k] is None or type(row[k]) is float
                        for k, kind in types.items() if kind == "REAL"), INVALID)
        else:
            size += len(canonical(row)) + (len(seen) > 1)
            require(size <= MAX_BYTES, INVALID)
    require(spec["expected_rows"] in (None, len(rows)), "INCOMPLETE_OUTPUT")
    if stream is not None:
        stream.write(b"[")
        for i, row in enumerate(rows):
            if i:
                stream.write(b",")
            stream.write(canonical(row))
        stream.write(b"]")
    elif not stored:
        # sqlite3 binds Python integers as int64 even for REAL destinations.
        for row in rows:
            for name, kind in types.items():
                if (
                    kind == "REAL"
                    and type(row[name]) is int
                    and not -(1 << 63) <= row[name] < (1 << 63)
                ):
                    row[name] = float(row[name])
    if spec["time_column"] is None:
        return None, None
    dates = [r[spec["time_column"]] for r in rows]

    def chronological(stamp):
        base, _, fraction = stamp.removesuffix("Z").partition(".")
        return base, fraction.rstrip("0")

    return min(dates, key=chronological), max(dates, key=chronological)
