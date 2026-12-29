"""Preferences read model, chat CAS, history restore and existing ports (project scope)."""

from __future__ import annotations

import json
import sqlite3


from factorlab.jobs import agents, team
from factorlab.jobs.preferences import chat_preference
from factorlab.jobs.registry import digest
from pref_support import (
    OPTIONS,
    PID_A,
    REV_CODEBUDDY,
    REV_CODEX,
    REV_CURSOR,
    ROLE_A,
    ROLE_B,
    Runtime,
    agent_payload,
    agent_revision,
    chat_selection,
    digest_of,
    install_channels,
    make_project,
    manual_profile,
    scoped,
    state_for,
    team_template,
    template_config,
)


def _error(callable_):
    try:
        callable_()
    except ValueError as exc:
        return str(exc)
    return None


def _fresh(tmp_path, monkeypatch, run_id="r" * 64):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    state = state_for(root, run_id)
    reg = scoped(root, state)
    return root, state, reg, Runtime(state, reg)


def _chat_payload(layer, selection, expected):
    return {"layer": layer, "selection": selection, "expected_revision": expected}


def test_preferences_defaults_shape_and_readonly(tmp_path, monkeypatch):
    root, state, reg, runtime = _fresh(tmp_path, monkeypatch)
    snap = reg.preferences()
    assert snap["schema"] == 1
    assert snap["project_id"] == PID_A
    assert isinstance(snap["revision"], str) and len(snap["revision"]) == 64
    empty_agents = {"default": {}, "disabled": [], "models": {}}
    assert snap["agents"] == {
        "id": digest(["agents", empty_agents]),
        "value": empty_agents,
    }
    default_roles = {"lead": "", "researcher": "", "engineer": "", "reviewer": "", "analyst": ""}
    assert snap["roles"] == {
        "id": digest(["roles", default_roles]),
        "value": default_roles,
    }
    assert snap["profiles"] == [] and snap["teams"] == [] and snap["templates"] == []
    assert snap["chat"] == {layer: None for layer in ("L1", "L2", "L3", "L4", "L5")}
    assert snap["history"]["agents"] == []
    assert snap["history"]["roles"] == []
    assert snap["history"]["chat"] == {layer: [] for layer in ("L1", "L2", "L3", "L4", "L5")}
    assert isinstance(snap["migrations"], list)
    store = root / "artifacts" / "preferences" / "studio.sqlite"
    before_bytes = store.read_bytes()
    before_mtime = store.stat().st_mtime_ns
    again = reg.preferences()
    assert again == snap
    assert store.read_bytes() == before_bytes
    assert store.stat().st_mtime_ns == before_mtime
    # Reads never write records, history or commands.
    with sqlite3.connect(store) as db:
        assert db.execute("SELECT COUNT(*) FROM commands").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0


