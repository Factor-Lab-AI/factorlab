"""Local management integrity under mixed provenance, controller faults and file replacement."""

from __future__ import annotations

import shutil

import pytest
from conftest import start_session, valid_start_payload

from factorlab.io.artifacts import Table, describe, publish
from factorlab.web.six.artifacts import load_catalog, read_table_page
from factorlab.web.six.errors import SixError
from factorlab.web.six.sessions import SessionStore


def _trace(client):
    start_session(client)
    response = client.get("/api/trace/fill", params={"fill_index": 0})
    assert response.status_code == 200, response.text
    return response.json()


def test_dataset_cannot_impersonate_decision_prediction_or_factor(app_client, controller, release_set):
    sha = release_set["shas"]["dataset"]
    controller.status_payload = {
        "fills": [
            {"sid": "AAA", "decision_ref": sha, "model_ref": sha, "factor_ref": sha, "dataset_ref": sha}
        ]
    }
    result = _trace(app_client)
    assert result["complete"] is result["lineage_complete"] is False
    assert result["fill_id"] == "#0"
    assert {item["stage"] for item in result["unresolved"]} == {"decision", "prediction", "factor"}
    assert all(
        not item["available"] and item["reason"] == "STAGE_KIND_MISMATCH"
        for item in result["unresolved"]
    )
    assert result["stages"]["dataset"][0]["available"] is True


@pytest.mark.parametrize("selector", ["sha", "path", "triple", "declared_kind"])
def test_valid_strategy_ancestry_never_masks_a_mistyped_fill_reference(
    app_client, controller, release_set, selector
):
    shas = release_set["shas"]
    wrong = {
        "sha": shas["dataset"],
        "path": "dataset/demo_daily/2026.1",
        "triple": {"kind": "dataset", "name": "demo_daily", "version": "2026.1"},
        "declared_kind": {"kind": "dataset", "release_sha256": shas["model"]},
    }
    controller.status_payload = {
        "strategy_sha": shas["strategy"],
        "fills": [
            {"fill_id": "f", "refs": {"prediction": wrong[selector]}, "row_trace": {"complete": True}}
        ],
    }
    result = _trace(app_client)
    assert result["lineage"]["root"] == shas["strategy"]
    assert result["lineage"]["missing"] == []
    assert result["complete"] is result["lineage_complete"] is False
    (bad,) = result["unresolved"]
    assert (bad["stage"], bad["source"], bad["reason"]) == ("prediction", "fill", "STAGE_KIND_MISMATCH")


def test_malformed_status_ref_cannot_hide_behind_prior_duplicate_sha(
    app_client, controller, release_set
):
    shas = release_set["shas"]
    controller.status_payload = {
        "strategy_sha": shas["strategy"],
        "fills": [{"fill_id": "f", "trace": [{"factor_ref": shas["factor"]}]}],
        "refs": [{"stage": "factor", "kind": "model", "release_sha256": shas["factor"]}],
    }
    result = _trace(app_client)
    assert result["complete"] is False
    assert result["unresolved"][0]["source"] == "status"


def test_nested_trace_selectors_resolve_unambiguous_versions_and_report_missing(
    app_client, controller, release_set
):
    shas = release_set["shas"]
    controller.status_payload = {
        "fills": [
            {
                "trace": [
                    {"strategy_ref": {"kind": "strategy", "name": "top2", "version": "v1"}},
                    {"factors": [shas["factor"], {"kind": "factor", "name": "gone", "version": "v4"}]},
                ]
            }
        ],
        "refs": [
            None,
            {"stage": "prediction", "kind": "model", "release_sha256": shas["model"]},
            {"kind": "dataset", "release_sha256": shas["dataset"]},
            {"kind": "unknown"},
        ],
    }
    result = _trace(app_client)
    assert result["complete"] is False
    assert result["stages"]["decision"][0]["source"] == "fill"
    assert result["stages"]["prediction"][0]["source"] == "status"
    assert result["stages"]["dataset"][0]["source"] == "status"
    assert [item["name"] for item in result["unresolved"]] == ["gone"]
    controller.status_payload.update(
        fills=[{"fill_id": "f"}], refs={"kind": "strategy", "release_sha256": shas["strategy"]}
    )
    assert _trace(app_client)["complete"] is True


