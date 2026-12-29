"""Explicit, version-bound host drivers for Orca agent identities."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from . import agent_discovery, agent_models, channels_runner, orca_catalog, orca_dispatch

ENV = "FACTORLAB_AGENT_BRIDGE"
_TAG = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}")
_VERSION = re.compile(r"v?\d+\.\d+(?:\.\d+)?(?:[-+][a-zA-Z0-9_.-]+)?")
_KNOWN = {agent_discovery.orca_id(k) for k in agent_discovery.ENTRIES}


def drivers(identity) -> dict[str, dict] | None:
    """One explicit host grant per standard agent ID, never a browser registration."""
    value = os.getenv(ENV)
    if agent_discovery.DEMO_DIRS in os.environ or value is None:
        return {}
    try:
        data = orca_catalog.strict_json(value.encode())
        if not isinstance(data, dict) or data.get("type") not in ("bridge", "orca"):
            return None
        orca = data["type"] == "orca"
        if set(data) != ({"type", "executable", "bindings"} | ({"workspace"} if orca else set())):
            return None
        path, grants = data["executable"], data["bindings"]
        if (not isinstance(path, str) or not os.path.isabs(path) or not os.path.isfile(path)
                or not os.access(path, os.X_OK) or not isinstance(grants, dict)
                or not grants.keys() <= _KNOWN or any(
                    not isinstance(v, str) or not _TAG.fullmatch(v) or ".." in v for v in grants.values()
                )):
            return None
        if orca and not isinstance(data["workspace"], str):
            return None
        workspace = orca_dispatch.workspace_identity(data["workspace"]) if orca else {}
        program = os.path.realpath(path)
        stamp = identity(program)
        if not stamp:
            return None
        return {name: dict(type=data["type"], agent=name, executable=program, identity=stamp, binding=tag, **workspace)
                for name, tag in grants.items()}
    except (OSError, ValueError, RecursionError):
        return None


def _environment(root: Path) -> dict:
    return {"HOME": str(root), "PATH": "/usr/bin:/bin", "TMPDIR": str(root),
            "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "NO_COLOR": "1"}


def _command(argv: list[str], payload: dict | None, timeout: float) -> bytes:
    encoded = (json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
               if payload is not None else None)
    try:
        with tempfile.TemporaryDirectory(prefix="factorlab-agent-") as folder:
            env = _environment(Path(folder))
            if payload is None:
                env.update(HOME=str(Path.home()), PATH=os.getenv("PATH", os.defpath))
            result = channels_runner.run(
                argv, input_bytes=encoded, cwd=folder, env=env, timeout_s=timeout,
            )
    except OSError:
        raise ValueError("CHANNEL_RUN_FAILED") from None
    if result.timed_out:
        raise ValueError("CHANNEL_TIMEOUT")
    if result.overflow:
        raise ValueError("CHANNEL_OUTPUT_TOO_LARGE")
    if result.exit_code != 0:
        raise ValueError("CHANNEL_EXIT_FAILED")
    if not result.stdout.strip():
        raise ValueError("CHANNEL_EMPTY_RESPONSE")
    return result.stdout


def _run(argv: list[str], payload: dict | None, timeout: float) -> dict:
    raw = _command(argv, payload, timeout)
    try:
        obj = orca_catalog.strict_json(raw)
    except (ValueError, RecursionError):
        obj = None
    if not isinstance(obj, dict):
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    return obj


def selection(driver: dict, profile: dict) -> dict:
    return dict(agent=driver["agent"], binding=driver["binding"],
                model=None if profile["model"] == agent_models.DEFAULT else profile["model"],
                effort=profile["effort"])


def pin(driver: dict, profile: dict) -> str:
    if driver["type"] == "orca":
        version = _command([driver["executable"], "--version"], None, 5).decode(errors="replace").strip()
        if not _VERSION.fullmatch(version):
            raise ValueError("MODEL_UNAVAILABLE")
        return orca_dispatch.check(driver, _run, version)
    chosen = selection(driver, profile)
    data = _run([driver["executable"], "describe"], chosen, 10)
    version = data.get("version")
    if (data.get("agent") != chosen["agent"] or data.get("binding") != chosen["binding"]
            or not isinstance(version, str) or len(version) > 128 or not _VERSION.fullmatch(version)):
        raise ValueError("CHANNEL_REVISION_STALE")
    return hashlib.sha256(json.dumps([chosen, version], sort_keys=True).encode()).hexdigest()


def invoke(driver: dict, profile: dict, prompt: str, timeout: float) -> str:
    payload = selection(driver, profile)
    try:
        body = orca_catalog.strict_json(prompt.encode())
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise ValueError("CHANNEL_PROMPT_INVALID")
    if driver["type"] == "orca":
        return orca_dispatch.invoke(driver, profile, body, timeout, _run)
    result = _run([driver["executable"], "invoke"], dict(payload, input=body), timeout)
    return json.dumps(result, ensure_ascii=False, allow_nan=False)
