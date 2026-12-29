"""Edge validation, corruption and rejection paths for project preferences."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path


from factorlab.jobs import preferences as pref
from factorlab.jobs import providers as providers_module
from factorlab.jobs.registry import Registry, digest
from pref_support import (
    PID_A,
    REV_CODEBUDDY,
    REV_CODEX,
    REV_CURSOR,
    ROLE_A,
    ROLE_B,
    Runtime,
    agent_payload,
    default_channels,
    digest_of,
    index_run,
    install_channels,
    make_project,
    manual_profile,
    scoped,
    state_for,
    team_template,
    template_config,
    write_legacy_registry,
)


def _error(callable_):
    try:
        callable_()
    except ValueError as exc:
        return str(exc)
    return None


def _store(root: Path) -> Path:
    return root / "artifacts" / "preferences" / "studio.sqlite"


def _prep(tmp_path, monkeypatch, name="case"):
    install_channels(monkeypatch)
    base = tmp_path / name
    base.mkdir(parents=True, exist_ok=True)
    root = make_project(base)
    state = state_for(root, "c" * 64)
    reg = scoped(root, state)
    runtime = Runtime(state, reg)
    profile = manual_profile("p")
    reg.dispatch(runtime, "profiles", "save", profile, "p1")
    reg.dispatch(runtime, "team", "save", {"roles": ROLE_A}, "t1")
    reg.dispatch(runtime, "agents", "default", agent_payload(reg, "CODEX"), "a1")
    sel = {"mode": "cli", "provider": "CODEX", "model": "swift", "effort": "high",
           "revision": REV_CODEX, "local": False}
    reg.dispatch(runtime, "preferences", "chat",
                 {"layer": "L2", "selection": sel, "expected_revision": ""}, "c1")
    return root, state, reg, runtime


def test_validation_helper_branches():
    valid = {"mode": "cli", "provider": "CODEX", "model": "swift", "effort": "high",
             "revision": REV_CODEX, "local": False}
    assert pref.validate_selection(valid) == valid
    for bad in [
        None, [], {}, {**valid, "local": 1}, {**valid, "mode": 1}, {**valid, "mode": "BAD"},
        {**valid, "provider": "bad space"}, {**valid, "model": "a..b"},
        {**valid, "effort": "bad effort"}, {**valid, "revision": ""},
        {**valid, "local": True, "mode": "cli"}, {**valid, "mode": "local"},
    ]:
        assert _error(lambda b=bad: pref.validate_selection(b)) == "PREFERENCE_INVALID", bad

    good_agents = {"default": {"provider": "CODEX", "revision": REV_CODEX},
                   "disabled": ["CURSOR"], "models": {
                       "CODEX": {"model": "swift", "effort": "high", "revision": REV_CODEX}}}
    assert pref.validate_agents_value(good_agents)["disabled"] == ["CURSOR"]
    for bad in [
        None, [], {}, {**good_agents, "extra": 1}, {**good_agents, "default": []},
        {**good_agents, "default": {"provider": 1, "revision": REV_CODEX}},
        {**good_agents, "default": {"provider": "CODEX"}},
        {**good_agents, "default": {"provider": "BAD SPACE", "revision": REV_CODEX}},
        {**good_agents, "disabled": "CURSOR"}, {**good_agents, "disabled": [1]},
        {**good_agents, "models": []}, {**good_agents, "models": {"BAD SPACE": {}}},
        {**good_agents, "models": {"CODEX": {"model": "swift"}}},
        {**good_agents, "models": {"CODEX": {"model": "a..b", "effort": "", "revision": REV_CODEX}}},
        {**good_agents, "models": {"CODEX": {"model": "swift", "effort": "x y", "revision": REV_CODEX}}},
        {**good_agents, "models": {"CODEX": {"model": "swift", "effort": "", "revision": ""}}},
    ]:
        assert _error(lambda b=bad: pref.validate_agents_value(b)) == "PREFERENCE_CORRUPT", bad
    assert pref.validate_roles_value(ROLE_A) == ROLE_A
    assert _error(lambda: pref.validate_roles_value({"lead": ""})) == "PREFERENCE_CORRUPT"
    for kind, bad in [("profiles", []), ("profiles", {}), ("teams", {"name": "t"}),
                      ("teams", {"name": "t", "roles": []}),
                      ("templates", {"name": "t"}),
                      ("templates", {"name": "t", "config": []})]:
        assert _error(lambda k=kind, b=bad: pref._validate_item_value(k, b)) == "PREFERENCE_CORRUPT"
    assert pref._validate_item_value("profiles", {"name": "p", "mode": "manual"})["name"] == "p"
    assert pref._validate_item_value("teams", {"name": "t", "roles": {}})["name"] == "t"
    assert pref._validate_item_value("templates", {"name": "t", "config": {}})["name"] == "t"
    assert pref.map_sqlite_error(sqlite3.DatabaseError("file is not a database")) == "PREFERENCE_CORRUPT"
    assert pref.map_sqlite_error(sqlite3.OperationalError("database is locked")) == "PREFERENCE_UNAVAILABLE"


def test_store_tamper_variants_report_corruption(tmp_path, monkeypatch):
    root, _state, reg, _runtime = _prep(tmp_path, monkeypatch, "tamper")
    store = _store(root)
    with sqlite3.connect(store) as db:
        db.execute("UPDATE singletons SET value='{' WHERE kind='agents'")
    assert _error(lambda: reg.preferences()) == "PREFERENCE_CORRUPT"

    for index, (sql, call) in enumerate([
        ("UPDATE history SET value='{' WHERE kind='agents'", lambda r: r.preferences()),
        ("UPDATE history SET version_id='bad' WHERE kind='roles'", lambda r: r.preferences()),
        ("UPDATE history SET value='{\"mode\":\"cli\"}' WHERE kind='chat'", lambda r: r.preferences()),
        ("UPDATE items SET value='{' WHERE kind='profiles'", lambda r: r.list("profiles")),
        ("UPDATE singletons SET version_id='bad' WHERE kind='roles'", lambda r: r.preferences()),
        ("UPDATE singletons SET value='{\"x\":1}' WHERE kind='chat'", lambda r: r.preferences()),
        ("UPDATE migrations SET detail='{'", lambda r: r.preferences()),
    ]):
        case_root, _s, r2, _rt = _prep(tmp_path, monkeypatch, f"tamper-{index}")
        s2 = _store(case_root)
        with sqlite3.connect(s2) as db:
            db.execute(sql)
        assert _error(lambda rr=r2, cc=call: cc(rr)) == "PREFERENCE_CORRUPT", sql

    # Tampered command receipt response is detected on cross-run replay.
    c_root, _c_state, _c_reg, _c_rt = _prep(tmp_path, monkeypatch, "tamper-command")
    with sqlite3.connect(_store(c_root)) as db:
        db.execute("UPDATE commands SET response='{' WHERE resource='profiles'")
    c_state2 = state_for(c_root, "d" * 64)
    c_reg2 = scoped(c_root, c_state2)
    c_rt2 = Runtime(c_state2, c_reg2)
    assert _error(
        lambda: c_reg2.dispatch(c_rt2, "profiles", "save", manual_profile("p"), "p1")
    ) == "PREFERENCE_CORRUPT"

    # Direct store readers validate stored JSON and history entries.
    d_root, _d_state, _d_reg, _d_rt = _prep(tmp_path, monkeypatch, "tamper-direct")
    d_store = _store(d_root)
    with pref.read_store(d_store, PID_A) as raw:
        assert _error(lambda: raw.current_chat("L6")) == "PREFERENCE_INVALID"
        assert raw.history_entry("roles", "", "missing") is None
    with sqlite3.connect(d_store) as db:
        agents_version = db.execute(
            "SELECT version_id FROM history WHERE kind='agents'"
        ).fetchone()[0]
        roles_version = db.execute(
            "SELECT version_id FROM history WHERE kind='roles'"
        ).fetchone()[0]
        db.execute("UPDATE history SET value='{' WHERE kind='agents'")
        db.execute("UPDATE history SET value=? WHERE kind='roles'", (json.dumps(ROLE_B),))
    with pref.read_store(d_store, PID_A) as raw:
        assert _error(lambda: raw.history_entry("agents", "", agents_version)) == "PREFERENCE_CORRUPT"
        assert _error(lambda: raw.history_entry("roles", "", roles_version)) == "PREFERENCE_CORRUPT"


def _receipt_for(root, run_id, *, pid=PID_A, summary_overrides=None):
    runs = root / "artifacts" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    base = runs / run_id
    base.mkdir(parents=True, exist_ok=True)
    summary = {"project_id": pid, "run_id": run_id, "releases": {"dataset/sample/v1": "0" * 64},
               "framework": "0.0.1-old"}
    if summary_overrides:
        summary.update(summary_overrides)
    raw = json.dumps({"summary": summary}, sort_keys=True).encode()
    return base, raw, hashlib.sha256(raw).hexdigest(), summary


def test_registered_source_rejection_paths(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path, "rejections")
    artifacts = root / "artifacts"
    runs = artifacts / "runs"
    runs.mkdir(parents=True)
    states = artifacts / "state"
    states.mkdir(parents=True)
    pins: dict[str, str] = {}
    rejected_ids: list[str] = []

    # Invalid index key/value pair.
    bad_key = "not-a-run"
    pins[bad_key] = "0" * 64

    # Missing base directory is skipped quietly.
    missing = "1" * 64
    pins[missing] = "0" * 64

    # Symlinked run base directory and file base.
    outside = tmp_path / "outside-run"
    outside.mkdir()
    symlink_base = "2" * 64
    (runs / symlink_base).symlink_to(outside, target_is_directory=True)
    pins[symlink_base] = "0" * 64
    rejected_ids.append(symlink_base)
    file_base = "3" * 64
    (runs / file_base).write_text("not a dir", encoding="utf-8")
    pins[file_base] = "0" * 64
    rejected_ids.append(file_base)

    # Receipt symlink, missing, corrupt JSON, wrong scope and too large.
    rec_symlink = "4" * 64
    base = runs / rec_symlink
    base.mkdir()
    target = tmp_path / "receipt-target.json"
    target.write_text("{}", encoding="utf-8")
    (base / "receipt.json").symlink_to(target)
    pins[rec_symlink] = "0" * 64
    rejected_ids.append(rec_symlink)
    rec_missing = "5" * 64
    (runs / rec_missing).mkdir()
    pins[rec_missing] = "0" * 64
    rejected_ids.append(rec_missing)
    rec_corrupt = "6" * 64
    base = runs / rec_corrupt
    base.mkdir()
    (base / "receipt.json").write_bytes(b"{bad json")
    pins[rec_corrupt] = hashlib.sha256(b"{bad json").hexdigest()
    rejected_ids.append(rec_corrupt)
    rec_scope = "7" * 64
    base, raw, pin, _summary = _receipt_for(root, rec_scope, pid="f" * 32)
    (base / "receipt.json").write_bytes(raw)
    pins[rec_scope] = pin
    rejected_ids.append(rec_scope)
    rec_large = "8" * 64
    base = runs / rec_large
    base.mkdir()
    large = base / "receipt.json"
    with open(large, "wb") as handle:
        handle.truncate(16 * 1024 * 1024 + 1)
    digest_large = hashlib.sha256()
    with open(large, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest_large.update(chunk)
    pins[rec_large] = digest_large.hexdigest()
    rejected_ids.append(rec_large)

    # State directory symlink, file state, binding symlink/missing/invalid.
    state_symlink = "9" * 64
    base, raw, pin, _summary = _receipt_for(root, state_symlink)
    (base / "receipt.json").write_bytes(raw)
    pins[state_symlink] = pin
    (states / state_symlink).symlink_to(outside, target_is_directory=True)
    rejected_ids.append(state_symlink)

    state_missing = "aa" * 32
    base, raw, pin, _summary = _receipt_for(root, state_missing)
    (base / "receipt.json").write_bytes(raw)
    pins[state_missing] = pin

    state_file = "bb" * 32
    base, raw, pin, _summary = _receipt_for(root, state_file)
    (base / "receipt.json").write_bytes(raw)
    pins[state_file] = pin
    (states / state_file).write_text("not a dir", encoding="utf-8")
    rejected_ids.append(state_file)

    binding_symlink = "cc" * 32
    base, raw, pin, summary = _receipt_for(root, binding_symlink)
    (base / "receipt.json").write_bytes(raw)
    pins[binding_symlink] = pin
    state_dir = states / binding_symlink
    state_dir.mkdir()
    (state_dir / "binding.json").symlink_to(target)
    rejected_ids.append(binding_symlink)

    binding_missing = "dd" * 32
    base, raw, pin, summary = _receipt_for(root, binding_missing)
    (base / "receipt.json").write_bytes(raw)
    pins[binding_missing] = pin
    (states / binding_missing).mkdir()
    rejected_ids.append(binding_missing)

    binding_invalid = "ee" * 32
    base, raw, pin, summary = _receipt_for(root, binding_invalid)
    (base / "receipt.json").write_bytes(raw)
    pins[binding_invalid] = pin
    state_dir = states / binding_invalid
    state_dir.mkdir()
    (state_dir / "binding.json").write_text("{bad", encoding="utf-8")
    rejected_ids.append(binding_invalid)

    good = "12" * 32
    index_run(root, good)
    write_legacy_registry(state_for(root, good), roles=ROLE_A, profiles=[manual_profile("good")])

    # Rebuild current.json with all entries while keeping good's receipt pin.
    current = json.loads((artifacts / "current.json").read_text(encoding="utf-8"))
    index_pins = {**pins, good: current["runs"][good]}
    current["runs"] = index_pins
    (artifacts / "current.json").write_text(json.dumps(current), encoding="utf-8")

    snap = scoped(root, state_for(root, "34" * 32)).preferences()
    assert snap["roles"]["value"] == ROLE_A
    assert [p["name"] for p in snap["profiles"]] == ["good"]
    detail = next(m for m in snap["migrations"] if m["name"] == "upgrade:initial")["detail"]
    rejected = {item["run_id"]: item["reason"] for item in detail["rejected"]}
    for run_id in rejected_ids:
        assert run_id in rejected, (run_id, rejected)
    assert rejected[rec_symlink] == "receipt_symlink"
    assert rejected[rec_missing] == "receipt_missing"
    assert rejected[rec_corrupt] == "receipt_corrupt"
    assert rejected[rec_scope] == "receipt_scope"
    assert rejected[rec_large] == "receipt_too_large"
    assert rejected[binding_symlink] == "binding_symlink"
    assert rejected[binding_missing] == "binding_missing"
    assert rejected[binding_invalid] == "binding"
    assert "index_entry" in rejected[bad_key]
    assert state_missing not in rejected and missing not in rejected


def test_current_index_and_missing_runs_dir_edges(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    # No artifacts/runs directory: registered entries are skipped without error.
    root = make_project(tmp_path, "no-runs")
    artifacts = root / "artifacts"
    artifacts.mkdir()
    run_id = "56" * 32
    (artifacts / "current.json").write_text(json.dumps({
        "project_id": PID_A, "run_id": run_id, "runs": {run_id: "0" * 64},
    }), encoding="utf-8")
    snap = scoped(root, state_for(root, run_id)).preferences()
    assert snap["profiles"] == []
    assert snap["roles"]["value"]["lead"] == ""

    # Malformed or unsafe indexes are explicit conflicts.
    for index_name, payload in [("bad-json", None), ("wrong-pid", {"project_id": "f" * 32, "runs": {}}),
                                ("bad-runs", {"project_id": PID_A, "runs": []})]:
        case_root = make_project(tmp_path, index_name)
        (case_root / "artifacts").mkdir()
        current = case_root / "artifacts" / "current.json"
        if payload is None:
            current.write_text("{bad", encoding="utf-8")
        elif index_name == "wrong-pid":
            current.write_text(json.dumps(payload), encoding="utf-8")
        else:
            current.write_text(json.dumps(payload), encoding="utf-8")
        assert _error(lambda r=case_root: scoped(r, state_for(r, "78" * 32))) == "PREFERENCE_CONFLICT"
    symlink_root = make_project(tmp_path, "index-symlink")
    (symlink_root / "artifacts").mkdir()
    target = tmp_path / "index-target.json"
    target.write_text(json.dumps({"project_id": PID_A, "runs": {}}), encoding="utf-8")
    (symlink_root / "artifacts" / "current.json").symlink_to(target)
    assert _error(lambda: scoped(symlink_root, state_for(symlink_root, "78" * 32))) == "PREFERENCE_CONFLICT"


def test_legacy_state_rejection_reasons(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    base = tmp_path / "legacy-cases"
    base.mkdir()

    def expect_reject(state: Path, needle: str):
        try:
            pref._legacy_from_state(state, strict=False)
        except pref._LegacyReject as exc:
            assert needle in exc.reason, exc.reason
        else:
            raise AssertionError("expected legacy rejection")

    # Empty directory is simply no legacy data.
    empty = base / "empty"
    empty.mkdir()
    assert pref._legacy_from_state(empty, strict=False) is None

    # Symlinked state directory.
    link_state = base / "link-state"
    target_dir = base / "target-state"
    target_dir.mkdir()
    link_state.symlink_to(target_dir, target_is_directory=True)
    expect_reject(link_state, "symlink")

    # Non-directory state path.
    file_state = base / "file-state"
    file_state.write_text("x", encoding="utf-8")
    expect_reject(file_state, "symlink")

    def sqlite_case(name, rows):
        state = base / name
        state.mkdir()
        with sqlite3.connect(state / "studio.sqlite") as db:
            db.execute("CREATE TABLE settings(id TEXT PRIMARY KEY, resource TEXT, value TEXT)")
            db.executemany("INSERT INTO settings VALUES(?,?,?)", rows)
        return state

    link_db = base / "link-db"
    link_db.mkdir()
    target_db = base / "target.sqlite"
    sqlite3.connect(target_db).close()
    (link_db / "studio.sqlite").symlink_to(target_db)
    expect_reject(link_db, "symlink")

    garbage_db = base / "garbage-db"
    garbage_db.mkdir()
    (garbage_db / "studio.sqlite").write_bytes(b"not a database" * 5)
    expect_reject(garbage_db, "corrupt")

    profile = manual_profile("x")
    good_id = digest_of("profiles", profile)
    expect_reject(sqlite_case("bad-json", [(good_id, "profiles", "{bad")]), "corrupt")
    expect_reject(sqlite_case("non-dict", [(good_id, "profiles", "[]")]), "corrupt")
    expect_reject(sqlite_case("bad-digest", [("0" * 64, "profiles", json.dumps(profile))]), "corrupt")
    expect_reject(sqlite_case("bad-agents", [
        (digest(["agents", {"bad": 1}]), "agents", json.dumps({"bad": 1})),
    ]), "corrupt")
    other_agents = {"default": {"provider": "CODEX", "revision": REV_CODEX}, "disabled": [], "models": {}}
    expect_reject(sqlite_case("multi-agents", [
        (digest(["agents", {"default": {}, "disabled": [], "models": {}}]),
         "agents", json.dumps({"default": {}, "disabled": [], "models": {}})),
        (digest(["agents", other_agents]), "agents", json.dumps(other_agents)),
    ]), "corrupt")
    expect_reject(sqlite_case("bad-item", [
        (digest(["profiles", {"name": "p"}]), "profiles", json.dumps({"name": "p"})),
    ]), "corrupt")

    # team.json variations.
    for name, setup, needle in [
        ("team-symlink", "symlink", "symlink"),
        ("team-json", "bad-json", "corrupt"),
        ("team-state", "bad-state", "corrupt"),
    ]:
        state = base / name
        state.mkdir()
        team_path = state / "team.json"
        if setup == "symlink":
            target_team = base / "team-target.json"
            target_team.write_text("{}", encoding="utf-8")
            team_path.symlink_to(target_team)
        elif setup == "bad-json":
            team_path.write_text("{bad", encoding="utf-8")
        else:
            team_path.write_text(json.dumps({"version": 2, "roles": {}, "receipts": {}}),
                                 encoding="utf-8")
        expect_reject(state, needle)


def test_migration_existing_agents_branch_and_union_disabled(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path, "existing-agents")
    state1 = state_for(root, "11" * 32)
    write_legacy_registry(
        state1,
        agents_values={
            "default": {"provider": "CODEX", "revision": REV_CODEX},
            "model": {"provider": "CODEX", "revision": REV_CODEX, "model": "swift", "effort": "high"},
        },
    )
    reg1 = scoped(root, state1)
    assert reg1.preferences()["agents"]["value"]["default"]["provider"] == "CODEX"
    # A second legacy run disables CODEX and prefers another model: the existing current value
    # stays but the disabled union clears a now-disabled default and keeps old versions.
    state2 = state_for(root, "22" * 32)
    write_legacy_registry(
        state2,
        roles=ROLE_B,
        agents_values={
            "default": {"provider": "CODEBUDDY", "revision": REV_CODEBUDDY},
            "model": {"provider": "CODEBUDDY", "revision": REV_CODEBUDDY,
                      "model": "gpt-6-luna", "effort": "low"},
            "disabled": ["CODEX"],
        },
    )
    reg2 = scoped(root, state2)
    snap = reg2.preferences()
    value = snap["agents"]["value"]
    assert value["disabled"] == ["CODEX"]
    assert value["default"] == {}
    assert value["models"]["CODEX"]["model"] == "swift"
    assert "CODEBUDDY" not in value["models"]
    assert any(entry["id"] == digest(["agents", value]) for entry in snap["history"]["agents"])
    legacy_values = [entry["value"] for entry in snap["history"]["agents"]]
    assert any(item["models"].get("CODEBUDDY", {}).get("model") == "gpt-6-luna"
               for item in legacy_values)
    roles_ids = {entry["id"] for entry in snap["history"]["roles"]}
    assert digest(["roles", ROLE_B]) in roles_ids
    assert snap["roles"]["value"] == ROLE_B


def test_restore_agents_and_roles_edge_errors(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path, "restore")
    state = state_for(root, "c" * 64)
    reg = scoped(root, state)
    runtime = Runtime(state, reg)
    store = _store(root)

    def add_agents(value):
        version = digest(["agents", value])
        with sqlite3.connect(store) as db:
            db.execute(
                "INSERT OR IGNORE INTO history(kind,key,version_id,value,created_at,action,"
                "command_id,actor,prev_id) VALUES('agents','',?,?,?,?,?,?,?)",
                (version, json.dumps(value), "2026-01-01T00:00:00+00:00", "legacy",
                 "seed", "t", None),
            )
        return version

    empty_id = digest(["agents", {"default": {}, "disabled": [], "models": {}}])

    def restore(version, expected=empty_id):
        return reg.dispatch(
            runtime, "preferences", "restore",
            {"kind": "agents", "id": version, "expected_revision": expected}, f"r-{version[:8]}",
        )

    channels = providers_module.catalog
    # Unknown default provider -> AGENT_DISABLED.
    v_unknown = add_agents({"default": {"provider": "GONE", "revision": "1" * 64},
                            "disabled": [], "models": {}})
    assert _error(lambda: restore(v_unknown)) == "AGENT_DISABLED"
    # Not installed / invalid catalog / unsupported / stale revision default channels.
    v_default = add_agents({"default": {"provider": "CODEX", "revision": REV_CODEX},
                            "disabled": [], "models": {}})

    def set_channel(**updates):
        data = default_channels()
        for row in data:
            if row["provider"] == "CODEX":
                for key, val in updates.items():
                    if key == "agent":
                        row["agent"] = {**row["agent"], **val}
                    else:
                        row[key] = val
        monkeypatch.setattr(providers_module, "catalog", lambda: data)

    set_channel(installed=False)
    assert _error(lambda: restore(v_default)) == "CHANNEL_NOT_INSTALLED"
    set_channel(installed=True, agent={"catalog": "invalid"})
    assert _error(lambda: restore(v_default)) == "CHANNEL_CATALOG_INVALID"
    set_channel(installed=True, agent={"supported": False})
    assert _error(lambda: restore(v_default)) == "CHANNEL_UNSAFE"
    set_channel(installed=True, agent={"supported": True}, revision="9" * 64)
    assert _error(lambda: restore(v_default)) == "CHANNEL_REVISION_STALE"
    monkeypatch.setattr(providers_module, "catalog", channels)

    # Disabled provider in models -> AGENT_DISABLED; unknown/catalog-invalid/unsupported models.
    assert reg.dispatch(runtime, "agents", "enable", agent_payload(reg, "CURSOR", enabled=False), "dis")["ok"]
    current = reg.preferences()["agents"]["id"]
    v_disabled_model = add_agents({
        "default": {}, "disabled": [],
        "models": {"CURSOR": {"model": "auto", "effort": "", "revision": REV_CURSOR}},
    })
    assert _error(lambda: restore(v_disabled_model, current)) == "AGENT_DISABLED"
    v_missing_model = add_agents({
        "default": {}, "disabled": [],
        "models": {"GONE": {"model": "x", "effort": "", "revision": "1" * 64}},
    })
    assert _error(lambda: restore(v_missing_model, current)) == "CHANNEL_NOT_INSTALLED"

    set_channel(agent={"catalog": "invalid"})
    assert _error(lambda: restore(v_default, current)) == "CHANNEL_CATALOG_INVALID"
    monkeypatch.setattr(providers_module, "catalog", channels)

    # Roles unknown version and invalid team command id.
    roles_current = reg.preferences()["roles"]["id"]
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "roles", "id": "f" * 64, "expected_revision": roles_current}, "roles-missing",
    )) == "PREFERENCE_VERSION_NOT_FOUND"
    assert _error(lambda: reg.dispatch(runtime, "team", "save", {"roles": ROLE_A}, "")) == "INVALID_COMMAND_ID"
    # Non-dict and malformed restore payloads.
    assert _error(lambda: reg.dispatch(runtime, "preferences", "chat", [], "bad-payload")) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "agents", "id": "", "expected_revision": current}, "bad-id",
    )) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "agents", "id": "x" * 129, "expected_revision": current}, "long-id",
    )) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "agents", "id": "a" * 64}, "missing-expected",
    )) == "PREFERENCE_INVALID"
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "restore",
        {"kind": "chat", "key": "L1", "id": "a" * 64, "expected_revision": "", "extra": 1},
        "extra-restore",
    )) == "PREFERENCE_INVALID"


def test_per_run_migration_corrupt_current_state_explicit(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path, "per-run-corrupt")
    first = state_for(root, "11" * 32)
    write_legacy_registry(first, roles=ROLE_A)
    scoped(root, first)
    second = state_for(root, "22" * 32)
    write_legacy_registry(second, roles=ROLE_B)
    (second / "team.json").write_text("{bad", encoding="utf-8")
    assert _error(lambda: scoped(root, second)) == "PREFERENCE_CORRUPT"


def test_legacy_registry_preferences_snapshot_and_rejection(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    state = tmp_path / "legacy-state"
    write_legacy_registry(
        state,
        roles=ROLE_A,
        profiles=[manual_profile("legacy-p")],
        agents_values={"disabled": ["CURSOR"]},
        teams_payload=[team_template("legacy-t")],
        templates_payload=[template_config("legacy-r")],
    )
    reg = Registry(state)
    snap = reg.preferences()
    assert snap["schema"] == 1 and snap["project_id"] == ""
    assert snap["roles"]["value"] == ROLE_A
    assert snap["agents"]["value"]["disabled"] == ["CURSOR"]
    assert [p["name"] for p in snap["profiles"]] == ["legacy-p"]
    assert [team["name"] for team in snap["teams"]] == ["legacy-t"]
    assert [tpl["name"] for tpl in snap["templates"]] == ["legacy-r"]
    assert snap["chat"]["L2"] is None
    assert snap["history"] == {"agents": [], "roles": [],
                               "chat": {layer: [] for layer in ("L1", "L2", "L3", "L4", "L5")}}
    assert _error(lambda: reg.chat_preference("L6")) == "PREFERENCE_INVALID"
    assert reg.chat_preference("L2") is None
    runtime = Runtime(state, reg)
    selection = {"mode": "cli", "provider": "CODEX", "model": "swift", "effort": "high",
                 "revision": REV_CODEX, "local": False}
    assert _error(lambda: reg.dispatch(
        runtime, "preferences", "chat",
        {"layer": "L2", "selection": selection, "expected_revision": ""}, "legacy-chat",
    )) == "PREFERENCE_CONFLICT"


def test_agent_enabled_cli_uses_project_state(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path, "enabled")
    state = state_for(root, "c" * 64)
    reg = scoped(root, state)
    runtime = Runtime(state, reg)
    profile = {"mode": "cli", "provider": "CURSOR"}
    assert reg.agent_enabled(profile) is True
    reg.dispatch(runtime, "agents", "enable", agent_payload(reg, "CURSOR", enabled=False), "disable")
    assert reg.agent_enabled(profile) is False
    assert reg.agent_enabled({"mode": "manual", "provider": "CURSOR"}) is True


def test_registry_init_error_mapping_and_state_paths(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path, "init-errors")
    # only one of project_root / project_id.
    assert _error(lambda: Registry(state_for(root, "c" * 64), project_root=root)) == "PREFERENCE_CONFLICT"
    # State path is a symlink.
    real_state = tmp_path / "real-state"
    real_state.mkdir()
    link_state = tmp_path / "link-state"
    link_state.symlink_to(real_state, target_is_directory=True)
    assert _error(lambda: scoped(root, link_state)) == "PREFERENCE_CONFLICT"
    # Parent of state path is a regular file -> OSError mapping.
    blocking = tmp_path / "blocking-file"
    blocking.write_text("x", encoding="utf-8")
    assert _error(lambda: scoped(root, blocking / "state")) == "PREFERENCE_UNAVAILABLE"
    # sqlite failure during store open and migration mapping.
    import sqlite3 as _sqlite

    def fail_open(*_args, **_kwargs):
        raise _sqlite.OperationalError("database is locked")

    monkeypatch.setattr(pref, "open_project", fail_open)
    assert _error(lambda: scoped(root, state_for(root, "d" * 64))) == "PREFERENCE_UNAVAILABLE"
    monkeypatch.undo()
    install_channels(monkeypatch)
    root2 = make_project(tmp_path, "init-migrate-errors")

    def fail_migrate(*_args, **_kwargs):
        raise _sqlite.OperationalError("database is locked")

    monkeypatch.setattr(pref, "migrate", fail_migrate)
    assert _error(lambda: scoped(root2, state_for(root2, "e" * 64))) == "PREFERENCE_UNAVAILABLE"
