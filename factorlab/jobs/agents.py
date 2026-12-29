"""Per-run choices for detected CLI agents. Profiles and task snapshots remain immutable."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import orca_dispatch, providers
from .registry import Registry, digest


def read_settings(db: sqlite3.Connection) -> dict:
    row = db.execute("SELECT * FROM settings WHERE resource='agents'").fetchone()
    if row:
        return Registry._decode(row)
    state = {"default": {}, "disabled": [], "models": {}}
    return {**state, "id": digest(["agents", state])}


def blocked_by(key: str, disabled: list[str] | set[str]) -> str:
    if key == "CLAUDE_AGENT_TEAMS" and "CLAUDE" in disabled:
        return "CLAUDE"
    return key if key in disabled else ""


def catalog(registry: Registry) -> list[dict]:
    entries = providers.catalog()
    state = registry.agents_state()
    preferred = state["default"]
    chosen = False
    for row in entries:
        if row["mode"] != "cli":
            continue
        key = row["provider"]
        choice = state["models"].get(key, {})
        selected = preferred.get("provider") == key
        stale = any(config and config["revision"] != row["revision"]
                    for config in (choice, preferred if selected else {}))
        blocked = blocked_by(key, state["disabled"])
        enabled = not blocked
        info = row["agent"]
        if blocked and blocked != key:
            row["description"] = "请先启用 Claude Code，再启用团队。"
        # Codex, CodeBuddy, then the remaining Orca priorities. Never replace a missing pin.
        eligible = (enabled and not stale and row["installed"] and info["supported"]
                    and bool(row["models"]))
        default = eligible and not chosen and (selected or not preferred)
        info.update(enabled=enabled, preferred=selected, is_default=default,
                    model=choice.get("model", ""), effort=choice.get("effort", ""),
                    stale=stale, config_revision=state["id"])
        chosen = chosen or default
    return entries


_FIELDS = {
    "default": set(),
    "defaults": {"model", "effort"},
    "enable": {"enabled"},
}


def _check_target(row: dict, state: dict, model: str, effort: str) -> None:
    if blocked_by(row["provider"], state["disabled"]):
        raise ValueError("AGENT_DISABLED")
    if not row["installed"]:
        raise ValueError("CHANNEL_NOT_INSTALLED")
    if row["agent"]["catalog"] == "invalid":
        raise ValueError("CHANNEL_CATALOG_INVALID")
    if not row["agent"]["supported"]:
        raise ValueError("CHANNEL_UNSAFE")
    choices = {item["id"]: item["efforts"] for item in row["models"]}
    if choices and row["agent"]["adapter"] == "orca":
        orca_dispatch.validate(row["agent"]["orca_id"], model or next(iter(choices)))
    if not choices or (model and model not in choices):
        raise ValueError("CHANNEL_MODEL_UNAVAILABLE")
    if effort and effort not in choices[model]:
        raise ValueError("CHANNEL_EFFORT_UNAVAILABLE")


def apply_update(
    state: dict, action: str, payload: dict[str, Any], cli: dict[str, dict]
) -> tuple[str, dict, str]:
    """Validate one settings action against canonical state and return its new value."""
    if action not in _FIELDS or set(payload) != {"provider", "revision", "expected_revision"} | _FIELDS[action]:
        raise ValueError("AGENT_INVALID")
    for field, value in payload.items():
        if type(value) is not (bool if field == "enabled" else str):
            raise ValueError("AGENT_INVALID")
    key, rev = payload["provider"], payload["revision"]
    model, effort = payload.get("model", ""), payload.get("effort", "")
    auto = action == "default" and key == rev == ""
    if (effort and not model) or (not key and not auto):
        raise ValueError("AGENT_INVALID")
    if not auto and key not in cli:
        raise ValueError("AGENT_INVALID")
    current = {
        "default": dict(state["default"]),
        "disabled": list(state["disabled"]),
        "models": {provider: dict(choice) for provider, choice in state["models"].items()},
    }
    state_id = state.get("id") or digest(["agents", current])
    if state_id != payload["expected_revision"]:
        raise ValueError("AGENT_SETTINGS_STALE")
    if not auto and cli[key]["revision"] != rev:
        raise ValueError("CHANNEL_REVISION_STALE")
    if action == "enable":
        disabled = set(current["disabled"])
        if payload["enabled"]:
            disabled.discard(key)
            if blocked_by(key, disabled):
                raise ValueError("AGENT_DISABLED")
        else:
            disabled.add(key)
            if blocked_by(current["default"].get("provider", ""), disabled):
                current["default"] = {}
        current["disabled"] = sorted(disabled)
    elif auto:
        current["default"] = {}
    elif action == "defaults" and not model:
        current["models"].pop(key, None)
    else:
        _check_target(cli[key], current, model, effort)
        if action == "default":
            current["default"] = dict(provider=key, revision=rev)
        else:
            current["models"][key] = dict(model=model, effort=effort, revision=rev)
    version = digest(["agents", current])
    return key or "auto", current, version


def update(db: sqlite3.Connection, action: str, payload: dict[str, Any]) -> tuple[str, dict]:
    """Compare and persist in the same immediate transaction as the command receipt."""
    state = read_settings(db)
    cli = {c["provider"]: c for c in providers.catalog() if c["mode"] == "cli"}
    identity, new_state, version = apply_update(state, action, payload, cli)
    db.execute("DELETE FROM settings WHERE resource='agents'")
    db.execute("INSERT INTO settings VALUES(?, 'agents', ?)", (version, json.dumps(new_state)))
    return identity, {"ok": True, "id": version}
