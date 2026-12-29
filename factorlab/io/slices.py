"""Layer-local extraction from pinned SQLite releases to immutable Arrow batches."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .artifacts import describe, open_db

PROTOCOL = "factorlab.slice/1"
_TYPES = {
    "instant": pa.string(),
    "text": pa.string(),
    "float64": pa.float64(),
    "blob": pa.binary(),
    "int64": pa.int64(),
}


class SliceError(ValueError):
    """Extraction or reader does not satisfy the frozen scope."""


def _time(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise SliceError("TIMEZONE_REQUIRED")
    return t.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _file(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _scope(layer, run, fold, purpose):
    result = {"layer": layer, "run": run, "fold": fold, "purpose": purpose}
    for s in result.values():
        if type(s) not in (int, str) or not re.fullmatch(r"[\w-][\w.\-]*", str(s)):
            raise SliceError("INVALID_SCOPE")
    return result


def _quote(field):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", field):
        raise SliceError("INVALID_FIELD")
    return f'"{field}"'


def _extraction_revision(interval_end_col):
    # Point slices retain their previous cache keys. Rebuild older interval plans.
    return 3 if interval_end_col else 2


def _schema(fields):
    return pa.schema([pa.field(f["name"], _TYPES[f["type"]], nullable=f["nullable"]) for f in fields])


def _hash_rows(hasher, rows):
    # A single canonical row stream has the same identity across any batch layout.
    for row in rows:
        ordered = [v.hex() if isinstance(v, bytes) else v for v in row.values()]
        hasher.update(json.dumps(ordered, separators=(",", ":"), allow_nan=False).encode())
        hasher.update(b"\n")


def _describe_parts(plan, parts, logical_digest):
    checksums = [p["sha256"] for p in parts]
    logical_plan = {k: v for k, v in plan.items() if k != "batch_rows"}
    return {
        **logical_plan,
        "protocol": PROTOCOL,
        "plan": plan,
        "plan_digest": _digest(logical_plan),
        "schema_digest": _digest(plan["schema"]),
        "dependency_digest": _digest(plan["source_refs"]),
        "logical_digest": logical_digest,
        "parts": parts,
        "rows": sum(p["rows"] for p in parts),
        "file_sha256": checksums[0] if len(checksums) == 1 else _digest(checksums),
    }


def _extract(db, plan, fields, stage):
    def expr(field):
        token = _quote(field)
        if fields[field]["type"] == "text" and field in times:
            return f"clock_utc({token})"
        return token

    times = (plan["time_col"], plan["known_col"], plan["interval_end_col"])
    db.create_function("clock_utc", 1, lambda v: None if v is None else _time(v), deterministic=True)
    t, known = expr(times[0]), expr(times[1])
    lower = f"{t} >= :lo"
    if times[2]:
        upper = expr(times[2])
        lower = f"({upper} IS NULL OR {upper} > :lo)"
    # Include key columns for checks even if not projected into the delivered slice.
    identity = list(dict.fromkeys([*plan["key"], times[1]]))
    order = list(dict.fromkeys([*identity, *plan["storage_key"]]))
    columns = plan["columns"]
    read = list(dict.fromkeys([*columns, *identity]))
    visible = f"{t} < :hi AND {known} <= :cut AND {t} <= :cut"
    source = _quote(plan["table"])
    if times[2]:
        # A late correction can end membership before :lo. Preserve that revision
        # alongside the previously open interval for decision-time selection.
        group = [k for k in plan["key"] if k != times[1]]
        group = list(dict.fromkeys([*group, times[0]]))
        required = list(dict.fromkeys([*read, *order]))
        flag = "_fl6_intersects"
        while flag in fields:
            flag += "_"
        source = (
            f"(SELECT {','.join(map(_quote, required))}, "
            f"MAX({lower}) OVER (PARTITION BY {','.join(map(expr, group))}) AS {flag} "
            f"FROM {source} WHERE {visible})"
        )
        predicate = flag
    else:
        predicate = f"{lower} AND {visible}"
    # Normalize projected clocks once in SQL, including hidden identity columns.
    projection = ",".join(f"{expr(k)} AS {_quote(k)}" for k in read)
    sql = f"SELECT {projection} FROM {source} WHERE {predicate} ORDER BY {','.join(map(expr, order))}"
    cursor = db.execute(sql, {"lo": plan["start"], "hi": plan["end_excl"], "cut": plan["as_of"]})
    schema = _schema(plan["schema"])
    digest = hashlib.sha256(bytes.fromhex(_digest(plan["schema"])))
    previous = None
    offset = 0
    parts = []
    while True:
        rows = cursor.fetchmany(plan["batch_rows"])
        if not rows and parts:
            break
        projected = []
        for row in rows:
            key = tuple(row[k] for k in identity)
            if key == previous:
                raise SliceError("DUPLICATE_LOGICAL_KEY")
            previous = key
            projected.append({col: row[col] for col in columns})
        _hash_rows(digest, projected)
        batch = pa.Table.from_pylist(projected, schema=schema)
        out = stage / "batch.tmp"
        pq.write_table(batch, out, compression="zstd")
        sha = _file(out)
        filename = f"{len(parts)}-{sha}.parquet"
        out.rename(stage / filename)
        parts.append({"file": filename, "sha256": sha, "rows": len(rows), "offset": offset})
        offset += len(rows)
        if not rows:
            break
    return _describe_parts(plan, parts, digest.hexdigest())


def materialize(
    source: Path,
    table: str,
    dest: Path,
    *,
    layer: str,
    run: str,
    fold: str,
    purpose: str,
    start: str,
    end_excl: str,
    as_of: str,
    columns: Sequence[str],
    time_col: str,
    known_col: str = "available_at",
    key: Sequence[str] | None = None,
    interval_end_col: str | None = None,
    expected_sha: str | None = None,
    batch_rows: int = 65536,
) -> Path:
    """Keep visible revisions. Decision-time selection belongs to the consuming layer."""
    identity = _scope(layer, run, fold, purpose)
    try:
        doc = describe(source, expected_sha=expected_sha)
        start, end_excl, as_of = map(_time, (start, end_excl, as_of))
    except (TypeError, ValueError, OverflowError) as exc:
        raise SliceError("INVALID_SOURCE_OR_TIME") from exc
    if type(batch_rows) is not int or not start < end_excl or not 0 < batch_rows <= 1_000_000:
        raise SliceError("INVALID_WINDOW")
    try:
        if not isinstance(doc["tables"], list) or not re.fullmatch(
            "[a-f0-9]{64}", doc["release_sha256"]
        ):
            raise SliceError("INVALID_SOURCE")
        meta = next((t for t in doc["tables"] if t["name"] == table), None)
        if meta is not None:
            fields = {f["name"]: f for f in meta["columns"]}
            if (
                not meta["key"]
                or len(fields) != len(meta["columns"])
                or any(f["type"] not in _TYPES for f in fields.values())
                or not meta.get("role")
            ):
                raise SliceError("INVALID_SOURCE")
    except (KeyError, TypeError) as exc:
        raise SliceError("INVALID_SOURCE") from exc
    if meta is None:
        raise SliceError("UNKNOWN_TABLE")

    if interval_end_col in (time_col, known_col):
        raise SliceError("WRONG_CLOCK")
    clock = meta.get("clock") or {}
    if known_col != clock.get("known", known_col) or time_col != clock.get("event", time_col):
        raise SliceError("WRONG_CLOCK")
    keys = meta["key"] if key is None else key
    times = [time_col, known_col] + ([interval_end_col] if interval_end_col is not None else [])
    for group in (columns, keys, times):
        if (
            not isinstance(group, Sequence)
            or isinstance(group, (str, bytes))
            or not group
            or not all(isinstance(c, str) and c in fields for c in group)
        ):
            raise SliceError("COLUMN_MISMATCH")
    if (
        len(set(columns)) != len(columns)
        or len(set(keys)) != len(keys)
        or any(fields[c]["type"] not in ("instant", "text") for c in times)
    ):
        raise SliceError("COLUMN_MISMATCH")
    if interval_end_col is not None:
        if interval_end_col in keys:
            raise SliceError("INTERVAL_KEY_REQUIRED")
        if key is None:
            # Only the standard security interval has an implicit logical identity.
            # An extra key could identify either a revision or a separate entity.
            if len(keys) != 3 or set(keys) != {"sid", time_col, known_col}:
                raise SliceError("INTERVAL_KEY_REQUIRED")
            keys = ["sid", time_col]
    pin = doc["release_sha256"]
    scope = {"start": start, "end_excl": end_excl, "as_of": as_of}
    ref = {k: doc[k] for k in ("kind", "name", "version", "content_sha256", "release_sha256")}
    ref.update(
        alias=table,
        tables=[table],
        projection={table: list(columns)},
        scope=scope,
        transform_sha256=None,
    )
    plan = dict(
        **identity,
        source_sha=pin,
        table=table,
        columns=list(columns),
        key=list(keys),
        storage_key=meta["key"],
        **scope,
        scope=scope,
        role=meta["role"],
        source_refs=[ref],
        schema=[fields[c] for c in columns],
        warmup=purpose == "warmup",
        settlement=purpose == "settlement",
        time_col=time_col,
        known_col=known_col,
        interval_end_col=interval_end_col,
        batch_rows=batch_rows,
        version=1,
        extraction_revision=_extraction_revision(interval_end_col),
    )
    base = Path(dest).joinpath(*(str(v) for v in identity.values()), _digest(plan))
    if not base.resolve().is_relative_to(Path(dest).resolve()):
        raise SliceError("INVALID_SCOPE")
    manifest = base / "slice.json"
    base.parent.mkdir(parents=True, exist_ok=True)
    if not base.exists():
        with tempfile.TemporaryDirectory(dir=base.parent) as tmp:
            stage = Path(tmp)
            try:
                with closing(open_db(source, expected_sha=pin)) as db:
                    content = _extract(db, plan, fields, stage)
            except SliceError:
                raise
            except (sqlite3.Error, ValueError, OverflowError) as exc:
                raise SliceError("INVALID_SOURCE_OR_TIME") from exc
            (stage / "slice.json").write_text(
                json.dumps(dict(content, sha256=_digest(content))), encoding="utf-8"
            )
            try:
                os.rename(stage, base)
            except OSError:
                if not base.exists():
                    raise
    _verified(manifest, identity)
    return manifest


def _authorize(plan, consumer, expected_digest):
    if consumer not in ("audit", "research"):
        raise SliceError("INVALID_CONSUMER")
    if expected_digest is not None and _digest(plan) != expected_digest:
        raise SliceError("PLAN_DIGEST_MISMATCH")
    if consumer == "research":
        if expected_digest is None:
            raise SliceError("PLAN_DIGEST_REQUIRED")
        required = {*plan["key"], plan["time_col"], plan["known_col"]}
        if plan["interval_end_col"]:
            required.add(plan["interval_end_col"])
        revision = _extraction_revision(plan["interval_end_col"])
        if plan.get("extraction_revision") != revision or not required.issubset(plan["columns"]):
            raise SliceError("UNSAFE_RESEARCH_PROJECTION")


def _verified(path, identity, consumer="audit", expected_digest=None):
    try:
        if path.is_symlink() or path.name != "slice.json":
            raise SliceError("INVALID_MANIFEST")
        data = json.loads(path.read_text(encoding="utf-8"))
        plan = data["plan"]
        if data.pop("sha256") != _digest(data) or path.parent.name != _digest(plan):
            raise SliceError("MANIFEST_MISMATCH")
        if any(plan[k] != v for k, v in identity.items()):
            raise SliceError("WRONG_SCOPE")
        _authorize(plan, consumer, expected_digest)
        schema = _schema(plan["schema"])
        digest = hashlib.sha256(bytes.fromhex(_digest(plan["schema"])))
        offset = 0
        if not data["parts"]:
            raise SliceError("PARTITION_MISSING")
        for i, part in enumerate(data["parts"]):
            chunk = path.parent / part["file"]
            if (
                part["offset"] != offset
                or not 0 <= part["rows"] <= plan["batch_rows"]
                or (part["rows"] == 0 and len(data["parts"]) != 1)
                or part["file"] != f"{i}-{part['sha256']}.parquet"
                or chunk.parent != path.parent
                or chunk.is_symlink()
                or _file(chunk) != part["sha256"]
            ):
                raise SliceError("PARTITION_CORRUPT")
            with pq.ParquetFile(chunk) as pf:
                if pf.schema_arrow != schema or pf.metadata.num_rows != part["rows"]:
                    raise SliceError("PARTITION_MISMATCH")
                for batch in pf.iter_batches(batch_size=plan["batch_rows"]):
                    _hash_rows(digest, batch.to_pylist())
            offset += part["rows"]
        if data != _describe_parts(plan, data["parts"], digest.hexdigest()):
            raise SliceError("MANIFEST_MISMATCH")
        return data
    except SliceError:
        raise
    except (KeyError, TypeError, ValueError, OSError, AttributeError, OverflowError) as exc:
        raise SliceError("INVALID_MANIFEST") from exc


def iter_slice(
    manifest: Path,
    *,
    layer: str,
    run: str,
    fold: str,
    purpose: str,
    consumer: str = "audit",
    expected_digest: str | None = None,
) -> Iterator[dict]:
    """Use research with the plan digest frozen from materialize's returned parent name.

    Audit allows partial projections and must not feed training or decision code.
    """
    path = Path(manifest)
    content = _verified(path, _scope(layer, run, fold, purpose), consumer, expected_digest)
    for p in content["parts"]:
        chunk = path.parent / p["file"]
        with chunk.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != p["sha256"]:
                raise SliceError("PARTITION_MISMATCH")
            handle.seek(0)
            with pq.ParquetFile(handle) as pf:
                batch = pf.read()
        yield from batch.to_pylist()


def read_slice(
    manifest: Path,
    *,
    layer: str,
    run: str,
    fold: str,
    purpose: str,
    consumer: str = "audit",
    expected_digest: str | None = None,
) -> list[dict]:
    """Collect iter_slice with the same audit or pinned research policy."""
    return list(
        iter_slice(
            manifest,
            layer=layer,
            run=run,
            fold=fold,
            purpose=purpose,
            consumer=consumer,
            expected_digest=expected_digest,
        )
    )
