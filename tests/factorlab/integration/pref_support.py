"""Shared deterministic fixtures for project preference integration tests."""

from __future__ import annotations

import copy
import json
import sqlite3
from pathlib import Path

from factorlab.jobs import agents, providers, team
from factorlab.jobs.registry import Registry, digest

PID_A = "a1" * 16
PID_B = "b2" * 16
REV_CODEX = "1" * 64
REV_CODEBUDDY = "2" * 64
REV_CURSOR = "3" * 64
REV_LAB = "4" * 64

ROLE_A = {
    "lead": "manual",
    "researcher": "",
    "engineer": "",
    "reviewer": "manual",
    "analyst": "",
}
ROLE_B = {
    "lead": "",
    "researcher": "manual",
    "engineer": "",
    "reviewer": "",
    "analyst": "manual",
}
ROLE_C = {
    "lead": "",
    "researcher": "",
    "engineer": "manual",
    "reviewer": "",
    "analyst": "",
}

OPTIONS = {
    "catalog": {
        "L2": [
            {
                "id": "drift",
                "version": "1.0",
                "params": {"lookback": 3},
                "choices": {"lookback": [3, 5]},
            }
        ],
        "L3": [{"id": "m1", "version": "1.0", "params": {}, "choices": {}}],
        "L4": [{"id": "s1", "version": "1.0", "params": {}, "choices": {}}],
    },
    "releases": {},
    "project_id": PID_A,
}


def make_project(tmp_path: Path, name: str = "project", pid: str = PID_A) -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    (root / "factorlab.toml").write_text(
        'protocol = "factorlab.project/1"\n'
        f'project_id = "{pid}"\n'
        'name = "prefproj"\n'
        'source = "sample"\n'
        "factors = []\n"
        "models = []\n"
        "strategies = []\n",
        encoding="utf-8",
    )
    return root


def state_for(root: Path, run_id: str) -> Path:
    return root / "artifacts" / "state" / run_id


def scoped(root: Path, state: Path, pid: str = PID_A) -> Registry:
    return Registry(state, project_root=root, project_id=pid)


def default_channels() -> list[dict]:
    return [
        {
            "provider": "CODEX",
            "name": "Codex",
            "mode": "cli",
            "installed": True,
            "auth": "ready",
            "models": [
                {"id": "swift", "efforts": ["low", "high"]},
                {"id": "mini", "efforts": []},
            ],
            "revision": REV_CODEX,
            "description": "cli",
            "agent": {
                "command": "codex",
                "orca_id": "codex",
                "adapter": "native",
                "source": "path",
                "catalog": "orca",
                "supported": True,
                "calls_enabled": True,
                "preview": False,
            },
        },
        {
            "provider": "CODEBUDDY",
            "name": "CodeBuddy",
            "mode": "cli",
            "installed": True,
            "auth": "ready",
            "models": [{"id": "gpt-6-luna", "efforts": ["low", "high"]}],
            "revision": REV_CODEBUDDY,
            "description": "cli",
            "agent": {
                "command": "codebuddy",
                "orca_id": "codebuddy",
                "adapter": "native",
                "source": "path",
                "catalog": "orca",
                "supported": True,
                "calls_enabled": True,
                "preview": False,
            },
        },
        {
            "provider": "CURSOR",
            "name": "Cursor",
            "mode": "cli",
            "installed": True,
            "auth": "ready",
            "models": [{"id": "auto", "efforts": []}],
            "revision": REV_CURSOR,
            "description": "cli",
            "agent": {
                "command": "cursor-agent",
                "orca_id": "cursor",
                "adapter": "native",
                "source": "path",
                "catalog": "orca",
                "supported": True,
                "calls_enabled": True,
                "preview": False,
            },
        },
    ]


def install_channels(monkeypatch, rows: list[dict] | None = None) -> dict:
    state = {"rows": rows if rows is not None else default_channels()}

    def catalog():
        return copy.deepcopy(state["rows"])

    monkeypatch.setattr(providers, "catalog", catalog)
    return state


def channel_revision(registry: Registry, provider: str) -> str:
    row = next(r for r in providers.catalog() if r["provider"] == provider)
    return row["revision"]


def agent_revision(registry: Registry) -> str:
    return {r["provider"]: r for r in agents.catalog(registry)}["CODEX"]["agent"][
        "config_revision"
    ]


def agent_payload(registry: Registry, provider: str = "CODEX", **values) -> dict:
    rows = agents.catalog(registry)
    by_provider = {r["provider"]: r for r in rows}
    return {
        "provider": provider,
        "revision": by_provider[provider]["revision"] if provider else "",
        "expected_revision": by_provider["CODEX"]["agent"]["config_revision"],
        **values,
    }


def template_config(name: str = "tpl") -> dict:
    return {
        "name": name,
        "layer": "L2",
        "dataset": "project",
        "generations": 1,
        "iterations": 1,
        "candidates": 1,
        "patience": 0,
        "min_delta": 0.0,
        "budget": 1,
        "seed": 7,
        "profile_id": "",
        "params": {"plugin": "drift"},
    }


def manual_profile(name: str = "manual-a") -> dict:
    return {"name": name, "mode": "manual", "provider": "LOCAL", "model": "custom"}


