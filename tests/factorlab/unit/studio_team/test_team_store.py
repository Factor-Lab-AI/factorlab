"""Unit tests for team role persistence under a state directory."""

from __future__ import annotations

import json
import threading

import pytest

from factorlab.jobs import team

ROLES_A = {
    "lead": "manual",
    "researcher": "profile-researcher",
    "engineer": "",
    "reviewer": "manual",
    "analyst": "profile-analyst",
}
ROLES_B = {
    "lead": "",
    "researcher": "manual",
    "engineer": "profile-engineer",
    "reviewer": "",
    "analyst": "manual",
}
DEFAULT = {"lead": "", "researcher": "", "engineer": "", "reviewer": "", "analyst": ""}


def _error_code(call):
    try:
        call()
    except ValueError as exc:
        return str(exc)
    return None


def test_load_defaults_when_missing_state(tmp_path):
    state = tmp_path / "new-state"
    first = team.load(state)
    assert first == DEFAULT
    assert not state.exists()
    first["lead"] = "changed"
    assert team.load(state)["lead"] == ""


def test_save_persists_roles_and_returns_receipt(tmp_path):
    state = tmp_path / "state"
    roles = {
        "lead": "manual",
        "researcher": "profile-researcher",
        "engineer": "",
        "reviewer": "manual",
        "analyst": "profile-analyst",
    }
    result = team.save(state, roles, "cmd-1")
    assert result == {"ok": True, "roles": roles}
    assert (state / "team.json").is_file()
    assert team.load(state) == roles
    result["roles"]["lead"] = "mutated-result"
    roles["lead"] = "mutated-input"
    assert team.load(state)["lead"] == "manual"
    loaded = team.load(state)
    loaded["lead"] = "mutated-load"
    assert team.load(state)["lead"] == "manual"


def test_save_accepts_boundary_values(tmp_path):
    state = tmp_path / "state"
    roles = {
        "lead": "m" * 200,
        "researcher": "",
        "engineer": "e" * 200,
        "reviewer": "manual",
        "analyst": "",
    }
    command_id = "c" * 200
    assert team.save(state, roles, command_id) == {"ok": True, "roles": roles}
    assert team.load(state) == roles


def test_save_replay_returns_same_receipt_without_rewriting(tmp_path):
    state = tmp_path / "state"
    first = team.save(state, ROLES_A, "cmd-1")
    assert first == {"ok": True, "roles": ROLES_A}
    before = (state / "team.json").read_bytes()
    second = team.save(state, dict(ROLES_A), "cmd-1")
    assert second == first
    assert (state / "team.json").read_bytes() == before


def test_save_same_command_with_different_roles_conflicts(tmp_path):
    state = tmp_path / "state"
    assert team.save(state, ROLES_A, "cmd-1") == {"ok": True, "roles": ROLES_A}
    assert _error_code(lambda: team.save(state, ROLES_B, "cmd-1")) == (
        "IDEMPOTENCY_CONFLICT"
    )
    assert team.load(state) == ROLES_A


def test_save_new_command_updates_roles_and_old_receipt_replays_original(tmp_path):
    state = tmp_path / "state"
    assert team.save(state, ROLES_A, "cmd-1") == {"ok": True, "roles": ROLES_A}
    assert team.save(state, ROLES_B, "cmd-2") == {"ok": True, "roles": ROLES_B}
    assert team.load(state) == ROLES_B
    assert team.save(state, ROLES_A, "cmd-1") == {"ok": True, "roles": ROLES_A}
    assert team.load(state) == ROLES_B
    assert _error_code(lambda: team.save(state, ROLES_B, "cmd-1")) == (
        "IDEMPOTENCY_CONFLICT"
    )


@pytest.mark.parametrize(
    "roles",
    [
        None,
        [],
        "roles",
        {},
        {"lead": ""},
        {**ROLES_A, "extra": ""},
        {**ROLES_A, "lead": 1},
        {**ROLES_A, "lead": " manual"},
        {**ROLES_A, "lead": "bad\nid"},
        {**ROLES_A, "lead": "x" * 201},
    ],
    ids=[
        "none",
        "list",
        "str",
        "empty",
        "missing",
        "extra",
        "non-str",
        "whitespace",
        "control",
        "too-long",
    ],
)
def test_save_rejects_invalid_roles(tmp_path, roles):
    state = tmp_path / "state"
    assert _error_code(lambda: team.save(state, roles, "cmd-1")) == "INVALID_ROLES"
    assert not state.exists()


