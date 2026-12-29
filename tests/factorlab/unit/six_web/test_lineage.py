"""Independent review tests for the delegated artifact lineage module."""
from __future__ import annotations

import copy
import hashlib
import json

import pytest

from factorlab.web.six.lineage import LineageError, build_lineage


def sha(tag: str) -> str:
    return hashlib.sha256(tag.encode()).hexdigest()


def node_manifest(sha_value: str, *, kind: str = "dataset", name: str = "demo", version: str = "v1", inputs=None):
    manifest = {"kind": kind, "name": name, "version": version, "release_sha256": sha_value}
    if inputs is not None:
        manifest["inputs"] = inputs
    return manifest


def ref(target: str, alias: str = "in", **extra):
    value = {
        "alias": alias,
        "kind": "dataset",
        "name": "upstream",
        "version": "v1",
        "release_sha256": target,
    }
    value.update(extra)
    return value


def test_linear_chain_nodes_edges_and_metadata():
    d, f, s = sha("d"), sha("f"), sha("s")
    artifacts = {
        d: node_manifest(d, kind="dataset", name="bars"),
        f: node_manifest(f, kind="factor", name="mom20", inputs=[ref(d, "market", tables=["bars"])]),
        s: node_manifest(s, kind="strategy", name="top2", inputs=[ref(f, "factor", projection={"columns": ["value"]})]),
    }
    before = copy.deepcopy(artifacts)
    result = build_lineage(artifacts, s)
    assert result["root"] == s
    assert [(n["release_sha256"], n["depth"], n["available"]) for n in result["nodes"]] == [
        (s, 0, True), (f, 1, True), (d, 2, True)
    ]
    assert [e["alias"] for e in result["edges"]] == ["factor", "market"]
    assert result["edges"][0]["projection"] == {"columns": ["value"]}
    assert result["edges"][1]["tables"] == ["bars"]
    assert result["missing"] == []
    assert artifacts == before
    json.dumps(result, allow_nan=False)


def test_diamond_dependency_is_not_cycle_and_depth_is_shortest():
    d, f, m, s = sha("d"), sha("f"), sha("m"), sha("s")
    artifacts = {
        d: node_manifest(d),
        f: node_manifest(f, inputs=[ref(d, "market")]),
        m: node_manifest(m, inputs=[ref(d, "market"), ref(f, "factor")]),
        s: node_manifest(s, inputs=[ref(d, "market"), ref(f, "factor"), ref(m, "prediction")]),
    }
    result = build_lineage(artifacts, s)
    nodes = {n["release_sha256"]: n for n in result["nodes"]}
    assert len(result["nodes"]) == 4
    assert nodes[d]["depth"] == 1 and nodes[f]["depth"] == 1 and nodes[m]["depth"] == 1
    assert len([e for e in result["edges"] if e["to"] == d]) == 3
    assert result["missing"] == []


def test_missing_and_invalid_refs_are_reported_per_reference():
    root = sha("root")
    absent = "0" * 64
    artifacts = {
        root: node_manifest(root, inputs=[
            ref(absent, "a", kind="dataset", name="lost", version="v9"),
            ref(absent, "b", kind="dataset", name="lost2", version="v8"),
            {"alias": "bad-sha", "release_sha256": "UPPER"},
            "not-a-mapping",
            {"alias": "", "release_sha256": sha("known-not-declared")},
        ])
    }
    result = build_lineage(artifacts, root)
    assert len(result["nodes"]) == 2
    placeholder = result["nodes"][1]
    assert placeholder["release_sha256"] == absent and placeholder["available"] is False
    assert placeholder["depth"] == 1
    assert placeholder["name"] == "lost"
    assert [(m["alias"], m["reason"], m["release_sha256"]) for m in result["missing"]] == [
        ("a", "ARTIFACT_NOT_FOUND", absent),
        ("b", "ARTIFACT_NOT_FOUND", absent),
        ("bad-sha", "INVALID_INPUT_REF", ""),
        ("", "INVALID_INPUT_REF", ""),
        ("", "INVALID_INPUT_REF", sha("known-not-declared")),
    ]
    assert len(result["edges"]) == 2


def test_cycle_depth_and_manifest_errors():
    a, b, c = sha("a"), sha("b"), sha("c")
    cycling = {
        a: node_manifest(a, inputs=[ref(b, "b")]),
        b: node_manifest(b, inputs=[ref(a, "a")]),
    }
    with pytest.raises(LineageError) as info:
        build_lineage(cycling, a)
    assert info.value.code == "LINEAGE_CYCLE"

    chain = {
        a: node_manifest(a, inputs=[ref(b, "b")]),
        b: node_manifest(b, inputs=[ref(c, "c")]),
        c: node_manifest(c),
    }
    assert len(build_lineage(chain, a, max_depth=2)["nodes"]) == 3
    with pytest.raises(LineageError) as info:
        build_lineage(chain, a, max_depth=1)
    assert info.value.code == "LINEAGE_TOO_DEEP"
    with pytest.raises(LineageError) as info:
        build_lineage(chain, a, max_depth=True)
    assert info.value.code == "INVALID_ARGUMENT"
    with pytest.raises(LineageError) as info:
        build_lineage(chain, "missing")
    assert info.value.code == "ARTIFACT_NOT_FOUND"

    broken = {**chain, c: {**node_manifest(c), "release_sha256": "f" * 64}}
    with pytest.raises(LineageError) as info:
        build_lineage(broken, a)
    assert info.value.code == "INVALID_MANIFEST"

    # An unreachable malformed manifest must not affect traversal.
    unreachable = {**chain, "bad": {"kind": "dataset"}}
    assert build_lineage(unreachable, a)["root"] == a


def test_metadata_is_deep_copied_and_unserializable_values_fall_back():
    root, child = sha("root"), sha("child")
    nested = {"columns": ["value"], "nested": {"k": [1, 2]}}
    artifacts = {
        root: node_manifest(root, inputs=[
            ref(child, "ok", tables=nested, projection={"p": [1]}, scope="full"),
            ref(child, "weird", tables=object(), projection=object(), scope=float("nan")),
        ]),
        child: node_manifest(child),
    }
    result = build_lineage(artifacts, root)
    ok_edge, weird_edge = result["edges"]
    assert ok_edge["tables"] == {"columns": ["value"], "nested": {"k": [1, 2]}}
    assert weird_edge["tables"] == []
    assert weird_edge["projection"] is None and weird_edge["scope"] is None
    nested["columns"].append("mutated")
    assert ok_edge["tables"] == {"columns": ["value"], "nested": {"k": [1, 2]}}
    json.dumps(result, allow_nan=False)
