"""Versioned two-file SQLite releases. Public reads never consult a mutable head."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import struct
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

PROTOCOL = "factorlab.artifact/1"
DB = "artifact.sqlite"
MANIFEST = "manifest.json"
SQL_TYPES = {
    "text": "TEXT",
    "instant": "TEXT",
    "int64": "INTEGER",
    "float64": "REAL",
    "blob": "BLOB",
}


class ArtifactError(ValueError):
    """A release is inconsistent or an input does not meet the declared contract."""


@dataclass(frozen=True, slots=True)
class Table:
    columns: Mapping[str, str | dict]
    key: Sequence[str]
    rows: Iterable[Mapping]
    role: str = ""
    grain: str = "security_time"
    domain: dict | None = None
    frequency: str = "1d"
    clock: dict | None = None
    coverage: dict | None = None


def _json(value):
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def _sha(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _id(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
        raise ArtifactError("INVALID_IDENTIFIER")
    return f'"{name}"'


def _columns(names):
    return ",".join(map(_id, names))


def _instant(value):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            raise ArtifactError("TIMEZONE_REQUIRED")
        return dt.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError) as exc:
        raise ArtifactError("INVALID_INSTANT") from exc


def _normalize(value, kind):
    """Apply identical conversions before either SQLite binding or PK comparison."""
    if value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        raise ArtifactError("NON_FINITE")
    try:
        if kind == "instant":
            return _instant(value)
        if kind == "int64":
            integer = int(value)
            if (isinstance(value, float) and integer != value) or not -(2**63) <= integer < 2**63:
                raise ArtifactError("INVALID_INTEGER")
            return integer
        if kind == "float64":
            number = float(value)
            if not math.isfinite(number):
                raise ArtifactError("NON_FINITE")
            return number
        if kind == "text" and isinstance(value, (str, int, float)):
            return str(value)
        if kind == "blob" and isinstance(value, (bytes, bytearray, memoryview)):
            return bytes(value)
    except (ValueError, OverflowError, TypeError) as exc:
        raise ArtifactError("INVALID_VALUE") from exc
    raise ArtifactError("INVALID_VALUE")


def _values(table, columns):
    for row in table.rows:
        if set(row) != set(table.columns):
            raise ArtifactError("COLUMN_MISMATCH")
        yield [_normalize(row[c["name"]], c["type"]) for c in columns]


def _schema(name, table):
    if (
        not table.key
        or len(set(table.key)) != len(table.key)
        or not set(table.key) <= set(table.columns)
    ):
        raise ArtifactError("INVALID_KEY")
    columns = []
    for field, spec in table.columns.items():
        info = {"type": spec} if isinstance(spec, str) else dict(spec)
        info["name"] = field
        info.setdefault("nullable", field not in table.key)
        columns.append(info)
        if field in table.key:
            info["nullable"] = False
    if table.clock and any(table.clock.get(k) not in table.columns for k in ("event", "known")):
        raise ArtifactError("INVALID_CLOCK")
    return {
        "name": name,
        "key": list(table.key),
        "columns": columns,
        "domain": table.domain or {},
        "clock": table.clock,
        "frequency": table.frequency,
        "grain": table.grain,
        "role": table.role or name,
    }


def _table(db, name, table):
    meta = _schema(name, table)
    fields = [
        _id(col["name"]) + " " + SQL_TYPES[col["type"]] + ("" if col["nullable"] else " NOT NULL")
        for col in meta["columns"]
    ]
    key = _columns(table.key)
    db.execute(
        f"CREATE TABLE {_id(name)} ({','.join(fields)}, PRIMARY KEY ({key})) STRICT, WITHOUT ROWID"
    )
    marks = ",".join("?" for _ in fields)
    db.executemany(f"INSERT INTO {_id(name)} VALUES ({marks})", _values(table, meta["columns"]))
    return _measure(db, meta, table.coverage)


def _measure(db, meta, coverage):
    """Hash semantics + typed ordered rows + coverage. Runtime stats stay in producer."""
    name, key = meta["name"], _columns(meta["key"])
    digest = hashlib.sha256(_json(meta).encode())
    count = 0
    for row in db.execute(f"SELECT * FROM {_id(name)} ORDER BY {key}"):
        count += 1
        for v in row:
            if v is None:
                digest.update(b"N")
            elif isinstance(v, int):
                digest.update(b"I" + struct.pack(">q", v))
            elif isinstance(v, float):
                digest.update(b"F" + struct.pack(">d", v or 0.0))
            else:
                raw = v.encode() if isinstance(v, str) else v
                digest.update(b"B" + struct.pack(">Q", len(raw)) + raw)
    if meta["clock"]:
        field = _id(meta["clock"]["event"])
        first, last = db.execute(f"SELECT min({field}), max({field}) FROM {_id(name)}").fetchone()
        if (
            last
            and next(c["type"] for c in meta["columns"] if c["name"] == meta["clock"]["event"])
            == "instant"
        ):
            upper = datetime.fromisoformat(last) + timedelta(microseconds=1)
            meta["range"] = {"start": first, "end_excl": _instant(upper.isoformat())}
    meta["coverage"] = dict(coverage or {}, rows=count)
    digest.update(_json(meta["coverage"]).encode())
    meta["content_sha256"] = digest.hexdigest()
    return meta


def _roots(inputs):
    roots = {}
    seen = set()
    for ref in inputs:
        if not isinstance(ref, Mapping) or not {
            "alias",
            "name",
            "kind",
            "version",
            "release_sha256",
            "content_sha256",
            "tables",
            "projection",
            "scope",
            "transform_sha256",
        }.issubset(ref):
            raise ArtifactError("INVALID_REFERENCE")
        if ref["alias"] in seen:
            raise ArtifactError("DUPLICATE_ALIAS")
        seen.add(ref["alias"])
        ancestors = ref.get("roots", [])
        for source in [ref, *ancestors]:
            if (
                not isinstance(source, Mapping)
                or not {"kind", "name", "version"}.issubset(source)
                or any(
                    not re.fullmatch("[0-9a-f]{64}", str(source.get(k, "")))
                    for k in ("release_sha256", "content_sha256")
                )
            ):
                raise ArtifactError("INVALID_REFERENCE")
        for src in ancestors or [ref]:
            key = (src["kind"], src["name"])
            if key in roots and roots[key]["release_sha256"] != src["release_sha256"]:
                raise ArtifactError(f"ROOT_CONFLICT: {key}")
            if key not in roots:
                roots[key] = {
                    k: src[k]
                    for k in ("kind", "name", "version", "release_sha256", "content_sha256")
                }
                roots[key]["paths"] = []
            edge = {k: v for k, v in ref.items() if k != "roots"}
            # Each path is ordered from this consumer toward the common root.
            for trail in src.get("paths", [[]]):
                roots[key]["paths"].append([edge, *trail])
    return list(roots.values())


def _validate(name, version, kind, tables, quality):
    if kind not in ("dataset", "factor", "model", "strategy", "simulation"):
        raise ArtifactError("INVALID_KIND")
    for token in (name, version):
        if not re.fullmatch(r"[\w-][\w.\-+]*", token):
            raise ArtifactError("INVALID_DESTINATION")
    if not tables or set(tables) & {"input_ref", "root_ref"}:
        raise ArtifactError("INVALID_TABLE")
    if str(quality["status"]).lower() not in ("pass", "ok", "warning", "warn"):
        raise ArtifactError("QUALITY_FAILED")


def _build(path, tables, inputs, roots):
    with closing(sqlite3.connect(path)) as db, db:
        for table, records in (("input_ref", inputs), ("root_ref", roots)):
            db.execute(
                f"CREATE TABLE {table}(release_sha256 TEXT NOT NULL, metadata TEXT NOT NULL)"
            )
            db.executemany(
                f"INSERT INTO {table} VALUES (?,?)",
                [(r["release_sha256"], _json(r)) for r in records],
            )
        info = [_table(db, n, tables[n]) for n in sorted(tables)]
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ArtifactError("BAD_SNAPSHOT")
        return info


def _content(info):
    return _sha([PROTOCOL, [i["content_sha256"] for i in info]])


def _same_rows(db, table, schema, count):
    """Compare against the read-only PK index without rebuilding the snapshot."""
    names = list(table.columns)
    indices = [names.index(k) for k in table.key]
    predicate = " AND ".join(f"{_id(k)}=?" for k in table.key)
    query = f"SELECT * FROM {_id(schema['name'])} WHERE {predicate}"
    seen = set()
    for values in _values(table, schema["columns"]):
        key = tuple(values[i] for i in indices)
        if key in seen or db.execute(query, key).fetchone() != tuple(values):
            return False
        seen.add(key)
    return len(seen) == count


def _existing(dest, header, tables):
    old = describe(dest)
    if _json({k: old[k] for k in header}) != _json(header):
        raise ArtifactError("VERSION_CONFLICT")
    if sorted(tables) != [m["name"] for m in old["tables"]]:
        raise ArtifactError("VERSION_CONFLICT")
    with closing(_reader(dest / DB)) as db:
        for meta in old["tables"]:
            table = tables[meta["name"]]
            schema = _schema(meta["name"], table)
            count = meta["coverage"]["rows"]
            if (
                _json(schema) != _json({k: meta[k] for k in schema})
                or _json(dict(table.coverage or {}, rows=count)) != _json(meta["coverage"])
                or not _same_rows(db, table, schema, count)
            ):
                raise ArtifactError("VERSION_CONFLICT")
    return dest


def _sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(
    root: str | Path,
    *,
    kind: str,
    name: str,
    version: str,
    tables: Mapping[str, Table],
    inputs: Iterable[Mapping] = (),
    producer: Mapping | None = None,
    quality: Mapping | None = None,
    capabilities: Iterable[str] = (),
    refresh: str | None = None,
) -> Path:
    """Publish once. A conflicting release never overwrites the original."""
    if any(
        config is not None and not isinstance(config, Mapping) for config in (producer, quality)
    ):
        raise ArtifactError("INVALID_RELEASE")
    quality = {"status": "pass", **(quality or {})}
    _validate(name, version, kind, tables, quality)
    inputs = list(inputs)
    roots = _roots(inputs)
    header = {
        "protocol": PROTOCOL,
        "kind": kind,
        "name": name,
        "version": version,
        "database": DB,
        "inputs": inputs,
        "roots": roots,
        "producer": producer or {},
        "quality": quality,
        "capabilities": list(capabilities),
        "refresh": refresh,
    }
    dest = Path(root) / kind / name / version
    if not dest.resolve().is_relative_to(Path(root).resolve()):
        raise ArtifactError("INVALID_DESTINATION")
    if dest.exists():
        _existing(dest, header, tables)
        # A prior writer may have renamed successfully before a failed fsync.
        _sync(dest.parent)
        return dest
    # Persist new ancestor entries before constructing the release directory.
    missing = []
    cursor = dest.parent
    while not cursor.exists():
        missing.append(cursor)
        cursor = cursor.parent
    for folder in reversed(missing):
        folder.mkdir(exist_ok=True)
        _sync(folder.parent)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".build-") as directory:
        stage = Path(directory)
        try:
            info = _build(stage / DB, tables, inputs, roots)
        except (sqlite3.Error, KeyError, OverflowError) as exc:
            raise ArtifactError("INVALID_TABLE") from exc
        _sync(stage / DB)
        release = dict(
            header,
            tables=info,
            content_sha256=_content(info),
            file_sha256=_file(stage / DB),
            published_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        )
        release["release_sha256"] = _sha(release)
        with (stage / MANIFEST).open("w", encoding="utf-8") as out:
            out.write(_json(release))
            out.flush()
            os.fsync(out.fileno())
        _sync(stage)
        try:
            stage.rename(dest)
        except OSError:
            if not dest.exists():
                raise
            old = describe(dest)
            if any(
                old[k] != v
                for k, v in release.items()
                if k not in ("published_at", "file_sha256", "release_sha256")
            ):
                raise ArtifactError("VERSION_CONFLICT")
        _sync(dest.parent)
    return dest


def _reader(file):
    db = sqlite3.connect(file.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    return db


def _check_table(db, info):
    name = info["name"]
    columns = info["columns"]
    key = info["key"]
    if not isinstance(key, list) or not key or len(set(key)) != len(key):
        raise ArtifactError("INVALID_KEY")
    expected = [
        (
            col["name"],
            SQL_TYPES[col["type"]],
            int(not col["nullable"]),
            key.index(col["name"]) + 1 if col["name"] in key else 0,
        )
        for col in columns
    ]
    actual = [
        (n, t, required, pk)
        for _, n, t, required, _, pk in db.execute(f"PRAGMA table_info({_id(name)})")
    ]
    if actual != expected:
        raise ArtifactError("SCHEMA_MISMATCH")
    spec = Table(
        {col["name"]: col for col in columns},
        key,
        [],
        role=info["role"],
        grain=info["grain"],
        frequency=info["frequency"],
        clock=info["clock"],
        domain=info["domain"],
    )
    measured = _measure(db, _schema(name, spec), info["coverage"])
    if measured != info:
        raise ArtifactError("TABLE_MISMATCH")


def _verify(file, doc):
    if not isinstance(doc["producer"], dict) or not all(
        isinstance(doc[k], list) for k in ("inputs", "roots", "tables", "capabilities")
    ):
        raise ArtifactError("INVALID_RELEASE")
    _instant(doc["published_at"])
    names = [m["name"] for m in doc["tables"]]
    _validate(doc["name"], doc["version"], doc["kind"], names, doc["quality"])
    if names != sorted(set(names)) or doc["content_sha256"] != _content(doc["tables"]):
        raise ArtifactError("CONTENT_MISMATCH")
    if _roots(doc["inputs"]) != doc["roots"]:
        raise ArtifactError("ROOT_MISMATCH")
    with closing(_reader(file)) as db:
        physical = {n for (n,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if physical != set(names) | {"input_ref", "root_ref"}:
            raise ArtifactError("TABLE_MISMATCH")
        for name, refs in (("input_ref", doc["inputs"]), ("root_ref", doc["roots"])):
            actual = list(db.execute(f"SELECT release_sha256,metadata FROM {name} ORDER BY rowid"))
            if actual != [(r["release_sha256"], _json(r)) for r in refs]:
                raise ArtifactError("REFERENCE_MISMATCH")
        for info in doc["tables"]:
            _check_table(db, info)


def describe(path: str | Path, *, expected_sha: str | None = None) -> dict:
    """Check the release pin, file, declared schema, canonical contents and lineage."""
    path = Path(path)
    try:
        doc = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
        actual = doc.pop("release_sha256")
        if _sha(doc) != actual or (expected_sha is not None and expected_sha != actual):
            raise ArtifactError("RELEASE_MISMATCH")
        if doc["protocol"] != PROTOCOL or doc["database"] != DB:
            raise ArtifactError("UNSUPPORTED_PROTOCOL")
        if doc["file_sha256"] != _file(path / DB):
            raise ArtifactError("FILE_MISMATCH")
        _verify(path / DB, doc)
    except ArtifactError:
        raise
    except (
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        ValueError,
        OverflowError,
        sqlite3.Error,
    ) as exc:
        raise ArtifactError("INVALID_RELEASE") from exc
    return dict(doc, release_sha256=actual)


def _snapshot_identity(file: Path) -> tuple[int, int, int, int]:
    # Reading the checksum can itself update access time.
    info = file.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def open_db(path: str | Path, *, expected_sha: str | None = None) -> sqlite3.Connection:
    """Open a verified snapshot for a controlled reader. Caller closes it."""
    file = Path(path) / DB
    try:
        before = _snapshot_identity(file)
        describe(path, expected_sha=expected_sha)
        db = _reader(file)
        try:
            db.row_factory = sqlite3.Row
            db.execute("SELECT count(*) FROM sqlite_schema").fetchone()
            if before != _snapshot_identity(file):
                raise ArtifactError("SNAPSHOT_CHANGED")
            return db
        except BaseException:
            db.close()
            raise
    except (OSError, sqlite3.Error) as exc:
        raise ArtifactError("INVALID_RELEASE") from exc


def read_rows(
    path: str | Path,
    table: str,
    *,
    columns: Sequence[str] | None = None,
    expected_sha: str | None = None,
) -> list[dict]:
    doc = describe(path, expected_sha=expected_sha)
    info = next((t for t in doc["tables"] if t["name"] == table), None)
    if info is None:
        raise ArtifactError("UNKNOWN_TABLE")
    valid = [c["name"] for c in info["columns"]]
    if columns is None:
        columns = valid
    if not columns or len(set(columns)) != len(columns) or not set(columns) <= set(valid):
        raise ArtifactError("COLUMN_MISSING")
    with closing(open_db(path, expected_sha=doc["release_sha256"])) as db:
        sql = f"SELECT {_columns(columns)} FROM {_id(table)} ORDER BY {_columns(info['key'])}"
        return [dict(row) for row in db.execute(sql)]


def reference(
    path: str | Path,
    alias: str,
    *,
    tables: Sequence[str] | None = None,
    projection: Mapping[str, Sequence[str]] | None = None,
    scope: Mapping | None = None,
    transform_sha256: str | None = None,
    expected_sha: str | None = None,
) -> dict:
    src = describe(path, expected_sha=expected_sha)
    names = [t["name"] for t in src["tables"]]
    if tables is not None and not set(tables) <= set(names):
        raise ArtifactError("UNKNOWN_TABLE")
    if isinstance(projection, dict):
        for field, cols in projection.items():
            info = next((t for t in src["tables"] if t["name"] == field), None)
            if not info or (tables is not None and field not in tables):
                raise ArtifactError("UNKNOWN_TABLE")
            if not set(cols) <= {c["name"] for c in info["columns"]}:
                raise ArtifactError("COLUMN_MISSING")
    return {
        **{
            k: src[k]
            for k in ("kind", "name", "version", "release_sha256", "content_sha256", "roots")
        },
        "alias": alias,
        "tables": names if tables is None else tables,
        "projection": projection,
        "scope": scope,
        "transform_sha256": transform_sha256,
    }
