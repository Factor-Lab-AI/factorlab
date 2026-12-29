"""Read memory or local CSV sources into immutable content-addressed snapshots."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .errors import ProductionError


@dataclass(frozen=True, slots=True)
class SourceSnapshot:
    """A normalized read-only view of one named runtime source."""

    name: str
    adapter: str
    fields: tuple[str, ...]
    rows: tuple[dict, ...]
    sha256: str

    @property
    def row_count(self) -> int:
        return len(self.rows)


def _json_value(value):
    if isinstance(value, float) and not math.isfinite(value):
        if math.isnan(value):
            tag = "nan"
        elif value > 0:
            tag = "inf"
        else:
            tag = "-inf"
        return {"__nonfinite__": tag}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"__bytes__": bytes(value).hex()}
    return value


def canonical_json(value) -> str:
    """Serialize deterministic JSON without non-finite numbers."""
    return json.dumps(
        _json_value(value), ensure_ascii=False, allow_nan=False,
        sort_keys=True, separators=(",", ":"),
    )


def _blank_to_none(value):
    if isinstance(value, str) and value == "":
        return None
    return value


def _validate_cell(value, *, source: str, row_index: int, field: str):
    if value is None or isinstance(value, (str, bool, int, float, bytes, bytearray, memoryview)):
        return _blank_to_none(bytes(value) if isinstance(value, memoryview) else value)
    raise ProductionError(
        "SOURCE_ERROR", "source cell must be a scalar value",
        source=source, row_index=row_index, field=field,
    )


def _read_csv(name: str, path: Path) -> SourceSnapshot:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ProductionError(
            "SOURCE_ERROR", "cannot read CSV source", source=name, adapter="csv") from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ProductionError(
            "SOURCE_ERROR", "CSV source is not valid UTF-8", source=name, adapter="csv") from exc
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        header = reader.fieldnames
        if not header or any(not isinstance(h, str) or not h.strip() for h in header):
            raise ProductionError(
                "INVALID_CSV", "CSV source needs a non-empty header",
                source=name, adapter="csv",
            )
        if len(set(header)) != len(header):
            raise ProductionError(
                "INVALID_CSV", "CSV header contains duplicate columns",
                source=name, adapter="csv",
            )
        rows = []
        for index, row in enumerate(reader):
            if None in row or any(v is None for v in row.values()):
                raise ProductionError(
                    "INVALID_CSV", "CSV row has missing or extra cells",
                    source=name, adapter="csv", row_index=index,
                )
            rows.append({
                field: _blank_to_none(row[field]) for field in header
            })
    except csv.Error as exc:
        raise ProductionError(
            "INVALID_CSV", "malformed CSV source", source=name, adapter="csv") from exc
    return _snapshot(name, "csv", tuple(header), tuple(rows))


def _read_memory(name: str, value) -> SourceSnapshot:
    if isinstance(value, (str, bytes, bytearray, Mapping)) or not hasattr(value, "__iter__"):
        raise ProductionError(
            "SOURCE_ERROR", "memory source must be a sequence of row mappings",
            source=name, adapter="memory",
        )
    fields: list[str] = []
    seen: set[str] = set()
    rows: list[dict] = []
    try:
        iterator = iter(value)
    except TypeError as exc:
        raise ProductionError(
            "SOURCE_ERROR", "memory source must be a sequence of row mappings",
            source=name, adapter="memory") from exc
    for index, row in enumerate(iterator):
        if not isinstance(row, Mapping):
            raise ProductionError(
                "SOURCE_ERROR", "memory source row must be a mapping",
                source=name, adapter="memory", row_index=index,
            )
        copied: dict = {}
        for field, cell in row.items():
            if not isinstance(field, str) or not field.strip():
                raise ProductionError(
                    "SOURCE_ERROR", "source field names must be non-empty strings",
                    source=name, adapter="memory", row_index=index,
                )
            if field not in seen:
                seen.add(field)
                fields.append(field)
            copied[field] = _validate_cell(
                cell, source=name, row_index=index, field=field)
        rows.append(copied)
    return _snapshot(name, "memory", tuple(fields), tuple(rows))


def _snapshot(name: str, adapter: str, fields: tuple[str, ...], rows: tuple[dict, ...]) -> SourceSnapshot:
    normalized_rows = []
    for row in rows:
        normalized_rows.append({k: _json_value(v) for k, v in row.items()})
    normalized_rows.sort(key=canonical_json)
    payload = {"fields": sorted(fields), "rows": normalized_rows}
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    return SourceSnapshot(
        name=name, adapter=adapter, fields=fields, rows=rows, sha256=digest)


def read_source(name: str, value) -> SourceSnapshot:
    """Read one runtime source value (memory rows or local CSV path)."""
    if not isinstance(name, str) or not name.strip():
        raise ProductionError(
            "SOURCE_ERROR", "source name must be a non-empty string", source=str(name))
    if isinstance(value, (str, os.PathLike)):
        path = Path(value)
        if not path.is_file():
            raise ProductionError(
                "SOURCE_ERROR", "CSV source file does not exist",
                source=name, adapter="csv",
            )
        return _read_csv(name, path)
    return _read_memory(name, value)


def combined_source_sha256(snapshots: Mapping[str, SourceSnapshot]) -> str:
    """Return the stable combined digest over named source snapshots."""
    payload = {name: snapshot.sha256 for name, snapshot in snapshots.items()}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
