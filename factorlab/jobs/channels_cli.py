"""Local CLI discovery and restricted invocation adapters for Studio channels."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import stat
import tempfile
from pathlib import Path
from typing import Any

from factorlab.jobs import agent_bridge, agent_discovery, agent_models, channels_config, channels_runner, model_calls, orca_catalog, orca_dispatch

VERSION_TIMEOUT_S = 5.0
PROBE_TIMEOUT_S = 10.0
CLI_TIMEOUT_S = 120.0
_MAX_CACHE_BYTES = 4 * 1024 * 1024
_SMALL_HASH_LIMIT = 1024 * 1024
# Match the entire adapter line. In particular, never take the first dotted
# number from a banner, a proxy address or another tool's diagnostic.
_RELEASE = (
    r"[0-9]+\.[0-9]+(?:\.[0-9]+)?"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
_VERSION_LINES = {
    "CODEX": re.compile(
        rf"(?:codex(?:-cli|[ \t]+cli)?[ \t]+v?|v)({_RELEASE})", re.ASCII | re.I
    ),
    "CURSOR": re.compile(
        rf"(?:cursor(?:-agent|[ \t]+agent)?(?:[ \t]+cli)?[ \t]+)?v?({_RELEASE})", re.ASCII | re.I
    ),
    "CODEBUDDY": re.compile(
        rf"(?:codebuddy(?:-cli|[ \t]+cli|[ \t]+code)?[ \t]+)?v?({_RELEASE})", re.ASCII | re.I
    ),
}

RESERVED_PROVIDERS = agent_discovery.RESERVED
_NATIVE = {
    "CODEX": "Codex CLI 非交互只读调用（禁用 shell/MCP 工具）",
    "CODEBUDDY": "CodeBuddy CLI 非交互调用（禁用全部内置工具）",
    "CURSOR": "Cursor CLI 非交互问答模式（Ask）",
}


def _digest(value: object) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _home() -> str:
    return os.environ.get("HOME") or os.path.expanduser("~")


def _codex_home() -> Path:
    configured = os.environ.get("CODEX_HOME")
    if configured and os.path.isabs(configured):
        return Path(configured)
    return Path(_home()) / ".codex"


def _codex_models() -> list[dict]:
    path = _codex_home() / "models_cache.json"
    try:
        if path.is_symlink() or not path.is_file():
            return []
        info = path.stat()
        if info.st_size > _MAX_CACHE_BYTES:
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        return channels_config.extract_codex_models(raw)
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return []


def _resolve(found: str | None) -> str | None:
    if not found:
        return None
    resolved = os.path.realpath(found)
    try:
        info = os.stat(resolved)
    except OSError:
        return None
    if stat.S_ISREG(info.st_mode) and os.access(resolved, os.X_OK):
        return resolved
    return None


def _cli_env(tmp_dir: str) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": _home(),
        "TMPDIR": tmp_dir,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "NO_COLOR": "1",
    }
    codex_home = os.environ.get("CODEX_HOME")
    if codex_home:
        env["CODEX_HOME"] = codex_home
    return env


def _cursor_env(tmp_dir: str) -> dict[str, str]:
    env = _cli_env(tmp_dir)
    env.pop("CODEX_HOME", None)
    key = os.getenv("CURSOR_API_KEY")
    if key:
        env.update(HOME=tmp_dir, CURSOR_API_KEY=key)
    return env


def _run_simple(
    argv: list[str], timeout_s: float, stdout_limit: int = 4096, *, cursor: bool = False
) -> channels_runner.RunResult | None:
    try:
        with tempfile.TemporaryDirectory(prefix="factorlab-ch-") as root:
            work = Path(root) / "work"
            work.mkdir()
            return channels_runner.run(
                argv,
                input_bytes=None,
                timeout_s=timeout_s,
                cwd=str(work),
                env=_cursor_env(str(work)) if cursor else _cli_env(str(work)),
                stdout_limit=stdout_limit,
                stderr_limit=4096,
            )
    except OSError:
        return None


def _reported_version(provider: str, raw: bytes) -> str:
    pattern = _VERSION_LINES.get(provider)
    if pattern is None:
        return ""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    versions = {
        match[1]
        for line in text.split("\n")
        if (match := pattern.fullmatch(line.strip(" \t\r")))
    }
    return versions.pop() if len(versions) == 1 else ""


def _read_version(executable: str, provider: str | None) -> tuple[str, bytes]:
    result = _run_simple([executable, "--version"], VERSION_TIMEOUT_S)
    if result is None or result.timed_out or result.overflow or result.exit_code != 0:
        return "", b""
    vendor = provider or Path(executable).name.upper()
    return _reported_version(vendor, result.stdout), result.stdout


def version_pin(executable: str, expected: dict, *, provider: str | None = None) -> str:
    """Bind an authorized run to the live version of the selected CLI."""
    _verify_identity(executable, expected)
    version, output = _read_version(executable, provider)
    if not version:
        raise ValueError("MODEL_UNAVAILABLE")
    _verify_identity(executable, expected)
    return hashlib.sha256(output.strip()).hexdigest()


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


def _literal_target(executable: str) -> str | None:
    """Recognize only a simple shell exec of an absolute path. Never evaluate a script."""
    try:
        with open(executable, "rb") as handle:
            lines = handle.read(8193).decode("utf-8").splitlines()
        if len(lines) != 2 or not re.fullmatch(r"#!\s*/(?:usr/)?bin/(?:ba|z|da)?sh", lines[0]):
            return None
        args = shlex.split(lines[1])
    except (OSError, ValueError):
        return None
    if (
        len(args) == 3 and args[0] == "exec" and args[2] == "$@"
        and os.path.isabs(args[1]) and not re.search(r"[$\x60\x00]", args[1])
    ):
        return args[1]
    return None


def _identity(
    executable: str | None, seen: tuple[str, ...] = ()
) -> dict[str, Any] | None:
    if executable is None or executable in seen or len(seen) >= 4:
        return None
    try:
        info = os.stat(executable)
    except OSError:
        return None
    content_hash = None
    if info.st_size <= _SMALL_HASH_LIMIT:
        content_hash = _file_sha256(executable)
        if content_hash is None:
            return None
    identity = {
        "dev": info.st_dev,
        "ino": info.st_ino,
        "size": info.st_size,
        "mtime_ns": info.st_mtime_ns,
        "ctime_ns": info.st_ctime_ns,
        "sha256": content_hash or "",
    }
    target = _literal_target(executable) if info.st_size <= 8192 else None
    if target:
        nested = _identity(_resolve(target), (*seen, executable))
        if nested is None:
            return None
        identity["target"] = nested
    return identity


def _local_choices(provider: str, extra: list[dict], demo: bool) -> tuple[list[dict], str]:
    base = _codex_models() if provider == "CODEX" and not demo else []
    if base or provider == "CODEBUDDY":
        catalog = "merged" if extra else ("cache" if base else "builtin")
        return channels_config.merge_models(base or agent_models.offline(provider), extra), catalog
    if extra:
        return extra, "host"
    models = agent_models.offline(provider)
    return models, "default" if models[0]["id"] == agent_models.DEFAULT else "builtin"


def discover(supplement: dict[str, list[dict]] | None = None, *,
             invalid_supplement: bool = False) -> list[dict[str, Any]]:
    commands, roots = agent_discovery.locations()
    demo = agent_discovery.DEMO_DIRS in os.environ
    extra = supplement or {}
    managed = orca_catalog.configured()
    drivers = agent_bridge.drivers(_identity)
    entries: list[dict[str, Any]] = []
    for provider, (name, *aliases) in agent_discovery.ENTRIES.items():
        source, command, executable = agent_discovery.locate(provider, tuple(aliases), commands, roots)
        identity = agent_discovery.file_stamp(executable) if demo else _identity(executable)
        if identity is not None and provider in agent_discovery.REQUIRES:
            required = agent_discovery.dependency(provider, commands, roots)
            dep = agent_discovery.file_stamp(required) if demo else _identity(required)
            identity = {**identity, "dependency": dep} if dep else None
        installed = identity is not None
        agent_id = agent_discovery.orca_id(provider)
        if managed is None:
            models, catalog = [], "invalid"
        elif agent_id in managed:
            models = managed[agent_id]
            catalog = "orca" if models else "empty"
        elif invalid_supplement:
            models, catalog = [], "invalid"
        elif provider in extra and not extra[provider]:
            models, catalog = [], "empty"
        else:
            models, catalog = _local_choices(provider, extra.get(provider, []), demo)
        driver = drivers.get(agent_id) if drivers else None
        if driver:
            adapter = driver["type"]
            if adapter == "orca" and agent_id not in orca_dispatch.SELECTABLE and catalog == "builtin":
                # Some interactive model menus cannot override the initial Orca launch.
                models, catalog = [{"id": agent_models.DEFAULT, "efforts": []}], "default"
            description = "使用宿主登记的受控执行入口。"
        elif provider in _NATIVE and drivers is not None:
            adapter, description = "native", _NATIVE[provider]
        else:
            adapter, description = "unbound", "可配置模型和分工，实际调用需宿主绑定受控适配。"
        if adapter == "native" and provider == "CURSOR":
            models = agent_models.cursor_options(models)
        revision = _digest(
            {
                "provider": provider,
                "name": name,
                "description": description,
                "mode": "cli",
                "installed": installed,
                "identity": identity,
                **({"driver": driver} if driver else {}),
                "models": models,
                "supported": True,
            }
        )
        entries.append(
            {
                "provider": provider,
                "name": name,
                "description": description,
                "installed": installed,
                "usable": installed,
                "executable": None if demo else executable,
                "driver": driver,
                "agent": {
                    "source": source if installed else "missing", "command": command,
                    "orca_id": agent_id,
                    "preview": demo,
                    "supported": True, "catalog": catalog, "adapter": adapter,
                    "calls_enabled": model_calls.enabled(),
                },
                "identity": identity,
                "models": models,
                "revision": revision,
            }
        )
    return entries


def probe(
    provider: str, executable: str, home: str, *, expected_identity: dict | None = None
) -> dict[str, Any]:
    identity = _identity(executable) if expected_identity is None else expected_identity
    if identity is None:
        return {"ready": False, "reason": "PROBE_FAILED"}
    try:
        # A stable launcher can point to a different binary on each invocation.
        version_pin(executable, identity, provider=provider)
        if provider == "CURSOR":
            result = _run_simple([executable, "status"], PROBE_TIMEOUT_S, cursor=True)
        elif provider == "CODEX":
            result = _run_simple([executable, "login", "status"], PROBE_TIMEOUT_S)
        else:
            return {"ready": False, "reason": "PROBE_UNVERIFIED"}
        _verify_identity(executable, identity)
    except ValueError as exc:
        reason = "CHANNEL_REVISION_STALE" if str(exc) == "CHANNEL_REVISION_STALE" else "PROBE_FAILED"
        return {"ready": False, "reason": reason}
    if result is None or result.overflow:
        return {"ready": False, "reason": "PROBE_FAILED"}
    if result.timed_out:
        return {"ready": False, "reason": "PROBE_TIMEOUT"}
    if result.exit_code != 0:
        return {"ready": False, "reason": "AUTH_MISSING"}
    if provider == "CURSOR":
        text = result.stdout.decode("utf-8", errors="replace").strip().lower()
        if text.startswith(("not logged in", "not authenticated", "logged out")):
            return {"ready": False, "reason": "AUTH_MISSING"}
        if not re.match(r"^(?:✓\s+)?(?:logged in|authenticated)(?:\s|$)", text):
            return {"ready": False, "reason": "PROBE_UNVERIFIED"}
    return {"ready": True, "reason": "READY"}


def _verify_identity(executable: str, expected: dict | None) -> None:
    if expected is None:
        return
    identity = _identity(executable)
    if identity != expected:
        raise ValueError("CHANNEL_REVISION_STALE")


def _decode_output(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        raise ValueError("CHANNEL_OUTPUT_INVALID") from None
    if not text:
        raise ValueError("CHANNEL_EMPTY_RESPONSE")
    return text


def _read_result_file(path: Path, limit: int) -> bytes:
    try:
        if not path.is_file():
            raise ValueError("CHANNEL_OUTPUT_INVALID")
        size = path.stat().st_size
        if size > limit:
            raise ValueError("CHANNEL_OUTPUT_TOO_LARGE")
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        raise ValueError("CHANNEL_OUTPUT_INVALID") from None
    if len(data) > limit:
        raise ValueError("CHANNEL_OUTPUT_TOO_LARGE")
    return data


def _run_prompt(argv: list[str], prompt: str, work: Path, env: dict[str, str], timeout_s: float) -> bytes:
    try:
        result = channels_runner.run(
            argv, input_bytes=prompt.encode("utf-8"), timeout_s=timeout_s, cwd=str(work), env=env,
        )
    except OSError:
        raise ValueError("CHANNEL_RUN_FAILED") from None
    if result.timed_out:
        raise ValueError("CHANNEL_TIMEOUT")
    if result.overflow:
        raise ValueError("CHANNEL_OUTPUT_TOO_LARGE")
    if result.exit_code != 0:
        raise ValueError("CHANNEL_EXIT_FAILED")
    return result.stdout


def _invoke_codex(
    executable: str,
    model: str,
    effort: str,
    prompt: str,
    timeout_s: float,
    expected_identity: dict | None,
) -> str:
    _verify_identity(executable, expected_identity)
    with tempfile.TemporaryDirectory(prefix="factorlab-ch-") as root:
        base = Path(root).resolve()
        work = base / "work"
        tmp = base / "tmp"
        work.mkdir()
        tmp.mkdir()
        result_file = base / "last.txt"
        argv = [executable, "exec", "--model", model, "--sandbox", "read-only",
                "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "--ephemeral",
                "-C", str(work), "-o", str(result_file)]
        if effort:
            argv.extend(["-c", "model_reasoning_effort=" + json.dumps(effort)])
        argv.extend(["-c", 'web_search="disabled"', "-c", "mcp_servers={}"])
        for feature in ("multi_agent", "shell_tool", "unified_exec", "shell_snapshot",
                        "browser_use", "computer_use", "in_app_browser", "apps"):
            argv.extend(["-c", f"features.{feature}=false"])
        argv.append("-")
        _run_prompt(argv, prompt, work, _cli_env(str(tmp)), timeout_s)
        raw = _read_result_file(result_file, channels_runner.MAX_STDOUT_BYTES)
        return _decode_output(raw)


def _invoke_codebuddy(
    executable: str,
    model: str,
    effort: str,
    prompt: str,
    timeout_s: float,
    expected_identity: dict | None,
) -> str:
    _verify_identity(executable, expected_identity)
    with tempfile.TemporaryDirectory(prefix="factorlab-ch-") as root:
        base = Path(root).resolve()
        work = base / "work"
        tmp = base / "tmp"
        work.mkdir()
        tmp.mkdir()
        argv = [
            executable,
            "--print",
            "--output-format",
            "text",
            "--input-format",
            "text",
            "--tools",
            "",
            "--no-session-persistence",
            "--strict-mcp-config",
            "--mcp-config",
            '{"mcpServers":{}}',
            "--model",
            model,
        ]
        if effort:
            argv.extend(["--effort", effort])
        argv.extend(["--max-turns", "1"])
        output = _run_prompt(argv, prompt, work, _cli_env(str(tmp)), timeout_s)
        return _decode_output(output)


def _invoke_cursor(executable: str, model: str, effort: str, prompt: str,
                   timeout_s: float, expected_identity: dict | None) -> str:
    # Cursor composes the reasoning level into its model ID. An empty prompt
    # workspace is the only directory the CLI is trusted to operate in.
    target = agent_models.cursor_target(model, effort)
    _verify_identity(executable, expected_identity)
    with tempfile.TemporaryDirectory(prefix="factorlab-cursor-") as directory:
        work = Path(directory) / "work"
        work.mkdir()
        argv = [executable, "--print", "--mode", "ask", "--sandbox", "enabled",
                "--trust", "--output-format", "text", "--model", target]
        output = _run_prompt(argv, prompt, work, _cursor_env(directory), timeout_s)
        return _decode_output(output)


def invoke(
    provider: str,
    executable: str,
    model: str,
    effort: str,
    prompt: str,
    *,
    timeout_s: float,
    expected_identity: dict | None = None,
) -> str:
    if provider == "CURSOR":
        return _invoke_cursor(executable, model, effort, prompt, timeout_s, expected_identity)
    if provider == "CODEX":
        return _invoke_codex(
            executable, model, effort, prompt, timeout_s, expected_identity
        )
    if provider == "CODEBUDDY":
        return _invoke_codebuddy(
            executable, model, effort, prompt, timeout_s, expected_identity
        )
    raise ValueError("CHANNEL_UNSAFE")