def test_chat_preference_save_cas_history_and_restore(tmp_path, monkeypatch):
    root, state, reg, runtime = _fresh(tmp_path, monkeypatch)
    s1 = chat_selection("swift", "high")
    s2 = chat_selection("mini", "low")
    r1 = reg.dispatch(runtime, "preferences", "chat", _chat_payload("L2", s1, ""), "chat-1")
    v1 = digest(["chat", "L2", s1])
    assert r1 == {"ok": True, "layer": "L2", "id": v1, "selection": s1}
    snap = reg.preferences()
    assert snap["chat"]["L2"]["id"] == v1
    assert snap["chat"]["L2"]["value"] == s1
    assert snap["chat"]["L1"] is None
    assert [e["id"] for e in snap["history"]["chat"]["L2"]] == [v1]
    assert snap["history"]["chat"]["L2"][0]["action"] == "select"
    assert chat_preference(reg, "L2") == {"id": v1, "selection": s1}
    assert chat_preference(reg, "L1") is None
    assert _error(lambda: chat_preference(reg, "L6")) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.chat_preference("l2")) == "PREFERENCE_INVALID"

    r2 = reg.dispatch(runtime, "preferences", "chat", _chat_payload("L2", s2, v1), "chat-2")
    v2 = digest(["chat", "L2", s2])
    assert r2["id"] == v2
    # Same selection with current revision reuses the version and adds no history.
    r_same = reg.dispatch(runtime, "preferences", "chat", _chat_payload("L2", s2, v2), "chat-3")
    assert r_same["id"] == v2
    assert [e["id"] for e in reg.preferences()["history"]["chat"]["L2"]] == [v2, v1]
    # Wrong expected revision is rejected without writing.
    assert _error(
        lambda: reg.dispatch(runtime, "preferences", "chat", _chat_payload("L2", s1, v1), "chat-stale")
    ) == "STALE_PREFERENCE"
    assert reg.preferences()["chat"]["L2"]["value"] == s2
    assert len(reg.preferences()["history"]["chat"]["L2"]) == 2

    # Restore older selection with CAS; version already exists so history is unchanged.
    restored = reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "chat", "key": "L2", "id": v1, "expected_revision": v2}, "restore-1",
    )
    assert restored == {"ok": True, "kind": "chat", "key": "L2", "id": v1, "value": s1}
    assert reg.preferences()["chat"]["L2"]["value"] == s1
    assert len(reg.preferences()["history"]["chat"]["L2"]) == 2
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "chat", "key": "L2", "id": v1, "expected_revision": v2}, "restore-stale",
    )) == "STALE_PREFERENCE"
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "chat", "key": "L2", "id": "f" * 64, "expected_revision": v1}, "restore-unknown",
    )) == "PREFERENCE_VERSION_NOT_FOUND"

    # Every layer is independent.
    l5 = chat_selection("auto", "", provider="CURSOR", revision=REV_CURSOR)
    r_l5 = reg.dispatch(runtime, "preferences", "chat", _chat_payload("L5", l5, ""), "chat-l5")
    assert r_l5["ok"] and reg.preferences()["chat"]["L2"]["value"] == s1


def test_chat_and_restore_payload_validation(tmp_path, monkeypatch):
    root, state, reg, runtime = _fresh(tmp_path, monkeypatch)
    good = chat_selection()
    cases = [
        {"selection": good, "expected_revision": ""},
        {"layer": "L2", "expected_revision": ""},
        {"layer": "L2", "selection": good},
        {"layer": "L2", "selection": good, "expected_revision": "", "extra": 1},
        {"layer": "L6", "selection": good, "expected_revision": ""},
        {"layer": "l2", "selection": good, "expected_revision": ""},
        {"layer": "L2", "selection": good, "expected_revision": 0},
        {"layer": "L2", "selection": {**good, "endpoint": "http://x"}, "expected_revision": ""},
        {"layer": "L2", "selection": {k: v for k, v in good.items() if k != "local"}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "provider": "bad provider"}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "provider": ""}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "model": "a..b"}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "model": "a/b"}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "model": ""}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "model": "x" * 129}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "effort": " high"}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "effort": "x" * 33}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "revision": ""}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "revision": "bad\n"}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "mode": "Local"}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "mode": "local"}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "local": True}, "expected_revision": ""},
        {"layer": "L2", "selection": {**good, "local": "true"}, "expected_revision": ""},
        {"layer": "L2", "selection": None, "expected_revision": ""},
    ]
    for index, payload in enumerate(cases):
        assert _error(lambda p=payload: reg.dispatch(runtime, "preferences", "chat", p, f"bad-{index}")) == "PREFERENCE_INVALID", payload
    # Local selection requires mode local; with matching mode it is accepted.
    local = chat_selection("local-fast", "low", provider="LOCAL_RECIPE", mode="local",
                           revision="local-rev", local=True)
    assert reg.dispatch(runtime, "preferences", "chat", _chat_payload("L1", local, ""), "ok-local")["ok"]

    # Restore payload validation.
    assert _error(lambda: reg.dispatch(runtime, "preferences", "delete", {}, "bad-action")) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "preferences", "restore",
                                       {"kind": "profiles", "id": "a" * 64, "expected_revision": ""},
                                       "bad-kind")) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "preferences", "restore",
                                       {"kind": "roles", "id": "a" * 64, "expected_revision": "",
                                        "key": "L2"}, "bad-key")) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "preferences", "restore",
                                       {"kind": "chat", "id": "a" * 64, "expected_revision": ""},
                                       "missing-key")) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "preferences", "restore",
                                       {"kind": "agents", "id": 7, "expected_revision": ""},
                                       "bad-id")) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "preferences", "restore",
                                       {"kind": "agents", "id": "a" * 64, "expected_revision": 1},
                                       "bad-expected")) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "preferences", "restore",
                                       {"kind": "chat", "key": "L5", "id": "a" * 64,
                                        "expected_revision": ""}, "unknown-version")) == "PREFERENCE_VERSION_NOT_FOUND"
    # Unknown command id shape is rejected directly too.
    assert _error(lambda: reg.dispatch(runtime, "preferences", "chat", _chat_payload("L1", local, ""), "")) == "INVALID_COMMAND_ID"


