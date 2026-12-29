"""Artifact lineage and fill provenance trace endpoints."""
from __future__ import annotations

from starlette.testclient import TestClient

from conftest import StandInController, start_session

from factorlab.io.artifacts import Table, publish


def _missing_upstream_release(root):
    missing_sha = "0" * 64
    missing_root = {
        "kind": "dataset",
        "name": "missing_market",
        "version": "v0",
        "release_sha256": missing_sha,
        "content_sha256": "a" * 64,
    }
    fake_ref = {
        "alias": "market",
        "kind": "dataset",
        "name": "missing_market",
        "version": "v0",
        "release_sha256": missing_sha,
        "content_sha256": "a" * 64,
        "tables": ["bars"],
        "projection": None,
        "scope": None,
        "transform_sha256": None,
        "roots": [missing_root],
    }
    return publish(
        root,
        kind="factor",
        name="orphan_factor",
        version="v1",
        tables={"factor_value": Table(
            columns={"sid": "text", "value": "float64"},
            key=("sid",),
            rows=[{"sid": "AAA", "value": 0.1}],
        )},
        inputs=[fake_ref],
    )


def test_artifact_trace_returns_lineage_and_versions(app_client, release_set):
    start_session(app_client)
    start = app_client.get("/api/trace", params={"release_sha256": release_set["shas"]["strategy"]})
    assert start.status_code == 200, start.text
    body = start.json()
    assert body["root"] == release_set["shas"]["strategy"]
    nodes = {node["release_sha256"]: node for node in body["nodes"]}
    assert set(nodes) == {
        release_set["shas"]["strategy"],
        release_set["shas"]["model"],
        release_set["shas"]["factor"],
        release_set["shas"]["dataset"],
    }
    assert nodes[release_set["shas"]["strategy"]]["depth"] == 0
    assert nodes[release_set["shas"]["strategy"]]["kind"] == "strategy"
    assert nodes[release_set["shas"]["model"]]["kind"] == "model"
    assert nodes[release_set["shas"]["model"]]["depth"] == 1
    assert nodes[release_set["shas"]["factor"]]["depth"] == 1
    assert nodes[release_set["shas"]["dataset"]]["depth"] == 1
    assert all(node["available"] is True for node in body["nodes"])
    edges = {(e["from"], e["to"], e["alias"]) for e in body["edges"]}
    assert (release_set["shas"]["strategy"], release_set["shas"]["model"], "prediction") in edges
    assert (release_set["shas"]["strategy"], release_set["shas"]["factor"], "factor") in edges
    assert (release_set["shas"]["strategy"], release_set["shas"]["dataset"], "market") in edges
    assert (release_set["shas"]["model"], release_set["shas"]["factor"], "factor") in edges
    assert (release_set["shas"]["model"], release_set["shas"]["dataset"], "market") in edges
    assert (release_set["shas"]["factor"], release_set["shas"]["dataset"], "market") in edges
    assert body["missing"] == []
    assert body["artifact"]["name"] == "top2"
    assert str(release_set["root"]) not in start.text

    by_version = app_client.get(
        "/api/trace", params={"kind": "factor", "name": "mom20", "version": "v1"}
    )
    assert by_version.status_code == 200
    factor_body = by_version.json()
    assert factor_body["root"] == release_set["shas"]["factor"]
    assert {node["release_sha256"] for node in factor_body["nodes"]} == {
        release_set["shas"]["factor"], release_set["shas"]["dataset"]
    }

    missing = app_client.get("/api/trace", params={"release_sha256": "d" * 64})
    assert missing.status_code == 404 and missing.json()["code"] == "ARTIFACT_NOT_FOUND"
    bad = app_client.get("/api/trace", params={"release_sha256": "nope"})
    assert bad.status_code == 422 and bad.json()["code"] == "INVALID_QUERY"
    mixed = app_client.get(
        "/api/trace",
        params={"release_sha256": release_set["shas"]["strategy"], "kind": "strategy", "name": "top2", "version": "v1"},
    )
    assert mixed.status_code == 422 and mixed.json()["code"] == "INVALID_QUERY"