def team_template(name: str = "team-a", roles: dict | None = None) -> dict:
    return {
        "name": name,
        "roles": dict(roles or {"lead": "manual"} | {k: "" for k in ROLE_A}),
        "role_limits": {},
    }


def chat_selection(
    model: str = "swift",
    effort: str = "high",
    *,
    provider: str = "CODEX",
    mode: str = "cli",
    revision: str = REV_CODEX,
    local: bool = False,
) -> dict:
    return {
        "mode": mode,
        "provider": provider,
        "model": model,
        "effort": effort,
        "revision": revision,
        "local": local,
    }


class Runtime:
    """Minimal runtime facade for Registry.dispatch."""

    def __init__(self, state: Path, registry: Registry, options: dict | None = None):
        self.state = state
        self.registry = registry
        self.options = copy.deepcopy(options or OPTIONS)
        self.extra_calls: list[tuple] = []
        self.stopping = lambda: False

    def extra(self, resource: str, action: str, payload: dict, command_id: str):
        self.extra_calls.append((resource, action, payload, command_id))
        if resource == "team" and action == "save" and set(payload) == {"roles"}:
            roles = payload["roles"]
            for pid in roles.values() if isinstance(roles, dict) else ():
                if isinstance(pid, str) and pid not in ("", "manual"):
                    self.registry.profile(pid)
            return "team", team.save(self.state, roles, command_id)
        raise ValueError("INVALID_COMMAND")


def dispatch(registry: Registry, runtime: Runtime, resource: str, action: str, payload: dict, key: str):
    return registry.dispatch(runtime, resource, action, payload, key)


def write_legacy_registry(
    state: Path,
    *,
    roles: dict | None = None,
    agents_values: dict | None = None,
    profiles: list[dict] | None = None,
    teams_payload: list[dict] | None = None,
    templates_payload: list[dict] | None = None,
) -> None:
    """Create legacy run-level state exactly as the previous framework stored it."""
    registry = Registry(state)
    runtime = Runtime(state, registry)
    # profiles first so roles/teams can reference them.
    for index, payload in enumerate(profiles or []):
        registry.dispatch(runtime, "profiles", "save", payload, f"legacy-profile-{index}")
    for index, payload in enumerate(teams_payload or []):
        registry.dispatch(runtime, "teams", "save", payload, f"legacy-team-{index}")
    for index, payload in enumerate(templates_payload or []):
        wrapped = payload if set(payload) == {"name", "config"} else {
            "name": payload["name"], "config": payload,
        }
        registry.dispatch(runtime, "templates", "save", wrapped, f"legacy-template-{index}")
    values = agents_values or {}
    if values.get("default"):
        payload = {
            "provider": values["default"]["provider"],
            "revision": values["default"]["revision"],
            "expected_revision": agent_revision(registry),
        }
        registry.dispatch(runtime, "agents", "default", payload, "legacy-agent-default")
    if values.get("model"):
        item = values["model"]
        payload = {
            "provider": item["provider"],
            "revision": item["revision"],
            "model": item["model"],
            "effort": item.get("effort", ""),
            "expected_revision": agent_revision(registry),
        }
        registry.dispatch(runtime, "agents", "defaults", payload, "legacy-agent-model")
    for provider in values.get("disabled", []):
        payload = {
            "provider": provider,
            "revision": channel_revision(registry, provider),
            "expected_revision": agent_revision(registry),
            "enabled": False,
        }
        registry.dispatch(runtime, "agents", "enable", payload, f"legacy-disable-{provider}")
    if roles is not None:
        registry.dispatch(runtime, "team", "save", {"roles": roles}, "legacy-team-save")


def index_run(root: Path, run_id: str, *, framework: str = "0.0.1-old", pid: str = PID_A,
              releases: dict | None = None) -> dict:
    """Register a synthetic verified legacy run receipt/state binding in current.json."""
    artifacts = root / "artifacts"
    base = artifacts / "runs" / run_id
    base.mkdir(parents=True, exist_ok=True)
    summary = {
        "project_id": pid,
        "run_id": run_id,
        "framework": framework,
        "releases": releases or {"dataset/sample/v1": "0" * 64},
        "project": "prefproj",
    }
    receipt = {"summary": summary, "config": {}, "code": {}, "environment": {}, "files": {}}
    raw = json.dumps(receipt, sort_keys=True, ensure_ascii=False).encode()
    (base / "receipt.json").write_bytes(raw)
    import hashlib

    pin = hashlib.sha256(raw).hexdigest()
    current = artifacts / "current.json"
    if current.exists():
        index = json.loads(current.read_text(encoding="utf-8"))
    else:
        index = {"project_id": pid, "runs": {}}
    index["run_id"] = run_id
    index["runs"][run_id] = pin
    current.write_text(json.dumps(index, sort_keys=True), encoding="utf-8")
    state = state_for(root, run_id)
    state.mkdir(parents=True, exist_ok=True)
    binding = {
        "project_id": pid,
        "run_id": run_id,
        "releases": summary["releases"],
    }
    (state / "binding.json").write_text(json.dumps(binding, sort_keys=True), encoding="utf-8")
    return summary


def project_rows(db_path: Path, table: str) -> list[dict]:
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute(f"SELECT * FROM {table}")]


def digest_of(resource: str, payload: dict) -> str:
    return digest([resource, payload])
