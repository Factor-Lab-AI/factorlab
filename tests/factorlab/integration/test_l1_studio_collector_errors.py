"""Collector read errors expose only their public protocol code and message."""
from test_project_studio import client, open_app
from test_project_studio import original as original
from test_project_studio import workspace as workspace


def test_missing_collector_returns_controlled_not_found(workspace):
    app = open_app(workspace)
    with client(app) as studio:
        response = studio.get("/api/studio/collectors/" + "f" * 64)

    body = response.json()
    assert set(body) == {"code", "message"}
    assert (response.status_code, body["code"]) == (404, "NOT_FOUND")


def test_collector_boundary_maps_known_errors_and_redacts_unknown_errors(workspace, monkeypatch):
    from factorlab.production.collectors import CollectorError

    app = open_app(workspace)
    code = ""

    def fail(_pin):
        raise CollectorError(code)

    monkeypatch.setattr(app.state.studio.production, "collector", fail)
    cases = {
        "INVALID_SPEC": (422, "PRODUCTION_INPUT_INVALID"),
        "INVALID_SCRIPT": (422, "PRODUCTION_INPUT_INVALID"),
        "SOURCE_CONFLICT": (409, "REQUEST_CONFLICT"),
        "SOURCE_INTEGRITY": (422, "ARTIFACT_UNAVAILABLE"),
        "COLLECTION_BUSY": (422, "STATE_LOCKED"),
        "COLLECTION_FAILED": (422, "PRODUCTION_UNAVAILABLE"),
        "INVALID_OUTPUT": (422, "PRODUCTION_UNAVAILABLE"),
        "INCOMPLETE_OUTPUT": (422, "PRODUCTION_UNAVAILABLE"),
        "ARTIFACT_INTEGRITY": (422, "ARTIFACT_INTEGRITY"),
        "PRIVATE_SENTINEL /local/private/path": (422, "INVALID_REQUEST"),
    }
    with client(app) as studio:
        for code, expected in cases.items():
            response = studio.get("/api/studio/collectors/" + "f" * 64)
            assert set(response.json()) == {"code", "message"}
            assert (response.status_code, response.json()["code"]) == expected
            assert "PRIVATE_SENTINEL" not in response.text and "/local/private" not in response.text