def test_agents_restore_validates_and_never_reenables(tmp_path, monkeypatch):
    root, state, reg, runtime = _fresh(tmp_path, monkeypatch)

    def choose(provider, key):
        return reg.dispatch(runtime, "agents", "default", agent_payload(reg, provider), key)

    v_cursor = choose("CURSOR", "a1")["id"]
    assert v_cursor == digest(["agents", {
        "default": {"provider": "CURSOR", "revision": REV_CURSOR},
        "disabled": [],
        "models": {},
    }])
    v_disabled = reg.dispatch(
        runtime, "agents", "enable", agent_payload(reg, "CURSOR", enabled=False), "a2"
    )["id"]
    v_buddy = choose("CODEBUDDY", "a3")["id"]
    v_model = reg.dispatch(
        runtime, "agents", "defaults",
        agent_payload(reg, "CODEX", model="swift", effort="high"), "a4",
    )["id"]
    assert v_disabled in {e["id"] for e in reg.preferences()["history"]["agents"]}
    assert v_model == reg.preferences()["agents"]["id"]

    def restore(version, expected, key):
        return reg.dispatch(
            runtime, "preferences", "restore",
            {"kind": "agents", "id": version, "expected_revision": expected}, key,
        )

    # Restoring a version whose default channel was later disabled cannot re-enable it.
    assert _error(lambda: restore(v_cursor, v_model, "r1")) == "AGENT_DISABLED"
    assert reg.preferences()["agents"]["id"] == v_model
    # Restoring older preferences unions the disabled set and keeps the channel off.
    cursor = reg.changes(0)[-1]["seq"]
    restored = restore(v_disabled, v_model, "r2")
    assert restored["ok"] and restored["kind"] == "agents"
    assert {e["resource"] for e in reg.changes(cursor)} == {"agents", "preferences"}
    assert restored["id"] == v_disabled
    assert restored["value"]["disabled"] == ["CURSOR"]
    catalog = {r["provider"]: r["agent"] for r in agents.catalog(reg)}
    assert catalog["CURSOR"]["enabled"] is False
    assert catalog["CODEX"]["model"] == ""
    assert _error(lambda: restore(v_disabled, v_model, "r-stale")) == "STALE_PREFERENCE"
    assert _error(lambda: restore("f" * 64, v_disabled, "r-missing")) == "PREFERENCE_VERSION_NOT_FOUND"
    # Restoring newer defaults keeps the unioned disabled set and exact prefs.
    restored_buddy = restore(v_buddy, v_disabled, "r3")
    assert restored_buddy["value"] == {
        "default": {"provider": "CODEBUDDY", "revision": REV_CODEBUDDY},
        "disabled": ["CURSOR"],
        "models": {},
    }
    restored_model = restore(v_model, restored_buddy["id"], "r4")
    assert restored_model["value"]["models"] == {
        "CODEX": {"model": "swift", "effort": "high", "revision": REV_CODEX}
    }

    # Model removed without revision change -> CHANNEL_MODEL_UNAVAILABLE.
    monkeypatch_channels = __import__("factorlab.jobs.providers", fromlist=["catalog"])
    original_catalog = monkeypatch_channels.catalog

    def rows():
        data = original_catalog()
        for row in data:
            if row["provider"] == "CODEX":
                row["models"] = [{"id": "mini", "efforts": []}]
        return data

    monkeypatch.setattr(monkeypatch_channels, "catalog", rows)
    current_id = reg.preferences()["agents"]["id"]
    assert _error(lambda: restore(v_model, current_id, "r5")) == "CHANNEL_MODEL_UNAVAILABLE"
    # Effort no longer offered -> CHANNEL_EFFORT_UNAVAILABLE.
    def rows_effort():
        data = original_catalog()
        for row in data:
            if row["provider"] == "CODEX":
                row["models"] = [{"id": "swift", "efforts": ["low"]}, {"id": "mini", "efforts": []}]
        return data

    monkeypatch.setattr(monkeypatch_channels, "catalog", rows_effort)
    assert _error(lambda: restore(v_model, current_id, "r6")) == "CHANNEL_EFFORT_UNAVAILABLE"
    # Revision stale -> CHANNEL_REVISION_STALE.
    def rows_rev():
        data = original_catalog()
        for row in data:
            if row["provider"] == "CODEX":
                row["revision"] = "9" * 64
        return data

    monkeypatch.setattr(monkeypatch_channels, "catalog", rows_rev)
    assert _error(lambda: restore(v_model, current_id, "r7")) == "CHANNEL_REVISION_STALE"
    # Not installed -> CHANNEL_NOT_INSTALLED.
    def rows_missing():
        data = original_catalog()
        for row in data:
            if row["provider"] == "CODEX":
                row["installed"] = False
        return data

    monkeypatch.setattr(monkeypatch_channels, "catalog", rows_missing)
    assert _error(lambda: restore(v_model, current_id, "r8")) == "CHANNEL_NOT_INSTALLED"
    assert reg.preferences()["agents"]["id"] == current_id
    # Nothing above silently switched a default or enabled a disabled channel.
    catalog = {r["provider"]: r["agent"] for r in agents.catalog(reg)}
    assert catalog["CURSOR"]["enabled"] is False


