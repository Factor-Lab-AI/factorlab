"""Studio model channel catalog, validation, checks and restricted invocation."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Any

from factorlab.jobs import agent_bridge, agent_discovery, channels_cli, channels_config, channels_runner, model_calls, orca_catalog, orca_dispatch

_MAX_CONFIG_BYTES = 1024 * 1024
_MAX_PROMPT_BYTES = 32 * 1024
_REVISION_RE = re.compile(r"^[0-9a-f]{64}$")


def _digest(value: object) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_supplement() -> dict[str, list[dict]] | None:
    raw = os.environ.get("FACTORLAB_CHANNELS_CATALOG")
    if not raw:
        return {}
    try:
        return channels_config.normalize_catalog(orca_catalog.strict_json(raw.encode()))
    except (ValueError, TypeError, RecursionError):
        return None


def _load_commands() -> list[dict]:
    raw_path = os.environ.get("FACTORLAB_CHANNELS_FILE")
    if not raw_path:
        return []
    try:
        path = Path(raw_path)
        if not path.is_file() or path.stat().st_size > _MAX_CONFIG_BYTES:
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return []
    if (
        not isinstance(data, dict)
        or set(data) != {"commands"}
        or not isinstance(data["commands"], list)
    ):
        return []
    specs: list[dict] = []
    seen: set[str] = set()
    for entry in data["commands"]:
        try:
            normalized = channels_config.normalize_commands({"commands": [entry]})
        except ValueError:
            continue
        spec = normalized[0]
        provider = spec["provider"]
        if provider in seen or provider in channels_cli.RESERVED_PROVIDERS:
            continue
        seen.add(provider)
        specs.append(spec)
    return specs


def _file_sha256(path: str) -> str | None:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _command_record(spec: dict) -> dict[str, Any]:
    resolved = os.path.realpath(spec["executable"])
    installed = False
    file_sha = None
    try:
        info = os.stat(resolved)
        if stat.S_ISREG(info.st_mode) and os.access(resolved, os.X_OK):
            file_sha = _file_sha256(resolved)
            installed = file_sha is not None
    except OSError:
        pass
    revision = _digest(
        {
            "mode": "command",
            "provider": spec["provider"],
            "name": spec["name"],
            "args": spec["args"],
            "models": spec["models"],
            "timeout_s": spec["timeout_s"],
            "executable": resolved,
            "file_sha256": file_sha or "",
            "installed": installed,
        }
    )
    return {
        "provider": spec["provider"],
        "name": spec["name"],
        "mode": "command",
        "description": "本机受信命令，经 stdin/stdout JSON 协议调用",
        "installed": installed,
        "usable": installed,
        "executable": resolved,
        "models": spec["models"],
        "revision": revision,
        "spec": spec,
    }


def _public(record: dict) -> dict[str, Any]:
    return {
        **({"agent": record["agent"]} if "agent" in record else {}),
        "provider": record["provider"],
        "name": record["name"],
        "mode": record["mode"],
        "installed": record["installed"],
        "auth": "unknown",
        "models": [
            {"id": item["id"], "efforts": list(item["efforts"])}
            for item in record["models"]
        ],
        "revision": record["revision"],
        "description": record["description"],
    }


def _snapshot() -> tuple[list[dict], dict[str, dict]]:
    supplement = _load_supplement()
    commands = _load_commands()
    custom = {spec["provider"] for spec in commands} & agent_discovery.EXTENDED
    public: list[dict] = []
    meta: dict[str, dict] = {}
    discovered = (channels_cli.discover(invalid_supplement=True) if supplement is None
                  else channels_cli.discover(supplement))
    for item in discovered:
        if item["provider"] in custom:
            continue
        record = {**item, "mode": "cli"}
        public.append(_public(record))
        meta[record["provider"]] = record
    for spec in commands:
        record = _command_record(spec)
        if record["provider"] in meta:
            continue
        public.append(_public(record))
        meta[record["provider"]] = record
    return public, meta


def catalog() -> list[dict[str, Any]]:
    return _snapshot()[0]


def _validate_fields(profile: object) -> tuple[str, str, str, str, str]:
    if not isinstance(profile, dict):
        raise ValueError("PROFILE_INVALID")
    mode = profile.get("mode")
    provider = profile.get("provider")
    model = profile.get("model")
    effort = profile.get("effort")
    revision = profile.get("revision")
    if mode not in ("cli", "command"):
        raise ValueError("PROFILE_INVALID")
    if (
        not isinstance(provider, str)
        or channels_config.PROVIDER_RE.fullmatch(provider) is None
    ):
        raise ValueError("PROFILE_INVALID")
    if not isinstance(model, str) or not orca_catalog.valid_choice(model, mode):
        raise ValueError("PROFILE_INVALID")
    if not isinstance(effort, str) or (
        effort != "" and channels_config.EFFORT_RE.fullmatch(effort) is None
    ):
        raise ValueError("PROFILE_INVALID")
    if not isinstance(revision, str) or _REVISION_RE.fullmatch(revision) is None:
        raise ValueError("PROFILE_INVALID")
    return mode, provider, model, effort, revision


def _validated_entry(profile: object) -> dict[str, Any]:
    mode, provider, model, effort, revision = _validate_fields(profile)
    _public_entries, meta = _snapshot()
    entry = meta.get(provider)
    if entry is None or entry["mode"] != mode:
        raise ValueError("CHANNEL_UNKNOWN")
    if not entry["installed"]:
        raise ValueError("CHANNEL_NOT_INSTALLED")
    if entry.get("agent", {}).get("catalog") == "invalid":
        raise ValueError("CHANNEL_CATALOG_INVALID")
    if not entry["usable"]:
        raise ValueError("CHANNEL_UNSAFE")
    if revision != entry["revision"]:
        raise ValueError("CHANNEL_REVISION_STALE")
    agent = entry.get("agent", {})
    if agent.get("adapter") == "orca":
        orca_dispatch.validate(agent["orca_id"], model)
    models = {item["id"]: item["efforts"] for item in entry["models"]}
    if model not in models:
        raise ValueError("CHANNEL_MODEL_UNAVAILABLE")
    if effort != "" and effort not in models[model]:
        raise ValueError("CHANNEL_EFFORT_UNAVAILABLE")
    return entry


def validate(profile: dict[str, Any]) -> None:
    _validated_entry(profile)
    return None


def _execution_entry(profile: dict, *, external: bool = True) -> dict:
    if external and not model_calls.enabled():
        raise ValueError("MODEL_CALLS_DISABLED")
    entry = _validated_entry(profile)
    agent = entry.get("agent", {})
    if agent.get("adapter") == "unbound":
        raise ValueError("CHANNEL_ADAPTER_REQUIRED")
    return entry


def cli_pin(profile: dict) -> str:
    entry = _execution_entry(profile)
    if entry.get("driver"):
        result = agent_bridge.pin(entry["driver"], profile)
        _execution_entry(profile)
        return result
    return channels_cli.version_pin(
        entry["executable"], entry["identity"], provider=entry["provider"]
    )


def check(profile: dict[str, Any], *, probe: bool = False) -> dict[str, Any]:
    try:
        entry = _execution_entry(profile, external=probe)
    except ValueError as exc:
        return {"ready": False, "reason": str(exc)}
    if not probe:
        return {"ready": True, "reason": "CONFIGURED"}
    if entry.get("driver"):
        try:
            cli_pin(profile)
        except ValueError as exc:
            return {"ready": False, "reason": str(exc)}
        return {"ready": False, "reason": "PROBE_UNVERIFIED"}
    if profile["mode"] == "command":
        return {"ready": False, "reason": "PROBE_UNVERIFIED"}
    return channels_cli.probe(
        profile["provider"], entry["executable"], os.environ.get("HOME", ""),
        expected_identity=entry["identity"],
    )


def _strict_json(text: str) -> object:
    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def reject_constant(_value: str) -> None:
        raise ValueError("invalid constant")

    return json.loads(
        text, object_pairs_hook=no_duplicates, parse_constant=reject_constant
    )


def _command_output(result: channels_runner.RunResult) -> str:
    if result.timed_out:
        raise ValueError("CHANNEL_TIMEOUT")
    if result.overflow:
        raise ValueError("CHANNEL_OUTPUT_TOO_LARGE")
    if result.exit_code != 0:
        raise ValueError("CHANNEL_EXIT_FAILED")
    try:
        text = result.stdout.decode("utf-8").strip()
    except UnicodeDecodeError:
        raise ValueError("CHANNEL_OUTPUT_INVALID") from None
    if not text:
        raise ValueError("CHANNEL_EMPTY_RESPONSE")
    try:
        parsed = _strict_json(text)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("CHANNEL_OUTPUT_INVALID") from None
    if not isinstance(parsed, dict):
        raise ValueError("CHANNEL_OUTPUT_INVALID")
    return text


def invoke(profile: dict[str, Any], prompt: str) -> str:
    entry = _execution_entry(profile)
    if (
        not isinstance(prompt, str)
        or not prompt
        or len(prompt.encode("utf-8")) > _MAX_PROMPT_BYTES
    ):
        raise ValueError("CHANNEL_PROMPT_INVALID")
    if entry["mode"] == "command":
        fresh = _command_record(entry["spec"])
        if not fresh["installed"]:
            raise ValueError("CHANNEL_NOT_INSTALLED")
        if fresh["revision"] != entry["revision"]:
            raise ValueError("CHANNEL_REVISION_STALE")
        spec = fresh["spec"]
        argv = [
            fresh["executable"],
            *channels_config.render_args(
                tuple(spec["args"]), profile["model"], profile["effort"]
            ),
        ]
        try:
            with tempfile.TemporaryDirectory(prefix="factorlab-ch-") as root:
                base = Path(root)
                work = base / "work"
                home = base / "home"
                tmp = base / "tmp"
                for directory in (work, home, tmp):
                    directory.mkdir()
                env = {
                    "PATH": os.environ.get("PATH", os.defpath),
                    "HOME": str(home),
                    "TMPDIR": str(tmp),
                    "LANG": "C.UTF-8",
                    "LC_ALL": "C.UTF-8",
                    "NO_COLOR": "1",
                }
                result = channels_runner.run(
                    argv,
                    input_bytes=prompt.encode("utf-8"),
                    timeout_s=spec["timeout_s"],
                    cwd=str(work),
                    env=env,
                )
        except OSError:
            raise ValueError("CHANNEL_RUN_FAILED") from None
        return _command_output(result)
    if entry.get("driver"):
        return agent_bridge.invoke(entry["driver"], profile, prompt, channels_cli.CLI_TIMEOUT_S)
    return channels_cli.invoke(
        profile["provider"],
        entry["executable"],
        profile["model"],
        profile["effort"],
        prompt,
        timeout_s=channels_cli.CLI_TIMEOUT_S,
        expected_identity=entry.get("identity"),
    )
