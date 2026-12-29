"""Artifact workspaces, version selection, pagination and read-only tables."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from starlette.testclient import TestClient

from conftest import start_session

from factorlab.io.artifacts import Table, publish


def _tree_digest(root: Path) -> dict[str, str]:
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def test_workspaces_lists_six_areas_with_versions_and_counts(app_client, release_set):
    start_session(app_client)
    response = app_client.get("/api/workspaces")
    assert response.status_code == 200, response.text
    body = response.json()
    workspaces = body["workspaces"]
    assert [item["id"] for item in workspaces] == ["data", "factor", "model", "strategy", "simulation", "trace"]
    assert [item["title"] for item in workspaces] == ["数据", "因子", "模型", "策略", "模拟", "任务与追溯"]
    by_id = {item["id"]: item for item in workspaces}
    assert by_id["data"]["kind"] == "dataset"
    assert by_id["data"]["count"] == 2
    assert by_id["data"]["names"] == ["demo_daily"]
    assert by_id["data"]["versions"] == ["2026.1", "2026.2"]
    assert by_id["factor"]["count"] == 1 and by_id["factor"]["versions"] == ["v1"]
    assert by_id["model"]["count"] == 1
    assert by_id["strategy"]["count"] == 1
    assert by_id["simulation"]["count"] == 1
    assert by_id["trace"]["kind"] is None
    assert by_id["trace"]["count"] == 0
    assert body["diagnostics"] == []
    assert str(release_set["root"]) not in response.text


def test_artifact_listing_filters_paginates_and_rejects_bad_queries(app_client, release_set):
    start_session(app_client)
    everything = app_client.get("/api/artifacts", params={"page_size": 100})
    assert everything.status_code == 200
    data = everything.json()
    assert data["page"] == 1 and data["page_size"] == 100
    assert data["total"] == 6
    kinds = [item["kind"] for item in data["items"]]
    assert kinds == ["dataset", "dataset", "factor", "model", "strategy", "simulation"]
    assert data["items"][0]["release_sha256"] == release_set["shas"]["dataset"]
    assert data["items"][0]["tables"] == ["bars"]
    assert data["items"][1]["release_sha256"] == release_set["shas"]["dataset_v2"]
    assert str(release_set["root"]) not in everything.text

    first_page = app_client.get("/api/artifacts", params={"kind": "dataset", "page": 1, "page_size": 1}).json()
    assert first_page["total"] == 2 and len(first_page["items"]) == 1
    assert first_page["items"][0]["version"] == "2026.1"
    second_page = app_client.get("/api/artifacts", params={"kind": "dataset", "page": 2, "page_size": 1}).json()
    assert second_page["items"][0]["version"] == "2026.2"
    beyond = app_client.get("/api/artifacts", params={"kind": "dataset", "page": 9, "page_size": 1}).json()
    assert beyond["total"] == 2 and beyond["items"] == []

    by_name = app_client.get("/api/artifacts", params={"name": "mom20"}).json()
    assert by_name["total"] == 1 and by_name["items"][0]["kind"] == "factor"
    by_version = app_client.get("/api/artifacts", params={"version": "2026.2"}).json()
    assert by_version["total"] == 1 and by_version["items"][0]["kind"] == "dataset"
    by_sha = app_client.get("/api/artifacts", params={"release_sha256": release_set["shas"]["model"]}).json()
    assert by_sha["total"] == 1 and by_sha["items"][0]["name"] == "rank_linear"
    unknown_sha = app_client.get("/api/artifacts", params={"release_sha256": "0" * 64}).json()
    assert unknown_sha["total"] == 0 and unknown_sha["items"] == []

    for params in (
        {"page": 0},
        {"page_size": 0},
        {"page_size": 101},
        {"page": "abc"},
        {"kind": "holdout"},
        {"sql": "SELECT * FROM bars"},
        {"release_sha256": "not-a-sha"},
    ):
        response = app_client.get("/api/artifacts", params=params)
        assert response.status_code == 422, (params, response.text)
        assert response.json()["code"] == "INVALID_QUERY"
    duplicate = app_client.get("/api/artifacts?kind=dataset&kind=dataset")
    assert duplicate.status_code == 422
    assert duplicate.json()["code"] == "INVALID_QUERY"


def test_artifact_detail_exposes_public_manifest_without_local_paths(app_client, release_set):
    start_session(app_client)
    release = release_set["shas"]["dataset"]
    response = app_client.get("/api/artifacts/detail", params={"release_sha256": release})
    assert response.status_code == 200, response.text
    artifact = response.json()["artifact"]
    assert artifact["release_sha256"] == release
    assert artifact["kind"] == "dataset"
    assert artifact["name"] == "demo_daily"
    assert artifact["version"] == "2026.1"
    assert artifact["protocol"] == "factorlab.artifact/1"
    assert artifact["producer"] == {"id": "synthetic_feed", "version": "1.0"}
    assert artifact["quality"]["limits"] == ["synthetic"]
    assert artifact["capabilities"] == ["daily_close"]
    assert artifact["tables"][0]["name"] == "bars"
    assert artifact["tables"][0]["role"] == "market_bar"
    assert [column["name"] for column in artifact["tables"][0]["columns"]] == [
        "sid", "bar_end", "available_at", "close"
    ]
    assert artifact["inputs"] == []
    assert str(release_set["root"]) not in response.text

    factor = app_client.get(
        "/api/artifacts/detail",
        params={"kind": "factor", "name": "mom20", "version": "v1"},
    )
    assert factor.status_code == 200
    factor_artifact = factor.json()["artifact"]
    assert factor_artifact["release_sha256"] == release_set["shas"]["factor"]
    assert factor_artifact["inputs"][0]["alias"] == "market"
    assert factor_artifact["inputs"][0]["release_sha256"] == release_set["shas"]["dataset"]
    assert factor_artifact["inputs"][0]["tables"] == ["bars"]
    assert factor_artifact["roots"][0]["release_sha256"] == release_set["shas"]["dataset"]

    missing = app_client.get("/api/artifacts/detail", params={"release_sha256": "a" * 64})
    assert missing.status_code == 404 and missing.json()["code"] == "ARTIFACT_NOT_FOUND"
    unknown_version = app_client.get(
        "/api/artifacts/detail",
        params={"kind": "dataset", "name": "demo_daily", "version": "2099.1"},
    )
    assert unknown_version.status_code == 404 and unknown_version.json()["code"] == "ARTIFACT_NOT_FOUND"
    ambiguous = app_client.get("/api/artifacts/detail", params={"kind": "dataset", "name": "demo_daily"})
    assert ambiguous.status_code == 422 and ambiguous.json()["code"] == "INVALID_QUERY"
    mixed = app_client.get(
        "/api/artifacts/detail",
        params={"release_sha256": release, "kind": "dataset", "name": "demo_daily", "version": "2026.1"},
    )
    assert mixed.status_code == 422 and mixed.json()["code"] == "INVALID_QUERY"
    bad_sha = app_client.get("/api/artifacts/detail", params={"release_sha256": "xyz"})
    assert bad_sha.status_code == 422 and bad_sha.json()["code"] == "INVALID_QUERY"


def test_table_paging_is_deterministic_allowlisted_and_read_only(app_client, release_set):
    start_session(app_client)
    root = release_set["root"]
    before = _tree_digest(root)
    release = release_set["shas"]["dataset"]

    page1 = app_client.get(
        "/api/artifacts/table",
        params={"release_sha256": release, "table": "bars", "page": 1, "page_size": 5},
    )
    assert page1.status_code == 200, page1.text
    body = page1.json()
    assert body["release_sha256"] == release
    assert body["table"] == "bars"
    assert body["page"] == 1 and body["page_size"] == 5 and body["total"] == 12
    assert body["columns"] == ["sid", "bar_end", "available_at", "close"]
    assert body["key"] == ["sid", "bar_end", "available_at"]
    assert len(body["items"]) == 5
    assert [row["sid"] for row in body["items"]] == ["AAA"] * 3 + ["BBB"] * 2
    assert body["items"][0]["bar_end"] == "2026-01-05T21:00:00.000000Z"
    assert body["items"][0]["close"] == 100.0

    page3 = app_client.get(
        "/api/artifacts/table",
        params={"release_sha256": release, "table": "bars", "page": 3, "page_size": 5},
    ).json()
    assert len(page3["items"]) == 2
    assert page3["items"][-1]["sid"] == "DDD"

    subset = app_client.get(
        "/api/artifacts/table",
        params={"release_sha256": release, "table": "bars", "columns": "sid,close", "page_size": 2},
    ).json()
    assert subset["columns"] == ["sid", "close"]
    assert list(subset["items"][0].keys()) == ["sid", "close"]

    for columns in ("sid,sid", "sid,missing", "", "sid,"):
        bad = app_client.get(
            "/api/artifacts/table",
            params={"release_sha256": release, "table": "bars", "columns": columns},
        )
        assert bad.status_code == 422, columns
        assert bad.json()["code"] in {"INVALID_COLUMNS", "INVALID_QUERY"}

    for table in ("input_ref", "root_ref", "sqlite_master", "no_such_table", "bars;DROP TABLE bars"):
        missing_table = app_client.get(
            "/api/artifacts/table",
            params={"release_sha256": release, "table": table},
        )
        assert missing_table.status_code == 404, table
        assert missing_table.json()["code"] == "TABLE_NOT_FOUND"

    assert app_client.get(
        "/api/artifacts/table", params={"release_sha256": release, "page_size": 5}
    ).json()["code"] == "INVALID_QUERY"
    unknown_param = app_client.get(
        "/api/artifacts/table",
        params={"release_sha256": release, "table": "bars", "sql": "SELECT 1"},
    )
    assert unknown_param.status_code == 422 and unknown_param.json()["code"] == "INVALID_QUERY"
    unknown_artifact = app_client.get(
        "/api/artifacts/table", params={"release_sha256": "b" * 64, "table": "bars"}
    )
    assert unknown_artifact.status_code == 404
    assert unknown_artifact.json()["code"] == "ARTIFACT_NOT_FOUND"
    assert str(root) not in page1.text and str(root) not in body.__repr__()

    after = _tree_digest(root)
    assert after == before
    assert not any(name.endswith(("-wal", "-shm", "-journal")) for name in after)


def test_empty_root_and_manifest_failures_are_reported_without_paths(tmp_path):
    from factorlab.web.six import create_app
    from conftest import StandInController

    missing_root = tmp_path / "absent-releases"
    app = create_app(missing_root, StandInController())
    with TestClient(app) as client:
        start_session(client)
        workspaces = client.get("/api/workspaces")
        assert workspaces.status_code == 200
        assert all(item["count"] == 0 for item in workspaces.json()["workspaces"])
        assert workspaces.json()["diagnostics"] == []
        listing = client.get("/api/artifacts").json()
        assert listing["total"] == 0 and listing["items"] == []
        assert client.get(
            "/api/artifacts/detail", params={"release_sha256": "c" * 64}
        ).status_code == 404
        assert not missing_root.exists()

    root = tmp_path / "releases"
    root.mkdir()
    publish(
        root,
        kind="dataset",
        name="good",
        version="v1",
        tables={"bars": Table(
            columns={"sid": "text", "close": "float64"},
            key=("sid",),
            rows=[{"sid": "AAA", "close": 1.5}],
        )},
    )
    tampered = publish(
        root,
        kind="dataset",
        name="tampered",
        version="v1",
        tables={"bars": Table(
            columns={"sid": "text", "close": "float64"},
            key=("sid",),
            rows=[{"sid": "AAA", "close": 2.5}],
        )},
    )
    (tampered / "artifact.sqlite").write_bytes((tampered / "artifact.sqlite").read_bytes() + b"x")
    broken = root / "dataset" / "broken" / "v1"
    broken.mkdir(parents=True)
    (broken / "manifest.json").write_text("{not json", encoding="utf-8")

    outside = tmp_path / "outside"
    outside_release = publish(
        outside,
        kind="dataset",
        name="outside",
        version="v1",
        tables={"bars": Table(
            columns={"sid": "text", "close": "float64"},
            key=("sid",),
            rows=[{"sid": "AAA", "close": 3.5}],
        )},
    )
    link = root / "dataset" / "linked" / "v1"
    link.parent.mkdir(parents=True)
    link.symlink_to(outside_release, target_is_directory=True)

    app = create_app(root, StandInController())
    with TestClient(app) as client:
        start_session(client)
        workspaces = client.get("/api/workspaces")
        assert workspaces.status_code == 200
        body = workspaces.json()
        by_id = {item["id"]: item for item in body["workspaces"]}
        assert by_id["data"]["names"] == ["good"]
        assert by_id["data"]["count"] == 1
        codes = sorted(item["code"] for item in body["diagnostics"])
        assert "INVALID_RELEASE" in codes
        assert "FILE_MISMATCH" in codes
        diagnostic_names = {item.get("name") for item in body["diagnostics"]}
        assert {"tampered", "broken"} <= diagnostic_names
        assert "outside" not in diagnostic_names
        assert str(tmp_path) not in workspaces.text
        listing = client.get("/api/artifacts", params={"kind": "dataset"}).json()
        assert [item["name"] for item in listing["items"]] == ["good"]
        assert str(tmp_path) not in json.dumps(listing, ensure_ascii=False)

        added = publish(
            root,
            kind="factor",
            name="late_factor",
            version="v1",
            tables={"factor_value": Table(
                columns={"sid": "text", "value": "float64"},
                key=("sid",),
                rows=[{"sid": "AAA", "value": 0.1}],
            )},
        )
        assert added.exists()
        refreshed = client.get("/api/workspaces").json()
        by_id = {item["id"]: item for item in refreshed["workspaces"]}
        assert by_id["factor"]["count"] == 1 and by_id["factor"]["names"] == ["late_factor"]
        assert client.get("/api/artifacts/table", params={
            "kind": "dataset", "name": "good", "version": "v1", "table": "bars"
        }).json()["total"] == 1
