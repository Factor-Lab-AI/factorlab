"""Artifact lineage and fill provenance helpers for L6 traceability."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .artifacts import Artifact, Catalog, artifact_summary, is_sha
from .errors import SixError
from .lineage import LineageError, build_lineage

STAGES = ("decision", "prediction", "factor", "dataset")
_STAGE_BY_KIND = {
    "strategy": "decision",
    "model": "prediction",
    "factor": "factor",
    "dataset": "dataset",
}
_STAGE_KEYS = {
    "decision": (
        "decision", "decision_ref", "decision_sha256", "strategy", "strategy_ref",
        "strategy_sha", "strategy_sha256", "strategy_release_sha256",
    ),
    "prediction": (
        "prediction", "prediction_ref", "prediction_sha256", "model", "model_ref",
        "model_sha", "model_sha256", "model_release_sha256",
    ),
    "factor": (
        "factor", "factor_ref", "factor_sha", "factor_sha256", "factor_release_sha256",
        "factors",
    ),
    "dataset": (
        "dataset", "dataset_ref", "dataset_sha", "dataset_sha256",
        "dataset_release_sha256", "datasets",
    ),
}
_STATUS_REF_KEYS = {
    "decision": ("strategy", "decision", "strategy_sha", "strategy_sha256", "strategy_release_sha256"),
    "prediction": ("model", "prediction", "model_sha", "model_sha256", "model_release_sha256"),
    "factor": ("factor", "factors", "factor_sha", "factor_sha256", "factor_release_sha256"),
    "dataset": (
        "dataset", "datasets", "market", "dataset_sha", "dataset_sha256",
        "dataset_release_sha256",
    ),
}
_SEGMENT_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _lineage_index(catalog: Catalog) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for artifact in catalog.artifacts:
        manifest = artifact.manifest
        inputs = manifest.get("inputs", [])
        index[artifact.release_sha256] = {
            "kind": artifact.kind,
            "name": artifact.name,
            "version": artifact.version,
            "release_sha256": artifact.release_sha256,
            "inputs": inputs,
        }
    return index


def _lineage(index: dict[str, dict[str, Any]], root_sha: str) -> dict[str, Any]:
    try:
        return build_lineage(index, root_sha)
    except LineageError as exc:
        if exc.code == "ARTIFACT_NOT_FOUND":
            raise SixError("ARTIFACT_NOT_FOUND", "找不到对应的已发布版本。", 404) from None
        raise SixError(
            "TRACE_INVALID", "版本血缘信息无效，无法完成追溯。", 422, reason=exc.code
        ) from None


def artifact_trace(
    catalog: Catalog,
    *,
    release_sha256: str | None = None,
    kind: str | None = None,
    name: str | None = None,
    version: str | None = None,
) -> dict[str, Any]:
    artifact = catalog.resolve(
        release_sha256=release_sha256, kind=kind, name=name, version=version
    )
    result = _lineage(_lineage_index(catalog), artifact.release_sha256)
    result["artifact"] = artifact_summary(artifact)
    return result


def _safe_path(value: str) -> bool:
    if not value or len(value) > 256 or value.startswith("/") or value.endswith("/"):
        return False
    if "\\" in value or "\x00" in value:
        return False
    segments = value.split("/")
    if len(segments) > 16:
        return False
    return all(
        segment not in {"", ".", ".."} and _SEGMENT_RE.fullmatch(segment)
        for segment in segments
    )


def _raw_refs_from_value(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, str):
        if is_sha(value):
            return [{"release_sha256": value}]
        if _safe_path(value):
            return [{"selector_kind": "path", "selector": value}]
        return []
    if isinstance(value, Mapping):
        sha = value.get("release_sha256")
        if is_sha(sha):
            return [{
                "release_sha256": sha,
                "kind": _text(value.get("kind")),
                "name": _text(value.get("name")),
                "version": _text(value.get("version")),
            }]
        kind = value.get("kind")
        name = value.get("name")
        version = value.get("version")
        if (
            isinstance(kind, str) and kind and isinstance(name, str) and name
            and isinstance(version, str) and version
        ):
            return [{"selector_kind": "triple", "kind": kind, "name": name, "version": version}]
        return []
    if isinstance(value, (list, tuple)):
        result: list[dict[str, Any]] = []
        for item in value:
            result.extend(_raw_refs_from_value(item))
        return result
    return []


def _fill_stage_refs(fill: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {stage: [] for stage in STAGES}
    sources: list[Mapping[str, Any]] = [fill]
    for nested_key in ("refs", "trace"):
        nested = fill.get(nested_key)
        if isinstance(nested, Mapping):
            sources.append(nested)
        elif isinstance(nested, (list, tuple)):
            sources.extend(item for item in nested if isinstance(item, Mapping))
    for source in sources:
        for stage in STAGES:
            for key in _STAGE_KEYS[stage]:
                if key in source:
                    result[stage].extend(_raw_refs_from_value(source[key]))
    return result


def _status_stage_refs(status: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {stage: [] for stage in STAGES}
    if status.get("strategy_sha"):
        result["decision"].extend(_raw_refs_from_value(status["strategy_sha"]))
    refs = status.get("refs")
    if isinstance(refs, Mapping):
        keyed = False
        for stage in STAGES:
            for key in _STATUS_REF_KEYS[stage]:
                if key in refs:
                    keyed = True
                    result[stage].extend(_raw_refs_from_value(refs[key]))
        if not keyed:
            raw = _raw_refs_from_value(refs)
            if raw:
                stage = _STAGE_BY_KIND.get(_text(refs.get("kind")))
                if stage is not None:
                    result[stage].extend(raw)
    elif isinstance(refs, (list, tuple)):
        for item in refs:
            if not isinstance(item, Mapping):
                continue
            declared_stage = item.get("stage")
            if isinstance(declared_stage, str) and declared_stage in STAGES:
                result[declared_stage].extend(_raw_refs_from_value(item))
                continue
            stage = _STAGE_BY_KIND.get(_text(item.get("kind")))
            if stage is not None:
                result[stage].extend(_raw_refs_from_value(item))
    config = status.get("config")
    if isinstance(config, Mapping):
        for key in ("strategy", "strategy_ref", "strategy_sha"):
            if key in config:
                result["decision"].extend(_raw_refs_from_value(config[key]))
    return result


def _available_ref(stage: str, source: str, artifact: Artifact) -> dict[str, Any]:
    return {
        "stage": stage,
        "source": source,
        "release_sha256": artifact.release_sha256,
        "kind": artifact.kind,
        "name": artifact.name,
        "version": artifact.version,
        "available": True,
    }


def _unavailable_ref(stage: str, source: str, raw: Mapping[str, Any]) -> dict[str, Any]:
    record = {
        "stage": stage,
        "source": source,
        "release_sha256": raw.get("release_sha256") if is_sha(raw.get("release_sha256")) else None,
        "kind": _text(raw.get("kind")),
        "name": _text(raw.get("name")),
        "version": _text(raw.get("version")),
        "available": False,
    }
    if raw.get("selector_kind") == "path":
        record["selector"] = raw["selector"]
    return record


def _resolve_ref(
    catalog: Catalog, raw: Mapping[str, Any], stage: str, source: str
) -> dict[str, Any] | None:
    sha = raw.get("release_sha256")
    if is_sha(sha):
        artifact = next((a for a in catalog.artifacts if a.release_sha256 == sha), None)
        if artifact is None:
            return _unavailable_ref(stage, source, raw)
    elif raw.get("selector_kind") == "path":
        artifact = next((a for a in catalog.artifacts if a.relative_path == raw["selector"]), None)
        if artifact is None:
            return None
    else:
        try:
            artifact = catalog.resolve(
                kind=_text(raw.get("kind")),
                name=_text(raw.get("name")),
                version=_text(raw.get("version")),
            )
        except SixError:
            return _unavailable_ref(stage, source, raw)

    ref = _available_ref(stage, source, artifact)
    declared_kind = _text(raw.get("kind"))
    if _STAGE_BY_KIND.get(artifact.kind) != stage or (
        declared_kind and declared_kind != artifact.kind
    ):
        ref.update(available=False, reason="STAGE_KIND_MISMATCH")
    return ref


def _ref_key(ref: Mapping[str, Any]) -> tuple[Any, ...]:
    sha = ref.get("release_sha256")
    if is_sha(sha):
        # A valid reference or automatic ancestry must not hide a contradictory claim.
        return (ref.get("reason", "sha"), sha)
    if isinstance(ref.get("selector"), str):
        return ("path", ref["selector"])
    return ("triple", ref.get("kind"), ref.get("name"), ref.get("version"))


def fill_trace(
    catalog: Catalog,
    status: Mapping[str, Any],
    *,
    fill_id: str | None = None,
    fill_index: int | None = None,
) -> dict[str, Any]:
    fills = status.get("fills")
    if not isinstance(fills, (list, tuple)):
        fills = []
    index: int | None = None
    fill: Mapping[str, Any] | None = None
    if fill_id is not None:
        for position, candidate in enumerate(fills):
            if not isinstance(candidate, Mapping):
                continue
            label = candidate.get("fill_id")
            if not isinstance(label, str) or not label:
                label = candidate.get("id")
            if isinstance(label, str) and label == fill_id:
                index = position
                fill = candidate
                break
    elif fill_index is not None and 0 <= fill_index < len(fills) and isinstance(fills[fill_index], Mapping):
        index = fill_index
        fill = fills[fill_index]
    if index is None or fill is None:
        raise SixError("FILL_NOT_FOUND", "找不到指定的成交记录。", 404)

    fill_refs = _fill_stage_refs(fill)
    status_refs = _status_stage_refs(status)
    stages: dict[str, list[dict[str, Any]]] = {stage: [] for stage in STAGES}
    seen_by_stage: dict[str, set[tuple[Any, ...]]] = {stage: set() for stage in STAGES}
    for stage in STAGES:
        for source, raw_list in (("fill", fill_refs[stage]), ("status", status_refs[stage])):
            for raw in raw_list:
                ref = _resolve_ref(catalog, raw, stage, source)
                if ref is None:
                    continue
                key = _ref_key(ref)
                if key in seen_by_stage[stage]:
                    continue
                seen_by_stage[stage].add(key)
                stages[stage].append(ref)

    root_sha: str | None = None
    for stage in STAGES:
        for ref in stages[stage]:
            if ref["available"]:
                root_sha = ref["release_sha256"]
                break
        if root_sha is not None:
            break
    lineage_result: dict[str, Any] | None = None
    if root_sha is not None:
        lineage_result = _lineage(_lineage_index(catalog), root_sha)
        for node in lineage_result["nodes"]:
            if not node["available"]:
                continue
            stage = _STAGE_BY_KIND.get(node["kind"])
            if stage is None:
                continue
            key = ("sha", node["release_sha256"])
            if key in seen_by_stage[stage]:
                continue
            seen_by_stage[stage].add(key)
            stages[stage].append({
                "stage": stage,
                "source": "lineage",
                "release_sha256": node["release_sha256"],
                "kind": node["kind"],
                "name": node["name"],
                "version": node["version"],
                "available": True,
            })

    unresolved = [
        ref for stage in STAGES for ref in stages[stage] if not ref["available"]
    ]
    lineage_missing = lineage_result["missing"] if lineage_result is not None else []
    lineage_complete = (
        all(stages[stage] for stage in STAGES)
        and not unresolved
        and not lineage_missing
    )
    raw_row_trace = fill.get("row_trace")
    row_trace = dict(raw_row_trace) if isinstance(raw_row_trace, Mapping) else None
    has_row_trace = raw_row_trace is not None
    row_trace_complete = (
        (not has_row_trace) or (row_trace is not None and row_trace.get("complete") is True)
    )
    complete = lineage_complete and row_trace_complete
    label = fill.get("fill_id")
    if not isinstance(label, str) or not label:
        label = fill.get("id")
    if not isinstance(label, str) or not label:
        label = f"#{index}"
    return {
        "fill_id": label,
        "fill_index": index,
        "fill": dict(fill),
        "stages": stages,
        "lineage": lineage_result,
        "lineage_complete": lineage_complete,
        "row_trace": row_trace,
        "unresolved": unresolved,
        "missing": lineage_missing,
        "complete": complete,
    }