def test_roles_restore_validates_profiles_and_cas(tmp_path, monkeypatch):
    root, state, reg, runtime = _fresh(tmp_path, monkeypatch)
    profile = manual_profile("rp")
    pid = reg.dispatch(runtime, "profiles", "save", profile, "rp-save")["id"]
    ref_roles = {"lead": pid, "researcher": "", "engineer": "", "reviewer": "manual", "analyst": ""}
    assert reg.dispatch(runtime, "team", "save", {"roles": ROLE_A}, "roles-a")["ok"]
    assert reg.dispatch(runtime, "team", "save", {"roles": ref_roles}, "roles-ref")["ok"]
    v_old = digest(["roles", ROLE_A])
    v_cur = digest(["roles", ref_roles])
    assert reg.preferences()["roles"]["id"] == v_cur
    restored = reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "roles", "id": v_old, "expected_revision": v_cur}, "roles-restore",
    )
    assert restored == {"ok": True, "kind": "roles", "id": v_old, "value": ROLE_A}
    assert team.load(state) == ROLE_A
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "roles", "id": v_cur, "expected_revision": v_cur}, "roles-stale",
    )) == "STALE_PREFERENCE"
    # A historical role version referencing a removed profile cannot be restored.
    missing = {"lead": "f" * 64, "researcher": "", "engineer": "", "reviewer": "", "analyst": ""}
    missing_id = digest(["roles", missing])
    store = root / "artifacts" / "preferences" / "studio.sqlite"
    with sqlite3.connect(store) as db:
        db.execute(
            "INSERT INTO history(kind,key,version_id,value,created_at,action,command_id,actor,prev_id) "
            "VALUES('roles','',?,?,?,?,?,?,?)",
            (missing_id, json.dumps(missing), "2026-01-01T00:00:00+00:00", "legacy", None, "t", None),
        )
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "roles", "id": missing_id, "expected_revision": v_old}, "roles-missing-profile",
    )) == "PROFILE_NOT_FOUND"
    assert team.load(state) == ROLE_A