def test_artifact_trace_reports_missing_upstream(tmp_path):
    from factorlab.web.six import create_app

    root = tmp_path / "releases"
    path = _missing_upstream_release(root)
    app = create_app(root, StandInController())
    with TestClient(app) as client:
        start_session(client)
        response = client.get("/api/trace", params={"kind": "factor", "name": "orphan_factor", "version": "v1"})
        assert response.status_code == 200, response.text
        body = response.json()
        root_sha = next(node["release_sha256"] for node in body["nodes"] if node["depth"] == 0)
        assert root_sha != "0" * 64
        placeholder = next(node for node in body["nodes"] if node["available"] is False)
        assert placeholder["release_sha256"] == "0" * 64
        assert placeholder["depth"] == 1
        assert len(body["missing"]) == 1
        missing = body["missing"][0]
        assert missing["from"] == root_sha
        assert missing["alias"] == "market"
        assert missing["release_sha256"] == "0" * 64
        assert missing["reason"] == "ARTIFACT_NOT_FOUND"
        assert missing["kind"] == "dataset" and missing["name"] == "missing_market"
        assert str(tmp_path) not in response.text
        assert path.exists()


def test_fill_trace_follows_direct_ref_and_strategy_lineage(app_client, release_set, controller):
    start_session(app_client)
    controller.status_payload["fills"][0]["decision_ref"] = release_set["shas"]["strategy"]
    controller.status_payload["fills"][0]["target_id"] = "target-7"
    response = app_client.get("/api/trace/fill", params={"fill_id": "f-001"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["fill_id"] == "f-001"
    assert body["fill_index"] == 0
    assert body["fill"]["sid"] == "AAA"
    assert body["fill"]["target_id"] == "target-7"
    assert body["complete"] is True
    assert body["lineage_complete"] is True
    assert body["row_trace"] is None
    assert body["unresolved"] == [] and body["missing"] == []
    for stage, expected_sha, expected_kind in (
        ("decision", release_set["shas"]["strategy"], "strategy"),
        ("prediction", release_set["shas"]["model"], "model"),
        ("factor", release_set["shas"]["factor"], "factor"),
        ("dataset", release_set["shas"]["dataset"], "dataset"),
    ):
        refs = body["stages"][stage]
        assert refs, stage
        assert any(
            ref["release_sha256"] == expected_sha and ref["kind"] == expected_kind
            and ref["available"] is True for ref in refs
        ), stage
        assert all(ref["stage"] == stage and ref["available"] is True for ref in refs)
    assert body["lineage"]["root"] == release_set["shas"]["strategy"]
    assert len(body["lineage"]["nodes"]) == 4

    # A safe relative artifact path also resolves.
    controller.status_payload["fills"][0]["decision_ref"] = "strategy/top2/v1"
    by_path = app_client.get("/api/trace/fill", params={"fill_id": "f-001"}).json()
    assert by_path["complete"] is True
    assert by_path["stages"]["decision"][0]["release_sha256"] == release_set["shas"]["strategy"]


def test_fill_trace_uses_status_strategy_refs_fallback(app_client, release_set, controller):
    start_session(app_client)
    controller.status_payload["fills"][0] = {
        "fill_id": "f-fallback",
        "sid": "BBB",
        "decision": "d-record-not-an-artifact",
        "target_id": "target-9",
    }
    controller.status_payload["strategy_sha"] = release_set["shas"]["strategy"]
    response = app_client.get("/api/trace/fill", params={"fill_id": "f-fallback"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["complete"] is True
    assert body["lineage"]["root"] == release_set["shas"]["strategy"]
    assert body["stages"]["decision"][0]["release_sha256"] == release_set["shas"]["strategy"]
    assert body["stages"]["dataset"][0]["release_sha256"] == release_set["shas"]["dataset"]

    controller.status_payload["strategy_sha"] = None
    controller.status_payload["config"] = None
    controller.status_payload["refs"] = {
        "strategy": release_set["shas"]["strategy"],
        "model": release_set["shas"]["model"],
        "factor": release_set["shas"]["factor"],
        "dataset": release_set["shas"]["dataset"],
    }
    by_refs = app_client.get("/api/trace/fill", params={"fill_id": "f-fallback"}).json()
    assert by_refs["complete"] is True
    assert all(by_refs["stages"][stage] for stage in ("decision", "prediction", "factor", "dataset"))
    assert by_refs["lineage"]["root"] == release_set["shas"]["strategy"]


def test_fill_trace_overall_complete_also_requires_row_trace_complete(app_client, release_set, controller):
    start_session(app_client)
    fill = {
        "fill_id": "f-row",
        "sid": "AAA",
        "decision_ref": release_set["shas"]["strategy"],
        "target_id": "target-row",
    }
    controller.status_payload["fills"] = [fill]

    fill["row_trace"] = {"complete": True, "steps": ["decision", "prediction", "factor", "dataset"]}
    good = app_client.get("/api/trace/fill", params={"fill_id": "f-row"}).json()
    assert good["complete"] is True
    assert good["lineage_complete"] is True
    assert good["row_trace"] == {"complete": True, "steps": ["decision", "prediction", "factor", "dataset"]}
    assert good["fill"]["row_trace"]["complete"] is True

    fill["row_trace"] = {"complete": False, "missing": ["factor"]}
    bad = app_client.get("/api/trace/fill", params={"fill_id": "f-row"}).json()
    assert bad["complete"] is False
    assert bad["lineage_complete"] is True
    assert bad["row_trace"] == {"complete": False, "missing": ["factor"]}

    fill["row_trace"] = {"steps": ["decision"]}
    unknown = app_client.get("/api/trace/fill", params={"fill_id": "f-row"}).json()
    assert unknown["complete"] is False and unknown["lineage_complete"] is True
    assert unknown["row_trace"] == {"steps": ["decision"]}

    fill["decision_ref"] = "e" * 64
    fill["row_trace"] = {"complete": True}
    lineage_gap = app_client.get("/api/trace/fill", params={"fill_id": "f-row"}).json()
    assert lineage_gap["complete"] is False
    assert lineage_gap["lineage_complete"] is False
    assert lineage_gap["row_trace"] == {"complete": True}


def test_fill_trace_incomplete_refs_and_lookup_errors(app_client, controller):
    start_session(app_client)
    unknown = "e" * 64
    controller.status_payload["fills"] = [
        {"fill_id": "f-gap", "sid": "CCC", "decision_ref": unknown, "target_id": "t-gap"},
        {"id": "f-by-id", "sid": "DDD"},
    ]
    controller.status_payload["config"] = None
    controller.status_payload["strategy_sha"] = None
    controller.status_payload["refs"] = None
    gap = app_client.get("/api/trace/fill", params={"fill_id": "f-gap"})
    assert gap.status_code == 200
    body = gap.json()
    assert body["complete"] is False
    assert body["lineage"] is None
    assert body["stages"]["decision"][0]["available"] is False
    assert body["stages"]["decision"][0]["release_sha256"] == unknown
    assert body["unresolved"][0]["release_sha256"] == unknown
    assert body["stages"]["prediction"] == [] and body["stages"]["factor"] == []

    by_index = app_client.get("/api/trace/fill", params={"fill_index": 1})
    assert by_index.status_code == 200
    assert by_index.json()["fill_id"] == "f-by-id"
    by_id_alias = app_client.get("/api/trace/fill", params={"fill_id": "f-by-id"})
    assert by_id_alias.status_code == 200 and by_id_alias.json()["fill_index"] == 1

    assert app_client.get("/api/trace/fill", params={"fill_id": "nope"}).status_code == 404
    assert app_client.get("/api/trace/fill", params={"fill_index": 5}).status_code == 404
    not_found = app_client.get("/api/trace/fill", params={"fill_index": 5})
    assert not_found.json()["code"] == "FILL_NOT_FOUND"
    for params in (
        {},
        {"fill_id": "f-gap", "fill_index": 0},
        {"fill_index": -1},
        {"fill_index": "x"},
        {"fill_id": ""},
        {"sql": "SELECT 1"},
    ):
        bad = app_client.get("/api/trace/fill", params=params)
        assert bad.status_code == 422, params
        assert bad.json()["code"] == "INVALID_QUERY"

    controller.status_error = RuntimeError("secret /tmp/trace")
    failed = app_client.get("/api/trace/fill", params={"fill_index": 0})
    assert failed.status_code == 502 and failed.json()["code"] == "CONTROLLER_ERROR"
    assert "secret" not in failed.text

    controller.status_error = None
    controller.status_payload = {}
    none_fill = app_client.get("/api/trace/fill", params={"fill_index": 0})
    assert none_fill.status_code == 404 and none_fill.json()["code"] == "FILL_NOT_FOUND"
