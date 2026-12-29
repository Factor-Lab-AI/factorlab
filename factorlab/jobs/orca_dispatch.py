"""Single authorized turn in an operator-designated, local Orca workspace."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time

from . import agent_models, orca_catalog

# Orca 1.4.322. Unsupported launch options must never be silently dropped.
_CHAT = frozenset("""
    claude codex grok goose opencode opencode2 omp copilot cursor kimi kiro pi antigravity
    hermes aug kilo mimo-code gemini droid qwen-code cline devin codebuddy muse dsh qoder-cn
""".split())
SELECTABLE = frozenset("""
    claude codex grok opencode omp copilot cursor pi antigravity codebuddy muse dsh
""".split())
_SESSION = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def workspace_identity(directory: str) -> dict:
    path = Path(directory)
    if (not path.is_absolute() or path.resolve() != path or not path.is_dir()
            or path.is_relative_to(Path.cwd()) or Path.cwd().is_relative_to(path)
            or path == Path.home() or (path / "factorlab.toml").exists()):
        raise ValueError("CHANNEL_ADAPTER_REQUIRED")
    info = path.stat()
    return {"workspace": str(path), "directory": [info.st_dev, info.st_ino]}


def _remaining(deadline: float) -> float:
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise ValueError("CHANNEL_TIMEOUT")
    return timeout


def _query(driver, command, deadline, run):
    args = [driver["executable"], *command, "--environment", "local", "--json"]
    data = run(args, None, _remaining(deadline))
    if data.get("ok") is not True or not isinstance(data.get("result"), dict):
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    return data["result"]


def _workspace(driver, deadline, run):
    data = _query(driver, ["worktree", "show", "--worktree", "path:" + driver["workspace"]], deadline, run)
    work = data.get("worktree")
    if (not isinstance(work, dict) or work.get("hostId") != "local"
            or work.get("path") != driver["workspace"] or not isinstance(work.get("id"), str)
            or not work["id"] or not work.get("instanceId")):
        raise ValueError("CHANNEL_ADAPTER_REQUIRED")
    return work


def validate(agent: str, model: str):
    if model != agent_models.DEFAULT and agent not in SELECTABLE:
        raise ValueError("CHANNEL_MODEL_UNAVAILABLE")


def check(driver, run, version: str) -> str:
    deadline = time.monotonic() + 10
    work = _workspace(driver, deadline, run)
    response = _query(driver, ["agent", "installed", "--worktree", "id:" + work["id"]], deadline, run)
    installed = response.get("agents")
    if not isinstance(installed, list) or not any(
        isinstance(row, dict) and row.get("id") == driver["agent"] for row in installed
    ):
        raise ValueError("CHANNEL_NOT_INSTALLED")
    data = [version, work["id"], work["instanceId"], driver["agent"], driver["binding"]]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def _terminal_session(handle, work, query):
    """An Orca terminal handle isn't a conversation ID. Never pick a session by title."""
    selector = ["--worktree", "id:" + work]
    terminals = query(["terminal", "list", *selector]).get("terminals", [])
    panes = [t for t in terminals if isinstance(t, dict) and t.get("handle") == handle]
    if len(panes) != 1 or not panes[0].get("tabId") or not panes[0].get("leafId"):
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    pane = f"{panes[0]['tabId']}:{panes[0]['leafId']}"
    entries = query(["agent", "list", *selector]).get("agents", [])
    identities = [r.get("orcaSessionId") for r in entries if isinstance(r, dict)
                  and r.get("kind") == "terminal" and r.get("worktreeId") == work
                  and r.get("paneKey") == pane]
    if len(identities) > 1:
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    return identities[0] if identities else None


def _answer(response: dict, request: str) -> str:
    entries = response.get("entries")
    if (not isinstance(entries, list) or not entries or response.get("limited")
            or any(not isinstance(e, dict) or e.get("shortened") or e.get("tools")
                   or e.get("kind") != "message" for e in entries)):
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    last = entries[-1]
    if last.get("role") != "assistant" or not isinstance(last.get("text"), str):
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    try:
        reply = orca_catalog.strict_json(last["text"].encode())
    except (RecursionError, ValueError):
        reply = None
    if (not isinstance(reply, dict) or set(reply) != {"request_id", "proposal"}
            or reply["request_id"] != request or not isinstance(reply["proposal"], dict)):
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    return json.dumps(reply["proposal"], allow_nan=False)


def invoke(driver, profile, body, timeout, run):
    deadline = time.monotonic() + timeout
    agent, model = driver["agent"], profile["model"]
    validate(agent, model)
    work = _workspace(driver, deadline, run)["id"]
    request = secrets.token_hex(16)
    task = {
        "request_id": request, "input": body,
        "instruction": "Use no tools. No code or prose. Put the JSON answer requested by input in "
                       "proposal. Return only {\"request_id\":\"" + request + "\",\"proposal\":{...}}.",
    }
    command = ["agent", "launch", "--agent", agent, "--worktree", "id:" + work,
               "--surface", "chat" if agent in _CHAT else "terminal"]
    if model != agent_models.DEFAULT:
        command.extend(["--model", model])
        if profile["effort"]:
            command.extend(["--effort", profile["effort"]])
    command.extend(["--prompt", json.dumps(task, ensure_ascii=False, separators=(",", ":"))])

    def query(args):
        return _query(driver, args, deadline, run)

    # There is exactly one attempt to launch. A lost acknowledgement, missing
    # transcript or timeout goes back to the normal manual takeover path.
    launch = query(command)
    outcome, prompt = launch.get("outcome"), launch.get("prompt")
    if (launch.get("worktreeId") != work or not isinstance(outcome, dict)
            or not isinstance(prompt, dict) or prompt.get("outcome") not in ("journaled", "handed-to-terminal")
            or not isinstance(outcome.get("handle"), str)):
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    handle = outcome["handle"]
    if outcome.get("kind") == "structured":
        # Use the bare UUID for reads. The optional human-facing address
        # prefix is not a stable application identifier.
        session = handle.rsplit(":", 1)[-1]
        declared = outcome.get("sessionId", session)
        if not session or not isinstance(declared, str) or session.lower() != declared.lower():
            raise ValueError("CHANNEL_OUTPUT_INVALID")
    elif outcome.get("kind") == "terminal" and handle.startswith("term_"):
        session = None
    else:
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    while True:
        if session is None:
            session = _terminal_session(handle, work, query)
        if session:
            if not isinstance(session, str) or not _SESSION.fullmatch(session):
                raise ValueError("CHANNEL_OUTPUT_INVALID")
            result = query(["agent", "read", "--id", session, "--limit", "8"])
            if (result.get("agent") != agent or not isinstance(result.get("orcaSessionId"), str)
                    or result["orcaSessionId"].lower() != session.lower()):
                raise ValueError("CHANNEL_OUTPUT_INVALID")
            if result.get("state") == "done":
                return _answer(result, request)
            if result.get("state") not in (None, "working"):
                raise ValueError("CHANNEL_OUTPUT_INVALID")
        time.sleep(min(0.5, _remaining(deadline)))
