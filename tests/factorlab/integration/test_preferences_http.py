"""HTTP ports: first-upgrade migration, project preferences GET/PUT and existing saves."""

from __future__ import annotations

import hashlib
import json
import sqlite3

from fastapi.testclient import TestClient

from factorlab.jobs.registry import digest
from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.scaffold import create
from factorlab.six import studio
from test_project_studio import job


def _client(app):
    c = TestClient(app, base_url="http://127.0.0.1")
    token = c.get("/api/session").json()
    c.headers.update({token["csrf_header"]: token["csrf_token"], "Origin": "http://127.0.0.1"})
    return c


def _put(c, action, payload, command_id, status=200):
    response = c.put("/api/studio/preferences", json={
        "action": action, "command_id": command_id, "payload": payload,
    })
    assert response.status_code == status, response.text
    return response.json()


def _post(c, resource, action, payload, command_id, status=200):
    response = c.post("/api/studio/" + resource, json={
        "action": action, "command_id": command_id, "payload": payload,
    })
    assert response.status_code == status, response.text
    return response.json()


def _write_legacy_state(root, summary):
    state = root / "artifacts" / "state" / summary["run_id"]
    state.mkdir(parents=True)
    binding = {key: summary[key] for key in ("project_id", "run_id", "releases")}
    (state / "binding.json").write_text(json.dumps(binding, sort_keys=True), encoding="utf-8")
    profile = {"name": "legacy-profile", "mode": "manual", "provider": "LOCAL", "model": "custom"}
    team = {
        "name": "legacy-team",
        "roles": {"lead": "manual", "researcher": "", "engineer": "", "reviewer": "manual", "analyst": ""},
        "role_limits": {},
    }
    template = {"name": "legacy-research", "config": job()}
    agents_state = {"default": {}, "disabled": [], "models": {}}
    rows = [
        (digest(["profiles", profile]), "profiles", json.dumps(profile)),
        (digest(["teams", team]), "teams", json.dumps(team)),
        (digest(["templates", template]), "templates", json.dumps(template)),
        (digest(["agents", agents_state]), "agents", json.dumps(agents_state)),
    ]
    with sqlite3.connect(state / "studio.sqlite") as db:
        db.execute("CREATE TABLE settings(id TEXT PRIMARY KEY, resource TEXT, value TEXT)")
        db.executemany("INSERT INTO settings VALUES(?,?,?)", rows)
        db.execute("CREATE TABLE journal(seq INTEGER PRIMARY KEY, at TEXT, resource TEXT, action TEXT,"
                   " object_id TEXT, command_id TEXT, request_sha TEXT, response TEXT, actor TEXT)")
    roles = team["roles"]
    (state / "team.json").write_text(json.dumps({
        "version": 1,
        "roles": roles,
        "receipts": {"legacy-old-save": {"roles": roles}},
    }, sort_keys=True), encoding="utf-8")
    return state, profile, team, template, roles