@pytest.mark.parametrize(
    "command_id",
    [None, "", "   ", 7, "bad\nid", "bad\x7fid", "c" * 201],
    ids=["none", "empty", "blank", "int", "newline", "del", "too-long"],
)
def test_save_rejects_invalid_command_ids(tmp_path, command_id):
    state = tmp_path / "state"
    assert _error_code(lambda: team.save(state, ROLES_A, command_id)) == (
        "INVALID_COMMAND_ID"
    )
    assert not state.exists()


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        json.dumps({"version": 2, "roles": DEFAULT, "receipts": {}}),
        json.dumps({"version": True, "roles": DEFAULT, "receipts": {}}),
        json.dumps({"version": 1, "roles": {"lead": ""}, "receipts": {}}),
        json.dumps({"version": 1, "roles": {**DEFAULT, "lead": 1}, "receipts": {}}),
        json.dumps({"version": 1, "roles": DEFAULT, "receipts": []}),
        json.dumps({"version": 1, "roles": DEFAULT}),
        json.dumps({"version": 1, "roles": DEFAULT, "receipts": {"cmd": []}}),
        json.dumps(
            {
                "version": 1,
                "roles": DEFAULT,
                "receipts": {"bad\nid": {"roles": DEFAULT}},
            }
        ),
        json.dumps(
            {
                "version": 1,
                "roles": DEFAULT,
                "receipts": {"cmd": {"roles": {"lead": ""}}},
            }
        ),
        json.dumps(
            {"version": 1, "roles": DEFAULT, "receipts": {"cmd": {"roles": DEFAULT, "x": 1}}}
        ),
    ],
    ids=[
        "not-json",
        "not-object",
        "bad-version",
        "bool-version",
        "bad-roles",
        "non-str-role",
        "receipts-not-object",
        "missing-receipts",
        "receipt-entry-not-object",
        "bad-receipt-id",
        "bad-receipt-roles",
        "extra-receipt-key",
    ],
)
def test_load_rejects_corrupt_state_file(tmp_path, raw):
    state = tmp_path / "state"
    state.mkdir()
    (state / "team.json").write_text(raw, encoding="utf-8")
    assert _error_code(lambda: team.load(state)) == "TEAM_STATE_INVALID"


def test_load_rejects_invalid_utf8_and_non_file_state(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "team.json").write_bytes(b"\xff\xfe")
    assert _error_code(lambda: team.load(state)) == "TEAM_STATE_INVALID"
    (state / "team.json").unlink()
    (state / "team.json").mkdir()
    assert _error_code(lambda: team.load(state)) == "TEAM_STATE_INVALID"


def test_state_path_that_is_a_file_is_rejected(tmp_path):
    state_file = tmp_path / "state"
    state_file.write_text("not a directory", encoding="utf-8")
    assert _error_code(lambda: team.load(state_file)) == "TEAM_STATE_INVALID"
    assert _error_code(lambda: team.save(state_file, ROLES_A, "cmd-1")) == (
        "TEAM_STATE_INVALID"
    )
    plain = tmp_path / "plain"
    plain.write_text("x", encoding="utf-8")
    assert _error_code(lambda: team.save(plain / "child", ROLES_A, "cmd-1")) == (
        "TEAM_STATE_INVALID"
    )


def test_save_refuses_corrupt_state_without_overwriting(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    path = state / "team.json"
    path.write_text("{", encoding="utf-8")
    before = path.read_bytes()
    assert _error_code(lambda: team.save(state, ROLES_A, "cmd-1")) == (
        "TEAM_STATE_INVALID"
    )
    assert path.read_bytes() == before


def test_save_atomic_failure_preserves_previous_state(tmp_path, monkeypatch):
    state = tmp_path / "state"
    first = team.save(state, ROLES_A, "cmd-1")
    assert first == {"ok": True, "roles": ROLES_A}
    before = (state / "team.json").read_bytes()
    real_replace = team.os.replace

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(team.os, "replace", broken_replace)
    assert _error_code(lambda: team.save(state, ROLES_B, "cmd-2")) == (
        "TEAM_STATE_INVALID"
    )
    monkeypatch.setattr(team.os, "replace", real_replace)
    assert (state / "team.json").read_bytes() == before
    assert team.load(state) == ROLES_A
    assert not list(state.glob(".team.*.tmp"))
    assert team.save(state, ROLES_B, "cmd-2") == {"ok": True, "roles": ROLES_B}
    assert team.load(state) == ROLES_B


def test_concurrent_save_same_command_is_consistent(tmp_path):
    state = tmp_path / "state"
    results = []
    errors = []
    barrier = threading.Barrier(4)

    def worker():
        barrier.wait()
        try:
            results.append(team.save(state, ROLES_A, "cmd-shared"))
        except Exception as exc:  # pragma: no cover - assertion below reports
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len(results) == 4
    assert all(item == {"ok": True, "roles": ROLES_A} for item in results)
    assert team.load(state) == ROLES_A