def test_agents_port_validation_history_and_events(tmp_path, monkeypatch):
    root, state, reg, runtime = _fresh(tmp_path, monkeypatch)
    rev = agent_revision(reg)
    valid = agent_payload(reg, "CODEX")
    assert valid["expected_revision"] == rev
    # Validation and error codes stay identical to the existing port.
    assert _error(lambda: reg.dispatch(runtime, "agents", "default", {"provider": "CODEX"}, "b1")) == "AGENT_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "agents", "default", {**valid, "extra": 1}, "b2")) == "AGENT_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "agents", "default",
                                       {**valid, "expected_revision": "0" * 64}, "b3")) == "AGENT_SETTINGS_STALE"
    assert _error(lambda: reg.dispatch(runtime, "agents", "default",
                                       {**valid, "provider": "UNLISTED"}, "b4")) == "AGENT_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "agents", "enable",
                                       agent_payload(reg, "CODEX", enabled=0), "b5")) == "AGENT_INVALID"
    assert _error(lambda: reg.dispatch(runtime, "agents", "defaults",
                                       agent_payload(reg, "CODEX", model="nope", effort=""), "b6")) == "CHANNEL_MODEL_UNAVAILABLE"
    assert _error(lambda: reg.dispatch(runtime, "agents", "defaults",
                                       agent_payload(reg, "CODEX", model="mini", effort="high"), "b7")) == "CHANNEL_EFFORT_UNAVAILABLE"
    assert _error(lambda: reg.dispatch(runtime, "agents", "defaults",
                                       agent_payload(reg, "CODEX", model="swift", effort="high", revision="0" * 64), "b8")) == "CHANNEL_REVISION_STALE"
    assert reg.preferences()["agents"]["id"] == digest(["agents", {"default": {}, "disabled": [], "models": {}}])
    # Valid updates create distinct history versions.
    first = reg.dispatch(runtime, "agents", "default", valid, "ok1")
    assert first["id"] == digest(["agents", {
        "default": {"provider": "CODEX", "revision": REV_CODEX},
        "disabled": [],
        "models": {},
    }])
    second = reg.dispatch(runtime, "agents", "defaults",
                          agent_payload(reg, "CODEX", model="swift", effort="high"), "ok2")
    assert second["id"] != first["id"]
    # Replay of old command returns old receipt and does not roll back current.
    assert reg.dispatch(runtime, "agents", "default", valid, "ok1") == first
    assert reg.preferences()["agents"]["id"] == second["id"]
    assert _error(lambda: reg.dispatch(runtime, "agents", "defaults",
                                       agent_payload(reg, "CODEX", model="mini", effort=""), "ok1")) == "IDEMPOTENCY_CONFLICT"
    # Clearing model and automatic default.
    cleared = reg.dispatch(runtime, "agents", "defaults",
                           agent_payload(reg, "CODEX", model="", effort=""), "ok3")
    assert cleared["ok"]
    auto = reg.dispatch(runtime, "agents", "default", agent_payload(reg, ""), "ok4")
    assert auto["ok"]
    value = reg.preferences()["agents"]["value"]
    assert value["default"] == {}
    assert "CODEX" not in value["models"]
    # Disabling a default clears the default but keeps model preferences.
    reg.dispatch(runtime, "agents", "default", agent_payload(reg, "CODEBUDDY"), "ok5")
    reg.dispatch(runtime, "agents", "defaults",
                 agent_payload(reg, "CODEBUDDY", model="gpt-6-luna", effort="high"), "ok6")
    off = reg.dispatch(runtime, "agents", "enable",
                       agent_payload(reg, "CODEBUDDY", enabled=False), "ok7")
    assert off["ok"]
    value = reg.preferences()["agents"]["value"]
    assert value["default"] == {}
    assert value["disabled"] == ["CODEBUDDY"]
    assert value["models"]["CODEBUDDY"]["model"] == "gpt-6-luna"
    assert _error(lambda: reg.dispatch(runtime, "agents", "default",
                                       agent_payload(reg, "CODEBUDDY"), "ok8")) == "AGENT_DISABLED"
    on = reg.dispatch(runtime, "agents", "enable",
                      agent_payload(reg, "CODEBUDDY", enabled=True), "ok9")
    assert on["ok"]
    assert reg.preferences()["agents"]["value"]["models"]["CODEBUDDY"]["effort"] == "high"
    # History is newest-first, unique by id and keeps exact values.
    history = reg.preferences()["history"]["agents"]
    ids = [entry["id"] for entry in history]
    assert len(ids) == len(set(ids))
    assert history[0]["id"] == reg.preferences()["agents"]["id"]
    assert any(entry["value"]["disabled"] == ["CODEBUDDY"] for entry in history)
    events = [e for e in reg.changes(0) if e["resource"] == "agents"]
    assert len(events) >= 5
    # preferences revision changes when state changes.
    rev_before = reg.preferences()["revision"]
    reg.dispatch(runtime, "agents", "default", agent_payload(reg, "CODEBUDDY"), "ok10")
    assert reg.preferences()["revision"] != rev_before


