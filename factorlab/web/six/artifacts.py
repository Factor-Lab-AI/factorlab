"""Read-only catalog and public table paging for the L6 artifact workspaces."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from factorlab.io.artifacts import ArtifactError as ReleaseError
from factorlab.io.artifacts import DB as ARTIFACT_DB
from factorlab.io.artifacts import describe, open_db

from .errors import SixError

KINDS = ("dataset", "factor", "model", "strategy", "simulation")
WORKSPACES = (
    ("data", "数据", "dataset"),
    ("factor", "因子", "factor"),
    ("model", "模型", "model"),
    ("strategy", "策略", "strategy"),
    ("simulation", "模拟", "simulation"),
    ("trace", "任务与追溯", None),
)
_SHA_RE = re.compile(r"[0-9a-f]{64}")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_DIAGNOSTIC_CODES = ("FILE_MISMATCH", "RELEASE_MISMATCH", "UNSUPPORTED_PROTOCOL", "INVALID_RELEASE")
_REF_KEYS = (
    "alias", "kind", "name", "version", "release_sha256", "content_sha256",
    "tables", "projection", "scope", "transform_sha256",
)
_ROOT_KEYS = ("kind", "name", "version", "release_sha256", "content_sha256")
_TABLE_KEYS = (
    "name", "role", "grain", "domain", "frequency", "key", "clock",
    "columns", "coverage", "content_sha256",
)


def is_sha(value: object) -> bool:
    return isinstance(value, str) and bool(_SHA_RE.fullmatch(value))


def _safe_copy(value: Any, default: Any = None) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, OverflowError):
        return default


def _diag_code(exc: Exception) -> str:
    text = str(exc)
    for token in _DIAGNOSTIC_CODES:
        if text == token or text.startswith(token):
            return token
    return "INVALID_RELEASE"


def _sort_key(artifact: "Artifact") -> tuple[int, str, str, str]:
    return (KINDS.index(artifact.kind), artifact.name, artifact.version, artifact.release_sha256)


def _table_map(manifest: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    tables = manifest.get("tables")
    if not isinstance(tables, list):
        return result
    for item in tables:
        if isinstance(item, Mapping) and isinstance(item.get("name"), str):
            result[item["name"]] = dict(item)
    return result


@dataclass(frozen=True, slots=True)
class Artifact:
    release_sha256: str
    kind: str
    name: str
    version: str
    path: Path
    relative_path: str
    manifest: Mapping[str, Any]

    @property
    def tables(self) -> dict[str, dict[str, Any]]:
        return _table_map(self.manifest)

    @property
    def table_names(self) -> list[str]:
        tables = self.manifest.get("tables")
        if not isinstance(tables, list):
            return []
        return [item["name"] for item in tables if isinstance(item, Mapping) and isinstance(item.get("name"), str)]


@dataclass(frozen=True, slots=True)
class Catalog:
    root: Path
    artifacts: tuple[Artifact, ...]
    diagnostics: tuple[dict[str, str], ...]

    def list(
        self,
        *,
        kind: str | None = None,
        name: str | None = None,
        version: str | None = None,
        release_sha256: str | None = None,
    ) -> list[Artifact]:
        return [
            item for item in self.artifacts
            if (kind is None or item.kind == kind)
            and (name is None or item.name == name)
            and (version is None or item.version == version)
            and (release_sha256 is None or item.release_sha256 == release_sha256)
        ]

    def resolve(
        self,
        *,
        release_sha256: str | None = None,
        kind: str | None = None,
        name: str | None = None,
        version: str | None = None,
    ) -> Artifact:
        if release_sha256 is not None:
            if kind is not None or name is not None or version is not None:
                raise SixError("INVALID_QUERY", "请只使用发布摘要或版本三元组之一选择版本。", 422)
            if not is_sha(release_sha256):
                raise SixError("INVALID_QUERY", "发布摘要格式无效。", 422)
            for item in self.artifacts:
                if item.release_sha256 == release_sha256:
                    return item
            raise SixError("ARTIFACT_NOT_FOUND", "找不到对应的已发布版本。", 404)
        if kind is None or name is None or version is None or not name or not version:
            raise SixError("INVALID_QUERY", "请提供完整的版本选择参数，不接受隐式最新版本。", 422)
        if kind not in KINDS:
            raise SixError("INVALID_QUERY", "工作区类型无效。", 422)
        matches = [
            item for item in self.artifacts
            if item.kind == kind and item.name == name and item.version == version
        ]
        if not matches:
            raise SixError("ARTIFACT_NOT_FOUND", "找不到对应的已发布版本。", 404)
        if len(matches) > 1:
            raise SixError("ARTIFACT_AMBIGUOUS", "存在多个同名版本，请使用发布摘要精确选择。", 409)
        return matches[0]


_PRIVATE = {
    "model_state": {"state_json"},
    "run": {"config_json"},
    "trial": {"params", "failure"},
    "factor_def": {"params"},
    "feature_binding": {"params"},
    "strategy_version": {"params", "config_json"},
}


def _pinned_catalog(root: Path, releases: dict[str, str]) -> Catalog:
    """Avoid discovery entirely for an installed project, including after startup."""
    entries = []
    try:
        if root.is_symlink():
            raise ValueError("UNSAFE_ROOT")
        for key, pin in releases.items():
            kind, name, version = key.split("/")
            path = root
            for token in (kind, name, version):
                path = path / token
                if not re.fullmatch(r"[\w-][\w.+-]*", token) or path.is_symlink():
                    raise ValueError("UNSAFE_RELEASE")
            if (path / "manifest.json").is_symlink() or (path / ARTIFACT_DB).is_symlink():
                raise ValueError("UNSAFE_RELEASE")
            doc = describe(path, expected_sha=pin)
            if (doc["kind"], doc["name"], doc["version"]) != (kind, name, version):
                raise ValueError("KEY_MISMATCH")
            for table in doc["tables"]:
                hidden = _PRIVATE.get(table["name"], ())
                table["columns"] = [c for c in table["columns"] if c["name"] not in hidden]
            entries.append(Artifact(pin, kind, name, version, path, key, doc))
    except (OSError, ValueError):
        raise SixError("ARTIFACT_UNAVAILABLE", "发布版本无法核对。", 503) from None
    return Catalog(root=root, artifacts=tuple(sorted(entries, key=_sort_key)), diagnostics=())


def load_catalog(root: Path, releases: dict[str, str] | None = None) -> Catalog:
    """Scan a release root without following symlinks, verifying each manifest snapshot."""
    root = Path(root)
    if releases is not None:
        return _pinned_catalog(root, releases)
    artifacts: dict[str, Artifact] = {}
    diagnostics: list[dict[str, str]] = []
    if root.is_dir() and not root.is_symlink():
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            current = Path(dirpath)
            kept = []
            for name in sorted(dirnames):
                child = current / name
                if name.startswith(".") or child.is_symlink():
                    continue
                kept.append(name)
            dirnames[:] = kept
            if "manifest.json" not in filenames:
                continue
            manifest_path = current / "manifest.json"
            if manifest_path.is_symlink() or not manifest_path.is_file():
                continue
            relative = current.relative_to(root)
            parts = relative.parts
            layout: dict[str, str] = {}
            if len(parts) == 3:
                layout = {"kind": parts[0], "name": parts[1], "version": parts[2]}
            database_path = current / ARTIFACT_DB
            if (
                database_path.is_symlink()
                or not database_path.is_file()
                or not database_path.resolve().is_relative_to(current.resolve())
            ):
                diagnostics.append({"code": "INVALID_RELEASE", **layout})
                continue
            try:
                doc = describe(current)
            except Exception as exc:
                diagnostics.append({"code": _diag_code(exc), **layout})
                continue
            kind = doc.get("kind")
            name = doc.get("name")
            version = doc.get("version")
            release = doc.get("release_sha256")
            if (
                kind not in KINDS
                or not isinstance(name, str) or not name
                or not isinstance(version, str) or not version
                or not is_sha(release)
                or not isinstance(doc.get("tables"), list)
            ):
                diagnostics.append({"code": "INVALID_RELEASE", **layout})
                continue
            if release in artifacts:
                existing = artifacts[release]
                if (existing.kind, existing.name, existing.version) != (kind, name, version):
                    diagnostics.append({"code": "RELEASE_MISMATCH", "kind": str(kind), "name": str(name), "version": str(version)})
                continue
            artifacts[release] = Artifact(
                release_sha256=release,
                kind=kind,
                name=name,
                version=version,
                path=current,
                relative_path=relative.as_posix(),
                manifest=doc,
            )
    ordered = tuple(sorted(artifacts.values(), key=_sort_key))
    ordered_diagnostics = tuple(sorted(diagnostics, key=lambda item: tuple(sorted(item.items()))))
    return Catalog(root=root, artifacts=ordered, diagnostics=ordered_diagnostics)


def artifact_summary(artifact: Artifact) -> dict[str, Any]:
    return {
        "release_sha256": artifact.release_sha256,
        "kind": artifact.kind,
        "name": artifact.name,
        "version": artifact.version,
        "published_at": artifact.manifest.get("published_at"),
        "tables": artifact.table_names,
    }


def _project_ref(ref: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _safe_copy(ref[key]) for key in _REF_KEYS if key in ref}


def _project_root(item: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _safe_copy(item[key]) for key in _ROOT_KEYS if key in item}


def _project_table(table: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _safe_copy(table[key]) for key in _TABLE_KEYS if key in table}


def artifact_detail(artifact: Artifact) -> dict[str, Any]:
    doc = artifact.manifest
    inputs = doc.get("inputs")
    roots = doc.get("roots")
    tables = doc.get("tables")
    capabilities = doc.get("capabilities")
    return {
        "release_sha256": artifact.release_sha256,
        "protocol": doc.get("protocol"),
        "kind": artifact.kind,
        "name": artifact.name,
        "version": artifact.version,
        "database": doc.get("database"),
        "published_at": doc.get("published_at"),
        "refresh": doc.get("refresh"),
        "file_sha256": doc.get("file_sha256"),
        "content_sha256": doc.get("content_sha256"),
        "producer": _safe_copy(doc.get("producer"), {}) or {},
        "quality": _safe_copy(doc.get("quality"), {}) or {},
        "capabilities": _safe_copy(capabilities, []) if isinstance(capabilities, list) else [],
        "inputs": [_project_ref(item) for item in inputs if isinstance(item, Mapping)] if isinstance(inputs, list) else [],
        "roots": [_project_root(item) for item in roots if isinstance(item, Mapping)] if isinstance(roots, list) else [],
        "tables": [_project_table(item) for item in tables if isinstance(item, Mapping)] if isinstance(tables, list) else [],
    }


def _ident(name: str) -> str:
    if not isinstance(name, str) or not _IDENT_RE.fullmatch(name):
        raise SixError("TABLE_UNAVAILABLE", "数据表结构无效，暂时无法读取。", 503)
    return f'"{name}"'


def _cell(value: Any) -> Any:
    if value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "0x" + bytes(value).hex()
    return str(value)


def read_table_page(
    artifact: Artifact,
    table_name: str,
    *,
    page: int,
    page_size: int,
    columns: list[str] | None = None,
) -> dict[str, Any]:
    info = artifact.tables.get(table_name)
    if info is None:
        raise SixError("TABLE_NOT_FOUND", "该版本没有所请求的公开数据表。", 404)
    raw_columns = info.get("columns")
    declared = [
        item["name"] for item in raw_columns
        if isinstance(item, Mapping) and isinstance(item.get("name"), str)
    ] if isinstance(raw_columns, list) else []
    if not declared:
        raise SixError("TABLE_UNAVAILABLE", "数据表缺少公开列声明，暂时无法读取。", 503)
    if columns is None:
        selected = list(declared)
    else:
        if not columns or len(set(columns)) != len(columns) or not set(columns) <= set(declared):
            raise SixError("INVALID_COLUMNS", "请求的列不存在或重复。", 422)
        selected = list(columns)
    raw_key = info.get("key")
    key = [name for name in raw_key if name in declared] if isinstance(raw_key, list) else []
    if not key:
        key = list(declared)
    table_sql = _ident(table_name)
    columns_sql = ",".join(_ident(name) for name in selected)
    order_sql = ",".join(_ident(name) for name in key)
    try:
        with closing(open_db(artifact.path, expected_sha=artifact.release_sha256)) as db:
            total_row = db.execute(f"SELECT COUNT(*) FROM {table_sql}").fetchone()
            total = int(total_row[0]) if total_row is not None else 0
            rows = db.execute(
                f"SELECT {columns_sql} FROM {table_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                (page_size, (page - 1) * page_size),
            ).fetchall()
    except ReleaseError as exc:
        raise SixError("ARTIFACT_UNAVAILABLE", "该发布版本已损坏或不可读。", 503) from exc
    except sqlite3.Error as exc:
        raise SixError("TABLE_UNAVAILABLE", "数据表暂时无法读取。", 503) from exc
    items = [{column: _cell(row[column]) for column in selected} for row in rows]
    return {
        "release_sha256": artifact.release_sha256,
        "kind": artifact.kind,
        "name": artifact.name,
        "version": artifact.version,
        "table": table_name,
        "page": page,
        "page_size": page_size,
        "total": total,
        "columns": selected,
        "key": key,
        "items": items,
    }