def _seed_change(root, old="seed = 7", new="seed = 9"):
    path = root / "configs/research.toml"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_http_preferences_upgrade_restart_and_existing_ports(tmp_path):
    root = tmp_path / "project"
    create(root)
    run1 = execute(load_project(root)).summary
    state1, profile, team_payload, template_payload, roles = _write_legacy_state(root, run1)
    legacy_before = {
        name: hashlib.sha256((state1 / name).read_bytes()).hexdigest()
        for name in ("studio.sqlite", "team.json", "binding.json")
    }
    _seed_change(root)
    run2 = execute(load_project(root)).summary
    assert run2["run_id"] != run1["run_id"]
    dist = tmp_path / "assets"
    dist.mkdir()
    (dist / "index.html").write_text("FactorLab Studio", encoding="utf-8")

    with _client(studio.project_app(root, dist=dist)) as c:
        prefs = c.get("/api/studio/preferences").json()
        assert prefs["schema"] == 1 and prefs["project_id"] == run2["project_id"]
        assert [p["id"] for p in prefs["profiles"]] == [digest(["profiles", profile])]
        assert [t["id"] for t in prefs["teams"]] == [digest(["teams", team_payload])]
        assert [t["name"] for t in prefs["templates"]] == ["legacy-research"]
        assert prefs["roles"]["value"] == roles
        assert prefs["history"]["roles"][0]["action"] == "legacy"
        upgrade = next(m for m in prefs["migrations"] if m["name"] == "upgrade:initial")
        assert run1["run_id"] in json.dumps(upgrade["detail"])
        assert c.get("/api/studio/profiles").json()[0]["name"] == "legacy-profile"
        assert c.get("/api/studio/team").json() == roles
        assert c.get("/api/studio/teams").json()[0]["name"] == "legacy-team"
        assert c.get("/api/studio/records").json() == []

        selection = {
            "mode": "cli", "provider": "CODEX", "model": "gpt-a",
            "effort": "high", "revision": "1" * 64, "local": False,
        }
        first = _put(c, "chat", {"layer": "L2", "selection": selection, "expected_revision": ""}, "chat-1")
        assert first["ok"] and first["id"] == digest(["chat", "L2", selection])
        assert _put(c, "chat", {"layer": "L2", "selection": selection, "expected_revision": ""}, "chat-1") == first
        assert _put(c, "chat", {"layer": "L2", "selection": {
            "mode": "cli", "provider": "CODEX", "model": "gpt-a",
            "effort": "low", "revision": "1" * 64, "local": False,
        }, "expected_revision": ""}, "chat-1", 409)["code"] == "IDEMPOTENCY_CONFLICT"
        assert _put(c, "chat", {"layer": "L2", "selection": selection,
                                "expected_revision": "stale"}, "chat-2", 409)["code"] == "STALE_PREFERENCE"
        assert _put(c, "chat", {"layer": "L6", "selection": selection,
                                "expected_revision": ""}, "chat-3", 422)["code"] == "PREFERENCE_INVALID"
        second = _put(c, "chat", {"layer": "L2", "selection": {
            "mode": "cli", "provider": "CODEX", "model": "gpt-a",
            "effort": "low", "revision": "1" * 64, "local": False,
        }, "expected_revision": first["id"]}, "chat-4")
        restored = _put(c, "restore", {
            "kind": "chat", "key": "L2", "id": first["id"],
            "expected_revision": second["id"],
        }, "chat-restore")
        assert restored["id"] == first["id"]
        assert c.get("/api/studio/preferences").json()["chat"]["L2"]["id"] == first["id"]

    # POST on preferences is not allowed; query strings are rejected.
    with _client(studio.project_app(root, dist=dist)) as c:
        assert c.post("/api/studio/preferences", json={}).status_code == 405
        assert c.get("/api/studio/preferences?x=1").status_code == 422
        # Restart keeps saved preferences and does not migrate legacy receipts.
        snap = c.get("/api/studio/preferences").json()
        assert snap["chat"]["L2"]["id"] == digest(["chat", "L2", selection])
        assert [p["name"] for p in snap["profiles"]] == ["legacy-profile"]
        # Existing save ports remain project-scoped.
        new_profile = {"name": "manual-2", "mode": "manual", "provider": "LOCAL", "model": "custom2"}
        pid = _post(c, "profiles", "save", new_profile, "new-profile")["id"]
        new_roles = {"lead": pid, "researcher": "", "engineer": "", "reviewer": "manual", "analyst": ""}
        assert _post(c, "team", "save", {"roles": new_roles}, "new-roles") == {
            "ok": True, "roles": new_roles,
        }
        assert c.get("/api/studio/team").json() == new_roles
        snap = c.get("/api/studio/preferences").json()
        assert snap["roles"]["id"] == digest(["roles", new_roles])
        assert any(entry["id"] == digest(["roles", roles]) for entry in snap["history"]["roles"])
        assert _post(c, "profiles", "save", new_profile, "new-profile") == {"ok": True, "id": pid}
        assert _post(c, "profiles", "save", {**new_profile, "name": "other"}, "new-profile", 409)["code"] == "IDEMPOTENCY_CONFLICT"

    assert legacy_before == {
        name: hashlib.sha256((state1 / name).read_bytes()).hexdigest()
        for name in ("studio.sqlite", "team.json", "binding.json")
    }

    # Switching to another run keeps project preferences, but not run data or receipts.
    _seed_change(root, "seed = 9", "seed = 11")
    run3 = execute(load_project(root)).summary
    assert run3["run_id"] not in (run1["run_id"], run2["run_id"])
    with _client(studio.project_app(root, dist=dist)) as c:
        snap = c.get("/api/studio/preferences").json()
        assert snap["chat"]["L2"]["id"] == digest(["chat", "L2", selection])
        assert snap["roles"]["value"] == new_roles
        assert {p["name"] for p in snap["profiles"]} == {"legacy-profile", "manual-2"}
        assert c.get("/api/studio/records").json() == []
        # Old-command replay from another run returns its original receipt without rollback.
        replay = _post(c, "team", "save", {"roles": new_roles}, "new-roles")
        assert replay == {"ok": True, "roles": new_roles}
        assert c.get("/api/studio/team").json() == new_roles
        assert _post(c, "team", "save", {"roles": roles}, "new-roles", 409)["code"] == "IDEMPOTENCY_CONFLICT"
        assert c.get("/api/studio/team").json() == new_roles
