"""Project preference store: persistence, scope boundaries, upgrade and recovery."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from factorlab.jobs import agents, providers, team
from factorlab.jobs.registry import Registry, digest
from pref_support import (
    OPTIONS,
    PID_A,
    PID_B,
    REV_CODEBUDDY,
    REV_CODEX,
    REV_CURSOR,
    ROLE_A,
    ROLE_B,
    ROLE_C,
    Runtime,
    agent_payload,
    agent_revision,
    channel_revision,
    chat_selection,
    digest_of,
    index_run,
    install_channels,
    make_project,
    manual_profile,
    project_rows,
    scoped,
    state_for,
    team_template,
    template_config,
    write_legacy_registry,
)


def _store(root: Path) -> Path:
    return root / "artifacts" / "preferences" / "studio.sqlite"


def _error(callable_):
    try:
        callable_()
    except ValueError as exc:
        return str(exc)
    return None


def test_legacy_registry_standalone_unchanged(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    state = tmp_path / "standalone-state"
    registry = Registry(state)
    runtime = Runtime(state, registry)
    profile = manual_profile("legacy-only")
    saved = registry.dispatch(runtime, "profiles", "save", profile, "legacy-profile")
    assert saved == {"ok": True, "id": digest(["profiles", profile])}
    assert registry.profile(saved["id"])["name"] == "legacy-only"
    reg = agent_payload(registry)
    res = registry.dispatch(runtime, "agents", "default", reg, "legacy-agent")
    assert res["ok"] and res["id"] == agent_revision(registry)
    roles = registry.dispatch(runtime, "team", "save", {"roles": ROLE_A}, "legacy-team")
    assert roles == {"ok": True, "roles": ROLE_A}
    assert team.load(state) == ROLE_A
    assert (state / "team.json").is_file()
    assert not (root / "artifacts" / "preferences").exists()


def test_project_persists_across_restart_and_run_switch(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    state_a = state_for(root, "a" * 64)
    state_b = state_for(root, "b" * 64)
    registry_a = scoped(root, state_a)
    assert _store(root).is_file()
    runtime_a = Runtime(state_a, registry_a)

    profile = manual_profile("p1")
    p_id = registry_a.dispatch(runtime_a, "profiles", "save", profile, "p1")["id"]
    assert p_id == digest(["profiles", profile])
    team_tpl = team_template("team-a")
    t_id = registry_a.dispatch(runtime_a, "teams", "save", team_tpl, "t1")["id"]
    research_tpl = template_config("research-a")
    r_id = registry_a.dispatch(runtime_a, "templates", "save",
                               {"name": "research-a", "config": research_tpl}, "r1")["id"]

    r_default = registry_a.dispatch(
        runtime_a, "agents", "default", agent_payload(registry_a, "CODEBUDDY"), "a-default"
    )
    r_model = registry_a.dispatch(
        runtime_a,
        "agents",
        "defaults",
        agent_payload(registry_a, "CODEX", model="swift", effort="high"),
        "a-model",
    )
    assert r_default["ok"] and r_model["ok"]
    r_disable = registry_a.dispatch(
        runtime_a,
        "agents",
        "enable",
        agent_payload(registry_a, "CURSOR", enabled=False),
        "a-disable",
    )
    assert r_disable["ok"]
    r_roles = registry_a.dispatch(runtime_a, "team", "save", {"roles": ROLE_A}, "a-roles")
    assert r_roles == {"ok": True, "roles": ROLE_A}
    assert runtime_a.extra_calls == []
    sel = chat_selection()
    r_chat = registry_a.dispatch(
        runtime_a,
        "preferences",
        "chat",
        {"layer": "L2", "selection": sel, "expected_revision": ""},
        "a-chat",
    )
    assert r_chat == {"ok": True, "layer": "L2", "id": digest(["chat", "L2", sel]), "selection": sel}

    before = registry_a.preferences()
    assert before["chat"]["L2"]["value"] == sel
    assert before["chat"]["L1"] is None

    # Same run restart: new Registry over same state reads the project store.
    restarted = scoped(root, state_a)
    assert restarted.preferences() == before
    assert restarted.profile(p_id)["id"] == p_id
    assert [item["id"] for item in restarted.list("profiles")] == [p_id]
    assert [item["id"] for item in restarted.list("teams")] == [t_id]
    assert [item["id"] for item in restarted.list("templates")] == [r_id]
    assert team.load(state_a) == ROLE_A
    assert restarted.agents_state()["id"] == before["agents"]["id"]

    # Switch to a fresh run: same project settings remain, run data does not transfer.
    registry_b = scoped(root, state_b)
    snap = registry_b.preferences()
    assert snap["agents"] == before["agents"]
    assert snap["roles"] == before["roles"]
    assert snap["chat"] == before["chat"]
    assert [i["id"] for i in snap["profiles"]] == [p_id]
    assert [i["id"] for i in snap["teams"]] == [t_id]
    assert [i["id"] for i in snap["templates"]] == [r_id]
    assert team.load(state_b) == ROLE_A
    assert registry_b.list("records") == []
    assert registry_a.list("records") != []
    catalog = {r["provider"]: r["agent"] for r in agents.catalog(registry_b)}
    assert catalog["CODEBUDDY"]["preferred"] and catalog["CODEBUDDY"]["is_default"]
    assert catalog["CODEX"]["model"] == "swift" and catalog["CODEX"]["effort"] == "high"
    assert catalog["CURSOR"]["enabled"] is False
    # Switching back keeps everything and creates no duplicate history.
    assert scoped(root, state_a).preferences() == before


def test_two_projects_and_bad_bindings_are_isolated(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root_a = make_project(tmp_path, "a", PID_A)
    root_b = make_project(tmp_path, "b", PID_B)
    reg_a = scoped(root_a, state_for(root_a, "a" * 64), PID_A)
    runtime_a = Runtime(state_for(root_a, "a" * 64), reg_a)
    payload = manual_profile("same-name")
    saved = reg_a.dispatch(runtime_a, "profiles", "save", payload, "a-p1")
    assert saved == {"ok": True, "id": digest(["profiles", payload])}
    sel = chat_selection(provider="LOCAL_RECIPE", mode="local", model="local-fast", effort="low",
                         revision="9" * 64, local=True)
    reg_a.dispatch(runtime_a, "preferences", "chat",
                   {"layer": "L1", "selection": sel, "expected_revision": ""}, "a-chat")
    # Project B starts empty even with the same content.
    reg_b = scoped(root_b, state_for(root_b, "b" * 64), PID_B)
    snap_b = reg_b.preferences()
    assert snap_b["profiles"] == []
    assert all(item is None for item in snap_b["chat"].values())
    snapshot = reg_b.agents_state()
    assert snapshot["default"] == {} and snapshot["disabled"] == [] and snapshot["models"] == {}

    # Wrong project_id for a root / project store copied across projects.
    assert _error(lambda: Registry(tmp_path / "other", project_root=root_a, project_id=PID_B)) == "PREFERENCE_CONFLICT"
    assert _error(lambda: Registry(tmp_path / "other", project_root=root_a)) == "PREFERENCE_CONFLICT"
    assert _error(lambda: Registry(tmp_path / "other", project_id=PID_A)) == "PREFERENCE_CONFLICT"
    shutil.copytree(root_a / "artifacts" / "preferences", root_b / "artifacts" / "preferences", dirs_exist_ok=True)
    assert _error(lambda: scoped(root_b, state_for(root_b, "x" * 64), PID_B)) == "PREFERENCE_CONFLICT"


@pytest.mark.parametrize("swap", ["directory", "file", "journal", "hardlink"])
def test_revalidate_preference_location_before_reads_and_writes(tmp_path, monkeypatch, swap):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    state = state_for(root, "a" * 64)
    reg = scoped(root, state)
    runtime = Runtime(state, reg)
    folder = root / "artifacts" / "preferences"
    path = folder / "studio.sqlite"
    original = path.read_bytes()
    outside = tmp_path / "outside"
    if swap == "directory":
        folder.rename(outside)
        folder.symlink_to(outside, target_is_directory=True)
    elif swap == "file":
        path.rename(outside)
        path.symlink_to(outside)
    elif swap == "hardlink":
        os.link(path, outside)
    else:
        outside.write_bytes(b"UNRELATED")
        (folder / "studio.sqlite-journal").symlink_to(outside)
    assert _error(reg.preferences) == "PREFERENCE_CONFLICT"
    assert _error(lambda: reg.dispatch(runtime, "team", "save", {"roles": ROLE_A}, "unsafe")) == "PREFERENCE_CONFLICT"
    assert path.read_bytes() == original
    assert not reg.list("records")
    if swap == "journal":
        assert outside.read_bytes() == b"UNRELATED"


def test_symlinked_roots_and_store_paths_are_rejected(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    real = make_project(tmp_path, "real", PID_A)

    def open_root(root: Path, name: str = "s"):
        return Registry(tmp_path / name, project_root=root, project_id=PID_A)

    link_root = tmp_path / "link-root"
    link_root.symlink_to(real, target_is_directory=True)
    assert _error(lambda: open_root(link_root, "s1")) == "PREFERENCE_CONFLICT"

    root2 = make_project(tmp_path, "r2", PID_A)
    (root2 / "artifacts").mkdir()
    target = tmp_path / "outside"
    target.mkdir()
    (root2 / "artifacts" / "preferences").symlink_to(target, target_is_directory=True)
    assert _error(lambda: open_root(root2, "s2")) == "PREFERENCE_CONFLICT"

    root3 = make_project(tmp_path, "r3", PID_A)
    (root3 / "artifacts").symlink_to(target, target_is_directory=True)
    assert _error(lambda: open_root(root3, "s3")) == "PREFERENCE_CONFLICT"

    root4 = make_project(tmp_path, "r4", PID_A)
    prefs = root4 / "artifacts" / "preferences"
    prefs.mkdir(parents=True)
    outside_db = tmp_path / "outside.sqlite"
    outside_db.write_bytes(b"")
    (prefs / "studio.sqlite").symlink_to(outside_db)
    assert _error(lambda: open_root(root4, "s4")) == "PREFERENCE_CONFLICT"

    # Symlinked binding marker in a state dir is rejected too.
    root5 = make_project(tmp_path, "r5", PID_A)
    reg = scoped(root5, state_for(root5, "r" * 64))
    assert reg is not None
    marker = state_for(root5, "r" * 64) / "project-preferences.json"
    backup = marker.read_bytes()
    marker.unlink()
    target_marker = tmp_path / "marker-target.json"
    target_marker.write_bytes(backup)
    marker.symlink_to(target_marker)
    assert _error(lambda: team.load(state_for(root5, "r" * 64))) == "PREFERENCE_CONFLICT"


def test_initial_upgrade_enumerates_registered_runs_for_new_run(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    old_id = "c" * 64
    new_id = "d" * 64
    summary = index_run(root, old_id, framework="0.0.1-old")
    assert summary["project_id"] == PID_A
    old_state = state_for(root, old_id)
    profile = manual_profile("legacy-profile")
    team_tpl = team_template("legacy-team")
    research_tpl = template_config("legacy-template")
    write_legacy_registry(
        old_state,
        roles=ROLE_A,
        agents_values={
            "default": {"provider": "CODEX", "revision": REV_CODEX},
            "model": {"provider": "CODEX", "revision": REV_CODEX, "model": "swift", "effort": "high"},
            "disabled": ["CURSOR"],
        },
        profiles=[profile],
        teams_payload=[team_tpl],
        templates_payload=[research_tpl],
    )
    # Legacy run data that must never be migrated.
    with sqlite3.connect(old_state / "studio.sqlite") as db:
        db.execute(
            "INSERT INTO model_grants VALUES(?,?)",
            ("run-old", digest({"legacy": True})),
        )
        db.execute("INSERT INTO attempts VALUES(?,?)", ("handoff-old", "requested"))
    old_team_bytes = (old_state / "team.json").read_bytes()
    old_db_bytes = (old_state / "studio.sqlite").read_bytes()
    # The upgrade opens a brand new run whose own state has no settings.
    new_state = state_for(root, new_id)
    reg = scoped(root, new_state)
    snap = reg.preferences()
    assert snap["project_id"] == PID_A
    assert snap["agents"]["value"]["default"] == {"provider": "CODEX", "revision": REV_CODEX}
    assert snap["agents"]["value"]["models"] == {
        "CODEX": {"model": "swift", "effort": "high", "revision": REV_CODEX}
    }
    assert snap["agents"]["value"]["disabled"] == ["CURSOR"]
    assert snap["roles"]["value"] == ROLE_A
    assert [p["id"] for p in snap["profiles"]] == [digest_of("profiles", profile)]
    assert [p["id"] for p in snap["teams"]] == [digest_of("teams", team_tpl)]
    normalized_tpl = scoped(root, new_state).validate(research_tpl, OPTIONS)
    assert [p["id"] for p in snap["templates"]] == [
        digest(["templates", {"name": "legacy-template", "config": normalized_tpl}])
    ]
    assert snap["history"]["roles"][0]["value"] == ROLE_A
    assert snap["history"]["roles"][0]["action"] == "legacy"
    upgrade = next(m for m in snap["migrations"] if m["name"] == "upgrade:initial")
    assert old_id in json.dumps(upgrade["detail"])
    # Old files are untouched; receipts/grants/attempts from the old run do not leak.
    assert (old_state / "team.json").read_bytes() == old_team_bytes
    assert (old_state / "studio.sqlite").read_bytes() == old_db_bytes
    assert reg.list("records") == []
    assert not reg.granted({"run_id": "run-old", "config": {}})
    with sqlite3.connect(_store(root)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert not {"journal", "model_grants", "attempts", "intents"} & tables
        assert project_rows(_store(root), "commands") == []
    # Reopening does not enumerate or import again.
    reopened = scoped(root, state_for(root, new_id))
    snap2 = reopened.preferences()
    assert snap2 == snap
    # The old run can still be opened later with the same framework: no overwrite.
    old_reg = scoped(root, old_state)
    assert old_reg.preferences() == snap2


def test_upgrade_conflicts_keep_history_and_never_reenable(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    run1 = "11" * 32
    run2 = "22" * 32
    new_run = "33" * 32
    p1 = manual_profile("p1")
    p2 = manual_profile("p2")
    index_run(root, run1)
    s1 = state_for(root, run1)
    write_legacy_registry(
        s1,
        roles=ROLE_A,
        agents_values={
            "default": {"provider": "CODEX", "revision": REV_CODEX},
            "model": {"provider": "CODEX", "revision": REV_CODEX, "model": "swift", "effort": "high"},
        },
        profiles=[p1],
    )
    index_run(root, run2)
    s2 = state_for(root, run2)
    write_legacy_registry(
        s2,
        roles=ROLE_B,
        agents_values={
            "default": {"provider": "CODEBUDDY", "revision": REV_CODEBUDDY},
            "model": {"provider": "CODEX", "revision": REV_CODEX, "model": "mini", "effort": ""},
            "disabled": ["CURSOR"],
        },
        profiles=[p2],
    )
    reg = scoped(root, state_for(root, new_run))
    snap = reg.preferences()
    # Immutable versions from both sources are preserved.
    assert {p["id"] for p in snap["profiles"]} == {
        digest_of("profiles", p1),
        digest_of("profiles", p2),
    }
    # Conflicting role defaults are kept in history but not guessed as current.
    assert snap["roles"]["value"] == {"lead": "", "researcher": "", "engineer": "", "reviewer": "", "analyst": ""}
    role_versions = {entry["id"] for entry in snap["history"]["roles"]}
    assert role_versions == {digest(["roles", ROLE_A]), digest(["roles", ROLE_B])}
    # Conflicting agents default/model are not applied; disabled is unioned (fail closed).
    value = snap["agents"]["value"]
    assert value["disabled"] == ["CURSOR"]
    assert value["default"] == {}
    assert "CODEX" not in value["models"]
    assert digest(["agents", value]) == snap["agents"]["id"]
    conflicts = json.dumps(
        next(m for m in snap["migrations"] if m["name"] == "upgrade:initial")["detail"]
    )
    assert run1 in conflicts and run2 in conflicts and "conflicts" in conflicts
    # Catalog never auto-enables a disabled source channel or substitutes a model.
    catalog = {r["provider"]: r["agent"] for r in agents.catalog(reg)}
    assert catalog["CURSOR"]["enabled"] is False
    assert catalog["CODEX"]["model"] == "" and catalog["CODEX"]["effort"] == ""


def test_unregistered_or_tampered_runs_are_rejected(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    good_run = "a" * 64
    bad_run = "b" * 64
    index_run(root, good_run)
    write_legacy_registry(state_for(root, good_run), roles=ROLE_A, profiles=[manual_profile("good")])
    index_run(root, bad_run)
    write_legacy_registry(state_for(root, bad_run), roles=ROLE_B, profiles=[manual_profile("bad")])
    # Tamper with bad run's receipt after pinning.
    receipt = root / "artifacts" / "runs" / bad_run / "receipt.json"
    receipt.write_text(receipt.read_text() + " ", encoding="utf-8")
    # Also an unrelated unregistered state directory must never be read.
    unregistered = state_for(root, "e" * 64)
    write_legacy_registry(unregistered, roles=ROLE_C, profiles=[manual_profile("unregistered")])
    reg = scoped(root, state_for(root, "f" * 64))
    snap = reg.preferences()
    assert snap["roles"]["value"] == ROLE_A
    assert [p["name"] for p in snap["profiles"]] == ["good"]
    upgrade = next(m for m in snap["migrations"] if m["name"] == "upgrade:initial")
    detail = json.dumps(upgrade["detail"])
    assert bad_run in detail and "rejected" in detail
    assert digest(["roles", ROLE_C]) not in {
        entry["id"] for entry in snap["history"]["roles"]
    }
    assert "unregistered" not in json.dumps(snap)

    # A binding mismatch (state directory moved to another run id) is rejected.
    root2 = make_project(tmp_path, "r2")
    moved_from = "9" * 64
    moved_to = "8" * 64
    index_run(root2, moved_to)
    other_state = state_for(root2, moved_from)
    other_state.mkdir(parents=True, exist_ok=True)
    write_legacy_registry(other_state, roles=ROLE_A)
    (other_state / "binding.json").write_text(json.dumps({
        "project_id": PID_A,
        "run_id": moved_from,
        "releases": {"dataset/sample/v1": "0" * 64},
    }), encoding="utf-8")
    shutil.copytree(other_state, state_for(root2, moved_to), dirs_exist_ok=True)
    snap2 = scoped(root2, state_for(root2, "7" * 64)).preferences()
    assert snap2["roles"]["value"]["lead"] == ""
    assert "binding" in json.dumps(snap2["migrations"])

def test_per_run_migration_never_overwrites_existing_current(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    s1 = text_state = state_for(root, "s1")
    write_legacy_registry(text_state, roles=ROLE_A, profiles=[manual_profile("p1")])
    reg1 = scoped(root, s1)
    assert reg1.preferences()["roles"]["value"] == ROLE_A
    s2 = state_for(root, "s2")
    write_legacy_registry(s2, roles=ROLE_B, agents_values={"disabled": ["CURSOR"]},
                          profiles=[manual_profile("p2")])
    reg2 = scoped(root, s2)
    snap = reg2.preferences()
    assert snap["roles"]["value"] == ROLE_A
    assert digest(["roles", ROLE_B]) in {e["id"] for e in snap["history"]["roles"]}
    assert snap["agents"]["value"]["disabled"] == ["CURSOR"]
    assert {p["name"] for p in snap["profiles"]} == {"p1", "p2"}
    # Opening the first state again does not roll back to its old roles.
    assert scoped(root, s1).preferences()["roles"]["value"] == ROLE_A


def test_single_transaction_rolls_back_both_databases(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    state = state_for(root, "r" * 64)
    reg = scoped(root, state)
    runtime = Runtime(state, reg)
    first = manual_profile("first")
    assert reg.dispatch(runtime, "profiles", "save", first, "ok-first")["ok"]
    run_db = state / "studio.sqlite"
    with sqlite3.connect(run_db) as db:
        db.execute(
            "CREATE TRIGGER block_journal BEFORE INSERT ON journal "
            "BEGIN SELECT RAISE(ABORT, 'blocked journal'); END"
        )
    assert _error(
        lambda: reg.dispatch(runtime, "profiles", "save", manual_profile("blocked-1"), "blocked-1")
    ) == "PREFERENCE_UNAVAILABLE"
    assert [p["name"] for p in reg.list("profiles")] == ["first"]
    with sqlite3.connect(run_db) as db:
        assert db.execute("SELECT 1 FROM journal WHERE command_id='blocked-1'").fetchone() is None
        db.execute("DROP TRIGGER block_journal")

    with sqlite3.connect(_store(root)) as db:
        db.execute(
            "CREATE TRIGGER block_items BEFORE INSERT ON items "
            "BEGIN SELECT RAISE(ABORT, 'database or disk is full'); END"
        )
    assert _error(
        lambda: reg.dispatch(runtime, "profiles", "save", manual_profile("blocked-2"), "blocked-2")
    ) == "PREFERENCE_UNAVAILABLE"
    assert [p["name"] for p in reg.list("profiles")] == ["first"]
    with sqlite3.connect(run_db) as db:
        assert db.execute("SELECT 1 FROM journal WHERE command_id='blocked-2'").fetchone() is None
        assert db.execute("SELECT COUNT(*) FROM intents").fetchone()[0] == 0
    with sqlite3.connect(_store(root)) as db:
        db.execute("DROP TRIGGER block_items")


def test_concurrent_writers_cas_and_cross_run_replay(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    state_a = state_for(root, "a" * 64)
    state_b = state_for(root, "b" * 64)
    reg_a = scoped(root, state_a)
    reg_b = scoped(root, state_b)
    rt_a, rt_b = Runtime(state_a, reg_a), Runtime(state_b, reg_b)
    s1 = chat_selection("swift", "high")
    s2 = chat_selection("mini", "low")

    def save_chat(reg, rt, selection, key):
        try:
            return reg.dispatch(
                rt, "preferences", "chat",
                {"layer": "L2", "selection": selection, "expected_revision": ""}, key,
            )
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda args: save_chat(*args), [(reg_a, rt_a, s1, "c1"), (reg_b, rt_b, s2, "c2")]))
    assert sum(isinstance(r, dict) and r.get("ok") for r in results) == 1
    assert results.count("STALE_PREFERENCE") == 1
    winning = next(r for r in results if isinstance(r, dict))
    winning_cmd, winning_rt, winning_reg = (
        ("c1", rt_a, reg_a) if results[0] is winning else ("c2", rt_b, reg_b)
    )
    winner = reg_a.preferences()["chat"]["L2"]["value"]
    assert winner in (s1, s2)
    assert len(reg_a.preferences()["history"]["chat"]["L2"]) == 1
    # Move the stored preference to a new value/version before replaying the old command.
    new_sel = s2 if winner == s1 else s1
    current = reg_b.dispatch(
        rt_b, "preferences", "chat",
        {"layer": "L2", "selection": new_sel,
         "expected_revision": reg_b.preferences()["chat"]["L2"]["id"]},
        "c-next",
    )
    assert current["ok"]
    current_after = reg_b.preferences()["chat"]["L2"]["value"]
    assert current_after == new_sel
    # Same command id with same payload from another run replays its receipt without rollback.
    replay_reg, replay_rt = (reg_b, rt_b) if winning_reg is reg_a else (reg_a, rt_a)
    replay_result = replay_reg.dispatch(
        replay_rt, "preferences", "chat",
        {"layer": "L2", "selection": winner, "expected_revision": ""}, winning_cmd,
    )
    assert replay_result["ok"] and replay_result["selection"] == winner
    assert replay_result == winning
    assert replay_reg.preferences()["chat"]["L2"]["value"] == current_after
    assert _error(lambda: replay_reg.dispatch(
        replay_rt, "preferences", "chat",
        {"layer": "L2", "selection": chat_selection("auto", "", provider="CURSOR", revision=REV_CURSOR),
         "expected_revision": ""}, winning_cmd,
    )) == "IDEMPOTENCY_CONFLICT"

    # Concurrent agents updates from two run registries: one winner, one stale.
    rev = agent_revision(reg_a)
    assert agent_revision(reg_b) == rev

    def update_agent(reg, rt, provider, key):
        payload = {
            "provider": provider,
            "revision": channel_revision(reg, provider),
            "expected_revision": rev,
        }
        try:
            return reg.dispatch(rt, "agents", "default", payload, key)
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        agent_results = list(pool.map(
            lambda args: update_agent(*args),
            [(reg_a, rt_a, "CODEX", "ad1"), (reg_b, rt_b, "CODEBUDDY", "ad2")],
        ))
    assert sum(isinstance(r, dict) and r.get("ok") for r in agent_results) == 1
    assert "AGENT_SETTINGS_STALE" in agent_results
    agent_default = reg_a.preferences()["agents"]["value"]["default"]
    assert agent_default["provider"] in ("CODEX", "CODEBUDDY")

    # Roles: newer save wins; replay of the older command from another run does not roll it back.
    assert reg_a.dispatch(rt_a, "team", "save", {"roles": ROLE_A}, "roles-old")["ok"]
    assert reg_a.dispatch(rt_a, "team", "save", {"roles": ROLE_B}, "roles-new")["ok"]
    assert team.load(state_b) == ROLE_B
    replay_roles = reg_b.dispatch(rt_b, "team", "save", {"roles": ROLE_A}, "roles-old")
    assert replay_roles == {"ok": True, "roles": ROLE_A}
    assert team.load(state_a) == ROLE_B
    assert _error(lambda: reg_b.dispatch(rt_b, "team", "save", {"roles": ROLE_C}, "roles-old")) == "IDEMPOTENCY_CONFLICT"
    # Same-run replay of an older command keeps returning its receipt without rollback.
    assert reg_a.dispatch(rt_a, "team", "save", {"roles": ROLE_A}, "roles-old") == {"ok": True, "roles": ROLE_A}
    assert team.load(state_a) == ROLE_B


def test_corrupt_truncated_and_unavailable_store_errors(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    reg = scoped(root, state_for(root, "r" * 64))
    runtime = Runtime(state_for(root, "r" * 64), reg)
    profile = manual_profile("p")
    assert reg.dispatch(runtime, "profiles", "save", profile, "p1")["ok"]
    store = _store(root)
    good_bytes = store.read_bytes()

    other_state = state_for(root, "x" * 64)
    store.write_bytes(b"not a sqlite database at all" * 10)
    assert _error(lambda: scoped(root, other_state)) == "PREFERENCE_CORRUPT"
    store.write_bytes(b"")
    assert _error(lambda: scoped(root, other_state)) == "PREFERENCE_CORRUPT"
    store.write_bytes(good_bytes)

    # Digest mismatch in a stored value is explicit corruption.
    with sqlite3.connect(store) as db:
        db.execute("UPDATE items SET value=? WHERE kind='profiles'", (json.dumps(manual_profile("tampered")),))
    assert _error(lambda: reg.list("profiles")) == "PREFERENCE_CORRUPT"
    assert _error(lambda: reg.preferences()) == "PREFERENCE_CORRUPT"
    with sqlite3.connect(store) as db:
        db.execute("DELETE FROM items")
        db.execute(
            "INSERT INTO items(kind,id,value,created_at,command_id,actor,origin) VALUES(?,?,?,?,?,?,?)",
            ("profiles", digest(["profiles", profile]), json.dumps(profile), "2026-01-01T00:00:00+00:00", "p1", "t", "local"),
        )
    assert reg.list("profiles")[0]["name"] == "p"

    with sqlite3.connect(store) as db:
        db.execute("UPDATE meta SET value='99' WHERE key='schema'")
    assert _error(lambda: scoped(root, other_state)) == "PREFERENCE_CONFLICT"
    with sqlite3.connect(store) as db:
        db.execute("UPDATE meta SET value='1' WHERE key='schema'")

    # Readonly/unwritable directory: explicit I/O error, no partial change.
    prefs_dir = store.parent
    old_mode = stat.S_IMODE(prefs_dir.stat().st_mode)
    try:
        prefs_dir.chmod(0o500)
        assert _error(
            lambda: reg.dispatch(Runtime(state_for(root, "r" * 64), reg), "profiles", "save",
                                 manual_profile("ro"), "ro1")
        ) == "PREFERENCE_UNAVAILABLE"
    finally:
        prefs_dir.chmod(old_mode)
    assert [p["name"] for p in reg.list("profiles")] == ["p"]
    # Missing store after binding is explicit corruption, never a silent reset.
    store.unlink()
    assert _error(lambda: reg.preferences()) == "PREFERENCE_CORRUPT"
    assert _error(lambda: team.load(state_for(root, "r" * 64))) == "PREFERENCE_CORRUPT"


def test_team_binding_validation_and_direct_team_interface(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    state = state_for(root, "r" * 64)
    reg = scoped(root, state)
    runtime = Runtime(state, reg)
    profile = manual_profile("team-profile")
    pid = reg.dispatch(runtime, "profiles", "save", profile, "tp1")["id"]
    roles = {"lead": pid, "researcher": "", "engineer": "", "reviewer": "manual", "analyst": ""}
    result = reg.dispatch(runtime, "team", "save", {"roles": roles}, "ts1")
    assert result == {"ok": True, "roles": roles}
    assert runtime.extra_calls == []
    assert team.load(state) == roles
    marker = json.loads((state / "project-preferences.json").read_text(encoding="utf-8"))
    assert marker["version"] == 1 and marker["project_id"] == PID_A and marker["root"]
    assert _error(lambda: reg.dispatch(runtime, "team", "save", {"roles": roles, "extra": 1}, "ts-bad")) == "INVALID_COMMAND"
    missing = {"lead": "f" * 64, "researcher": "", "engineer": "", "reviewer": "", "analyst": ""}
    assert _error(lambda: reg.dispatch(runtime, "team", "save", {"roles": missing}, "ts-missing")) == "PROFILE_NOT_FOUND"
    assert _error(lambda: reg.dispatch(runtime, "team", "save", {"roles": {"lead": "manual"}}, "ts-roles")) == "INVALID_ROLES"

    # Direct legacy team API routes through project store when bound.
    direct_roles = ROLE_B
    assert team.save(state, direct_roles, "direct-1") == {"ok": True, "roles": direct_roles}
    assert team.load(state) == direct_roles
    hist_before = len(reg.preferences()["history"]["roles"])
    assert team.save(state, dict(direct_roles), "direct-1") == {"ok": True, "roles": direct_roles}
    assert len(reg.preferences()["history"]["roles"]) == hist_before
    assert _error(lambda: team.save(state, ROLE_C, "direct-1")) == "IDEMPOTENCY_CONFLICT"
    assert _error(lambda: team.save(state, {"lead": "manual"}, "direct-2")) == "INVALID_ROLES"
    assert _error(lambda: team.save(state, ROLE_C, "bad\nid")) == "INVALID_COMMAND_ID"
    assert team.load(state) == direct_roles

    # Marker tampering / relative root pointing elsewhere is rejected.
    raw_marker = json.loads((state / "project-preferences.json").read_text(encoding="utf-8"))
    (state / "project-preferences.json").write_text(
        json.dumps({**raw_marker, "project_id": PID_B}), encoding="utf-8"
    )
    assert _error(lambda: team.load(state)) == "PREFERENCE_CONFLICT"
    other = make_project(tmp_path, "other", PID_B)
    (state / "project-preferences.json").write_text(
        json.dumps({**raw_marker, "root": os.path.relpath(other, state)}), encoding="utf-8"
    )
    assert _error(lambda: team.load(state)) == "PREFERENCE_CONFLICT"
    (state / "project-preferences.json").write_text(json.dumps(raw_marker), encoding="utf-8")
    assert team.load(state) == direct_roles


def test_settings_operations_never_call_models_or_tools(tmp_path, monkeypatch):
    import http.client
    import subprocess

    from factorlab.jobs import bridge

    state_channels = install_channels(monkeypatch)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("unexpected external or executable call")

    monkeypatch.setattr(bridge, "request_proposal", forbidden)
    monkeypatch.setattr(team, "_fetch_models", forbidden)
    monkeypatch.setattr(providers, "smoke", forbidden)
    monkeypatch.setattr(http.client, "HTTPConnection", forbidden)
    monkeypatch.setattr(http.client, "HTTPSConnection", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)

    root = make_project(tmp_path)
    state = state_for(root, "r" * 64)
    reg = scoped(root, state)
    runtime = Runtime(state, reg)
    assert reg.dispatch(runtime, "agents", "default", agent_payload(reg, "CODEX"), "n1")["ok"]
    assert reg.dispatch(runtime, "agents", "defaults",
                        agent_payload(reg, "CODEX", model="swift", effort="high"), "n2")["ok"]
    assert reg.dispatch(runtime, "agents", "enable",
                        agent_payload(reg, "CURSOR", enabled=False), "n3")["ok"]
    profile = manual_profile("manual-nocall")
    assert reg.dispatch(runtime, "profiles", "save", profile, "n4")["ok"]
    assert reg.dispatch(runtime, "teams", "save", team_template("t-nocall"), "n5")["ok"]
    assert reg.dispatch(runtime, "templates", "save",
                        {"name": "tmp-nocall", "config": template_config("tmp-nocall")}, "n6")["ok"]
    assert reg.dispatch(runtime, "team", "save", {"roles": ROLE_A}, "n7")["ok"]
    sel = chat_selection()
    first = reg.dispatch(runtime, "preferences", "chat",
                         {"layer": "L3", "selection": sel, "expected_revision": ""}, "n8")
    assert reg.dispatch(runtime, "preferences", "chat",
                        {"layer": "L3", "selection": chat_selection("mini", "low"),
                         "expected_revision": first["id"]}, "n9")["ok"]
    assert reg.dispatch(runtime, "preferences", "restore",
                        {"kind": "chat", "key": "L3", "id": first["id"],
                         "expected_revision": digest(["chat", "L3", chat_selection("mini", "low")])}, "n10")["ok"]
    assert reg.dispatch(runtime, "preferences", "restore",
                        {"kind": "roles", "id": digest(["roles", ROLE_A]),
                         "expected_revision": digest(["roles", ROLE_A])}, "n11")["ok"]
    assert reg.list("records")
    assert len(state_channels["rows"]) == 3
    # No tasks/jobs were created by any settings action.
    with sqlite3.connect(state / "studio.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM journal WHERE resource IN ('jobs','books')").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM intents").fetchone()[0] == 0


def test_same_project_id_different_roots_stay_isolated(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    # Built-in demo releases share one project_id but live in separate roots.
    root1 = make_project(tmp_path, "release-1", PID_A)
    root2 = make_project(tmp_path, "release-2", PID_A)
    reg1 = scoped(root1, state_for(root1, "r" * 64), PID_A)
    runtime = Runtime(state_for(root1, "r" * 64), reg1)
    assert reg1.dispatch(runtime, "profiles", "save", manual_profile("demo-profile"), "d1")["ok"]
    assert reg1.dispatch(runtime, "team", "save", {"roles": ROLE_A}, "d2")["ok"]
    reg2 = scoped(root2, state_for(root2, "r" * 64), PID_A)
    snap = reg2.preferences()
    assert snap["profiles"] == [] and snap["roles"]["value"]["lead"] == ""
    assert _store(root1) != _store(root2)
    assert (_store(root1)).is_file() and (_store(root2)).is_file()


def test_current_registered_run_wins_over_other_registered_legacy_sources(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    current = "ab" * 32
    other = "cd" * 32
    index_run(root, current)
    write_legacy_registry(
        state_for(root, current), roles=ROLE_A, profiles=[manual_profile("current")],
        agents_values={"default": {"provider": "CODEX", "revision": REV_CODEX}},
    )
    index_run(root, other)
    write_legacy_registry(
        state_for(root, other), roles=ROLE_B, profiles=[manual_profile("other")],
        agents_values={"default": {"provider": "CODEBUDDY", "revision": REV_CODEBUDDY}},
    )
    # The active run itself is registered and still carries legacy settings: it is authoritative.
    reg = scoped(root, state_for(root, current))
    snap = reg.preferences()
    assert snap["roles"]["value"] == ROLE_A
    assert digest(["roles", ROLE_B]) in {entry["id"] for entry in snap["history"]["roles"]}
    assert {p["name"] for p in snap["profiles"]} == {"current", "other"}
    assert snap["agents"]["value"]["default"] == {"provider": "CODEX", "revision": REV_CODEX}
    upgrade = next(m for m in snap["migrations"] if m["name"] == "upgrade:initial")
    assert any(conflict.get("kind") == "agents" for conflict in upgrade["detail"]["conflicts"])


def test_corrupt_registered_source_is_rejected_without_partial_import(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    bad_run = "e1" * 32
    good_run = "f2" * 32
    index_run(root, bad_run)
    bad_state = state_for(root, bad_run)
    write_legacy_registry(bad_state, roles=ROLE_B, profiles=[manual_profile("bad-source")])
    with sqlite3.connect(bad_state / "studio.sqlite") as db:
        db.execute("UPDATE settings SET value=? WHERE resource='profiles'",
                   (json.dumps(manual_profile("tampered")),))
    index_run(root, good_run)
    write_legacy_registry(state_for(root, good_run), roles=ROLE_A,
                          profiles=[manual_profile("good-source")])
    snap = scoped(root, state_for(root, "a3" * 32)).preferences()
    assert snap["roles"]["value"] == ROLE_A
    assert [p["name"] for p in snap["profiles"]] == ["good-source"]
    upgrade = next(m for m in snap["migrations"] if m["name"] == "upgrade:initial")
    rejected = upgrade["detail"]["rejected"]
    assert any(item["run_id"] == bad_run for item in rejected)
    assert digest(["roles", ROLE_B]) not in {e["id"] for e in snap["history"]["roles"]}


def test_corrupt_current_run_legacy_state_is_an_explicit_error(tmp_path, monkeypatch):
    install_channels(monkeypatch)
    root = make_project(tmp_path)
    state = state_for(root, "b4" * 32)
    write_legacy_registry(state, roles=ROLE_A)
    (state / "team.json").write_text("{bad json", encoding="utf-8")
    assert _error(lambda: scoped(root, state)) == "PREFERENCE_CORRUPT"
    # No partial migration was committed.
    with sqlite3.connect(_store(root)) as db:
        assert db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM migrations").fetchone()[0] == 0
