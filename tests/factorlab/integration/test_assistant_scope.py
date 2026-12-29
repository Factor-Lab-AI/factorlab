"""Scope selection uses the project's catalog and the exact frozen replay plan."""

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_project_studio import client, job, open_app, original, send, workspace

# Pytest discovers these shared synthetic fixtures from each test module.
__all__ = ["original", "workspace"]

URL = "/api/studio/assistant"
LAYERS = {"L2": "factors", "L3": "models", "L4": "strategies", "L5": "replay"}


def meta(c, layer="L2", **fields):
    r = c.get(URL, params={"layer": layer, **fields})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("layer,slug", LAYERS.items())
def test_projected_inputs_and_skill_binding(workspace, monkeypatch, layer, slug):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    app = open_app(workspace)
    with client(app) as c:
        data = meta(c, layer)
        options = c.get("/api/studio/options").json()
        skill = "factorlab-" + slug
        md = Path(__file__).resolve().parents[3] / "skills" / skill / "SKILL.md"
        assert data["skill"] == {"name": skill, "sha256": hashlib.sha256(md.read_bytes()).hexdigest()}
        assert data["layer"] == layer and data["run_id"] == options["run_id"]
        assert data["source"] == data["source_name"] == ""
        assert data["calls_enabled"] is False and len(data["binding"]) == 64
        assert data["local"]["models"] == [{"id": "local-rules", "efforts": []}]
        assert meta(c, layer, target=data["target"]) == data
        assert (
            c.get(URL, params={"layer": layer, "target": "foreign"}).json()["code"] == "ASSISTANT_SCOPE"
        )
        if layer != "L5":
            assert data["catalog"] == options["catalog"][layer] and data["plans"] == []
            assert data["target"] == data["catalog"][0]["id"]
            assert data["initial"] == job(
                layer=layer, plugin=data["target"], name=data["initial"]["name"]
            )
        else:
            assert data["catalog"] == [] and data["plans"] == c.get("/api/studio/plans").json()
            plan = data["plans"][0]
            assert data["target"] == plan["strategy"] and data["initial"]["frequency"] == "1d"
            assert all(data["initial"][k] == v for k, v in plan.items() if k != "timezone")
            assert data["initial"]["mode"] == "replay"
        assert not c.get("/api/studio/records").json()


def test_calls_enabled_metadata_defaults_on_and_explicit_zero_disables(workspace, monkeypatch):
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS", raising=False)
    monkeypatch.delenv("FACTORLAB_DEMO_AGENT_DIRS", raising=False)
    with client(open_app(workspace)) as c:
        assert meta(c, "L2")["calls_enabled"] is True
        assert c.get("/api/studio/production").json()["calls_enabled"] is True
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    with client(open_app(workspace)) as c:
        assert meta(c, "L2")["calls_enabled"] is False
        assert c.get("/api/studio/production").json()["calls_enabled"] is False


def test_existing_job_copies_inputs_without_hand_off_or_permission(workspace):
    app = open_app(workspace)
    with client(app) as c:
        roles = dict.fromkeys(("lead", "researcher", "engineer", "reviewer", "analyst"), "manual")
        design = {
            "version": 2,
            "mode": "explore",
            "hypothesis": "private note",
            "formula": "",
            "roles": roles,
            "max_calls": 0,
            "role_limits": {},
        }
        cfg = job(params={"plugin": "drift", "lookback": 8}, seed=73, name="Untouched")
        src = send(c, cfg | {"design": design})["run_id"]
        data = meta(c, source=src)
        assert data["source"] == src and data["source_name"] == cfg["name"]
        assert data["initial"] == cfg | {"name": data["initial"]["name"]}
        assert data["initial"]["name"] != cfg["name"]
        assert "private note" not in str(data) and "roles" not in str(data)
        assert data["binding"] != meta(c)["binding"]
        assert c.get(URL, params={"layer": "L3", "source": src}).json()["code"] == "ASSISTANT_SCOPE"
        assert len(c.get("/api/studio/jobs").json()) == 1


def test_simulation_uses_starting_settings_only(workspace):
    app = open_app(workspace)
    with client(app) as c:
        cfg = meta(c, "L5")["initial"] | {
            "name": "Source",
            "mode": "daily",
            "initial_cash": 4321,
            "fee_bps": 8,
            "slippage_bps": 1,
            "symbols": ["A", "C"],
        }
        src = send(c, cfg, resource="books")["account_id"]
        data = meta(c, "L5", source=src)
        assert data["source_name"] == cfg["name"] and data["source"] == src
        assert data["initial"] == cfg | {"name": data["initial"]["name"]}
        assert data["initial"]["name"] != cfg["name"]
        assert not {"cash", "positions", "fills", "nav", "account_id"}.intersection(data["initial"])
        assert len(c.get("/api/studio/books").json()) == 1


def test_no_implicit_context_or_scope_fallback(workspace):
    app = open_app(workspace)
    with TestClient(app, base_url="http://127.0.0.1") as anon:
        assert anon.get(URL + "?layer=L2").status_code == 401
        anon.get("/api/session")
        assert anon.post(URL, json={}).status_code == 403
    with client(app) as c:
        for layer in LAYERS:
            for source in ("missing", "../../etc"):
                assert (
                    c.get(URL, params={"layer": layer, "source": source}).json()["code"]
                    == "ASSISTANT_SCOPE"
                )
        for query in ("", "?layer=L1", "?layer=L6"):
            assert c.get(URL + query).json()["code"] == "ASSISTANT_SCOPE"
        for query in ("?layer=L3&layer=L4", "?layer=L5&sql=select"):
            assert c.get(URL + query).json()["code"] == "INVALID_QUERY"
        for layer in LAYERS:
            if layer == "L5":
                app.state.studio.plans = []
            else:
                app.state.studio.options["catalog"][layer] = []
            assert c.get(URL, params={"layer": layer}).json()["code"] == "ASSISTANT_SCOPE"


def test_sources_incompatible_with_script_or_daily_editor_fail_before_generation(workspace):
    app = open_app(workspace)
    with client(app) as c:
        m = meta(c, "L5")
        for index, (change, error) in enumerate(
            [
                ({"fee_bps": 10000}, "INVALID_PLAN"),
                ({"initial_cash": 2**53}, "INVALID_PLAN"),
                ({"timezone": "Asia/Shanghai", "mode": "daily"}, "ASSISTANT_SCOPE"),
                ({"start": m["initial"]["start"] + "T00:01:00Z"}, "ASSISTANT_SCOPE"),
            ]
        ):
            source = send(c, m["initial"] | change, resource="books", key=f"seed{index}")["account_id"]
            response = c.get(URL, params={"layer": "L5", "source": source})
            assert response.status_code == 422 and response.json()["code"] == error
        source = send(c, job(seed=2**53), key="large")["run_id"]
        assert c.get(URL, params={"layer": "L2", "source": source}).json()["code"] == "INVALID_CONFIG"
        manual = send(
            c,
            {"name": "Handoff", "provider": "MANUAL", "model": "human", "mode": "manual"},
            action="save",
            resource="profiles",
            key="manual",
        )["id"]
        old = job(profile_id=manual, params={"plugin": "drift", "lookback": 5}, budget=2, candidates=2)
        source = send(c, old, key="handoff")["run_id"]
        response = c.get(URL, params={"layer": "L2", "source": source})
        assert response.status_code == 422 and response.json()["code"] == "SEARCH_SPACE_EXHAUSTED"
        assert all(x["resource"] != "assistant" for x in c.get("/api/studio/records").json())
