"""Artifact lineage traversal for the local admin UI."""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Iterator, Mapping
from typing import Any

_SHA_RE = re.compile(r"[0-9a-f]{64}")


class LineageError(ValueError):
    """Invalid lineage input."""

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(message or code)


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and value != ""


def _is_sha(value: Any) -> bool:
    return isinstance(value, str) and _SHA_RE.fullmatch(value) is not None


def _str_or_empty(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _json_copy(value: Any, fallback: Any) -> Any:
    if not isinstance(value, (dict, list, str, int, float, bool, type(None))):
        return fallback
    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError, OverflowError, RecursionError):
        return fallback


def _validate_manifest(
    artifacts: Mapping[str, Mapping[str, Any]],
    sha: str,
) -> tuple[str, str, str, list[Any] | tuple[Any, ...]]:
    manifest = artifacts[sha]
    if not isinstance(manifest, Mapping):
        raise LineageError("INVALID_MANIFEST")
    kind = manifest.get("kind")
    name = manifest.get("name")
    version = manifest.get("version")
    if not (
        _is_non_empty_str(kind)
        and _is_non_empty_str(name)
        and _is_non_empty_str(version)
    ):
        raise LineageError("INVALID_MANIFEST")
    if manifest.get("release_sha256") != sha:
        raise LineageError("INVALID_MANIFEST")
    inputs = manifest.get("inputs", [])
    if not isinstance(inputs, (list, tuple)):
        raise LineageError("INVALID_MANIFEST")
    return kind, name, version, inputs


def _missing_record(parent_sha: str, item: Any, reason: str) -> dict[str, Any]:
    if isinstance(item, Mapping):
        alias = _str_or_empty(item.get("alias"))
        target = item.get("release_sha256")
        target_sha = target if _is_sha(target) else ""
        kind = _str_or_empty(item.get("kind"))
        name = _str_or_empty(item.get("name"))
        version = _str_or_empty(item.get("version"))
    else:
        alias = target_sha = kind = name = version = ""
    return {
        "from": parent_sha,
        "alias": alias,
        "release_sha256": target_sha,
        "kind": kind,
        "name": name,
        "version": version,
        "reason": reason,
    }


def _edge_record(
    parent_sha: str,
    target_sha: str,
    alias: str,
    item: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "from": parent_sha,
        "to": target_sha,
        "alias": alias,
        "kind": _str_or_empty(item.get("kind")),
        "name": _str_or_empty(item.get("name")),
        "version": _str_or_empty(item.get("version")),
        "content_sha256": _str_or_none(item.get("content_sha256")),
        "tables": _json_copy(item.get("tables", []), []),
        "projection": _json_copy(item.get("projection"), None),
        "scope": _json_copy(item.get("scope"), None),
        "transform_sha256": _str_or_none(item.get("transform_sha256")),
    }


def _has_cycle(adjacency: Mapping[str, list[str]], starts: list[str]) -> bool:
    color: dict[str, int] = {}
    for start in starts:
        if color.get(start, 0) != 0:
            continue
        color[start] = 1
        stack: list[tuple[str, Iterator[str]]] = [
            (start, iter(adjacency.get(start, ())))
        ]
        while stack:
            current, children = stack[-1]
            for child in children:
                state = color.get(child, 0)
                if state == 1:
                    return True
                if state == 0:
                    color[child] = 1
                    stack.append((child, iter(adjacency.get(child, ()))))
                    break
            else:
                color[current] = 2
                stack.pop()
    return False


def build_lineage(
    artifacts: Mapping[str, Mapping[str, Any]],
    root_sha: str,
    *,
    max_depth: int = 32,
) -> dict[str, Any]:
    """Return breadth-first artifact lineage for one release SHA."""
    if isinstance(max_depth, bool) or not isinstance(max_depth, int) or max_depth < 0:
        raise LineageError("INVALID_ARGUMENT")
    if not isinstance(root_sha, str) or root_sha not in artifacts:
        raise LineageError("ARTIFACT_NOT_FOUND")

    root_kind, root_name, root_version, root_inputs = _validate_manifest(
        artifacts, root_sha
    )

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    discovered: set[str] = set()
    adjacency: dict[str, list[str]] = {}
    queue: deque[tuple[str, int, list[Any] | tuple[Any, ...] | None]] = deque()

    def record_node(
        sha: str,
        kind: str,
        name: str,
        version: str,
        available: bool,
        depth: int,
    ) -> None:
        nodes.append(
            {
                "release_sha256": sha,
                "kind": kind,
                "name": name,
                "version": version,
                "available": available,
                "depth": depth,
            }
        )
        discovered.add(sha)

    record_node(root_sha, root_kind, root_name, root_version, True, 0)
    queue.append((root_sha, 0, root_inputs))

    while queue:
        parent_sha, parent_depth, inputs = queue.popleft()
        if inputs is None:
            continue
        for item in inputs:
            if not isinstance(item, Mapping):
                missing.append(
                    _missing_record(parent_sha, item, "INVALID_INPUT_REF")
                )
                continue
            alias = item.get("alias")
            target = item.get("release_sha256")
            if not (_is_non_empty_str(alias) and _is_sha(target)):
                missing.append(
                    _missing_record(parent_sha, item, "INVALID_INPUT_REF")
                )
                continue
            edges.append(_edge_record(parent_sha, target, alias, item))
            if target in artifacts:
                adjacency.setdefault(parent_sha, []).append(target)
                if target not in discovered:
                    kind, name, version, child_inputs = _validate_manifest(
                        artifacts, target
                    )
                    record_node(
                        target,
                        kind,
                        name,
                        version,
                        True,
                        parent_depth + 1,
                    )
                    queue.append((target, parent_depth + 1, child_inputs))
            else:
                if target not in discovered:
                    record_node(
                        target,
                        _str_or_empty(item.get("kind")),
                        _str_or_empty(item.get("name")),
                        _str_or_empty(item.get("version")),
                        False,
                        parent_depth + 1,
                    )
                    queue.append((target, parent_depth + 1, None))
                missing.append(
                    _missing_record(parent_sha, item, "ARTIFACT_NOT_FOUND")
                )

    starts = [node["release_sha256"] for node in nodes if node["available"]]
    if _has_cycle(adjacency, starts):
        raise LineageError("LINEAGE_CYCLE")
    if any(node["depth"] > max_depth for node in nodes):
        raise LineageError("LINEAGE_TOO_DEEP")

    return {
        "root": root_sha,
        "nodes": nodes,
        "edges": edges,
        "missing": missing,
    }