def test_stale_catalog_does_not_silently_serve_a_replacement_release(release_set):
    catalog = load_catalog(release_set["root"])
    selected = catalog.resolve(release_sha256=release_set["shas"]["dataset"])
    selected.path.rename(selected.path.with_name("backed-up"))
    shutil.copytree(release_set["paths"]["dataset_v2"], selected.path)
    with pytest.raises(SixError) as error:
        read_table_page(selected, "bars", page=1, page_size=3)
    assert (error.value.code, error.value.status) == ("ARTIFACT_UNAVAILABLE", 503)
    assert str(selected.path) not in str(error.value)


def test_multiple_valid_same_name_versions_require_explicit_digest(app_client, release_set):
    start_session(app_client)
    root = release_set["root"]
    shutil.copytree(release_set["paths"]["dataset"], root / "archive" / "same")
    copy = publish(
        root / "independent",
        kind="dataset",
        name="demo_daily",
        version="2026.1",
        tables={
            "bars": Table({"sid": "text", "raw": "blob"}, ["sid"], [{"sid": "A", "raw": b"\xff\x00"}])
        },
    )
    params = {"kind": "dataset", "name": "demo_daily", "version": "2026.1"}
    assert app_client.get("/api/artifacts", params=params).json()["total"] == 2
    ambiguous = app_client.get("/api/artifacts/detail", params=params)
    assert ambiguous.status_code == 409 and ambiguous.json()["code"] == "ARTIFACT_AMBIGUOUS"
    response = app_client.get(
        "/api/artifacts/table",
        params={"release_sha256": describe(copy)["release_sha256"], "table": "bars"},
    )
    assert response.json()["items"] == [{"sid": "A", "raw": "0xff00"}]


def test_malformed_origins_never_reach_controller(app_client, controller):
    session = start_session(app_client)
    for field, values in {
        "Origin": [
            "http://[",
            "ftp://testserver",
            "http://user@testserver",
            "http://testserver/path",
            "http://",
        ],
        "Referer": ["http://[", "file:///demo"],
    }.items():
        for value in values:
            response = app_client.post(
                "/api/simulation/commands",
                headers={session["header"]: session["csrf"], field: value},
                json={"command_id": "test", "action": "start", "payload": valid_start_payload()},
            )
            assert response.status_code == 403 and response.json()["code"] == "ORIGIN_REJECTED"
    assert controller.command_calls == []


def test_evicted_sessions_are_no_longer_authorized():
    sessions = SessionStore(max_sessions=2)
    kept, session = sessions.create()
    old, _ = sessions.create()
    assert sessions.get(kept) == session
    new, _ = sessions.create()
    assert sessions.get(old) is None and sessions.get(new) and sessions.get(kept)


def test_unserializable_and_nonboolean_receipts_are_never_recorded_as_success(app_client, controller):
    session = start_session(app_client)
    command = "/api/simulation/commands"
    controller.command_results.extend([{"ok": True, "cash": float("nan")}, {"ok": 1}])
    for i in range(2):
        response = app_client.post(
            command,
            headers={session["header"]: session["csrf"]},
            json={"command_id": f"invalid-{i}", "action": "pause", "payload": {}},
        )
        assert response.status_code == 502
        assert response.json()["code"] == "CONTROLLER_INVALID_RESPONSE"
    audit = app_client.get(command).json()["items"]
    assert len(audit) == 2
    assert all(
        item["status"] == "failed" and item["error_code"] == "CONTROLLER_INVALID_RESPONSE"
        for item in audit
    )