def test_profiles_teams_templates_project_ports_and_order(tmp_path, monkeypatch):
    root, state, reg, runtime = _fresh(tmp_path, monkeypatch)
    p1 = manual_profile("p1")
    p2 = manual_profile("p2")
    id1 = reg.dispatch(runtime, "profiles", "save", p1, "p1")["id"]
    id2 = reg.dispatch(runtime, "profiles", "save", p2, "p2")["id"]
    assert id1 == digest_of("profiles", p1) and id2 == digest_of("profiles", p2)
    assert [p["id"] for p in reg.list("profiles")] == [id2, id1]
    assert reg.profile(id1) == {**p1, "id": id1}
    assert reg.dispatch(runtime, "profiles", "save", p1, "p1") == {"ok": True, "id": id1}
    assert [p["id"] for p in reg.list("profiles")] == [id2, id1]
    assert _error(lambda: reg.dispatch(runtime, "profiles", "save", p1, "p2")) == "IDEMPOTENCY_CONFLICT"
    assert _error(lambda: reg.dispatch(runtime, "profiles", "save", {**p1, "endpoint": "x"}, "bad1")) == "INVALID_PROFILE"
    assert _error(lambda: reg.dispatch(runtime, "profiles", "save", {**p1, "name": ""}, "bad2")) == "INVALID_NAME"
    assert _error(lambda: reg.profile("f" * 64)) == "PROFILE_NOT_FOUND"

    team_payload = team_template("team-1", roles=ROLE_A)
    tid = reg.dispatch(runtime, "teams", "save", team_payload, "t1")["id"]
    assert tid == digest_of("teams", team_payload)
    assert reg.list("teams")[0]["id"] == tid
    assert _error(lambda: reg.dispatch(runtime, "teams", "save",
                                       {"name": "bad", "roles": {"lead": "manual"}, "role_limits": {}},
                                       "tbad")) == "INVALID_CONFIG"
    missing = {**team_payload, "name": "missing", "roles": {**ROLE_A, "lead": "f" * 64}}
    assert _error(lambda: reg.dispatch(runtime, "teams", "save", missing, "tmissing")) == "PROFILE_NOT_FOUND"

    cfg = template_config("research-1")
    rid = reg.dispatch(runtime, "templates", "save", {"name": "research-1", "config": cfg}, "r1")["id"]
    normalized = reg.validate(cfg, OPTIONS)
    assert rid == digest(["templates", {"name": "research-1", "config": normalized}])
    assert reg.list("templates")[0]["name"] == "research-1"
    assert _error(lambda: reg.dispatch(runtime, "templates", "save",
                                       {"name": "bad", "config": {}}, "rbad")) == "INVALID_CONFIG"
    assert _error(lambda: reg.dispatch(runtime, "templates", "save",
                                       {"name": "", "config": cfg}, "rbad2")) == "INVALID_NAME"

    # Profiles/teams/templates are all visible in preferences snapshot and survive new run.
    reg2 = scoped(root, state_for(root, "s" * 64))
    snap = reg2.preferences()
    assert [p["id"] for p in snap["profiles"]] == [id2, id1]
    assert [t["id"] for t in snap["teams"]] == [tid]
    assert [t["id"] for t in snap["templates"]] == [rid]
    assert reg2.profile(id2)["name"] == "p2"


def test_corrupt_history_versions_are_detected(tmp_path, monkeypatch):
    root, state, reg, runtime = _fresh(tmp_path, monkeypatch)
    assert reg.dispatch(runtime, "team", "save", {"roles": ROLE_A}, "s1")["ok"]
    store = root / "artifacts" / "preferences" / "studio.sqlite"
    with sqlite3.connect(store) as db:
        db.execute("UPDATE history SET value=? WHERE kind='roles'", (json.dumps(ROLE_B),))
    assert _error(lambda: reg.preferences()) == "PREFERENCE_CORRUPT"
    assert team.load(state) == ROLE_A
