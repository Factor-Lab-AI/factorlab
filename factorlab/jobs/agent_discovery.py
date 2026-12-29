"""Resolve known agent commands without a shell. Discovery never starts an agent."""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import sys

DEMO_DIRS = "FACTORLAB_DEMO_AGENT_DIRS"
STANDARD = (".local/bin", ".npm-global/bin", ".volta/bin", ".bun/bin", ".cargo/bin", ".cursor/bin")

# Public launch IDs and command names from Orca 1.4.322. Order is the automatic
# choice priority, retaining existing FactorLab defaults ahead of the other agents.
ENTRIES = {
    "CODEX": ("Codex", "codex"),
    "CODEBUDDY": ("CodeBuddy", "codebuddy", "cbc"),
    "CLAUDE": ("Claude Code", "claude"),
    "CLAUDE_AGENT_TEAMS": ("Claude Agent Teams", "orca", "orca-dev", "orca-ide"),
    "OPENCLAUDE": ("OpenClaude", "openclaude"),
    "ANTIGRAVITY": ("Antigravity", "agy"),
    "GROK": ("Grok", "grok"),
    "COPILOT": ("GitHub Copilot CLI", "copilot"),
    "OPENCODE2": ("OpenCode 2", "opencode2"),
    "OPENCODE": ("OpenCode", "opencode"),
    "MIMO": ("MiMo Code", "mimo"),
    "MINIMAX": ("MiniMax Code", "mcode"),
    "ANTE": ("Ante", "ante"),
    "TRAE": ("Trae", "traecli"),
    "MUSE": ("Muse", "muse"),
    "DSH": ("DeepSeek Harness", "dsh-tui", "dst"),
    "REASONIX": ("Reasonix", "reasonix"),
    "QODER": ("Qoder CLI", "qodercli", "qoder"),
    "QODER_CN": ("Qoder CLI China", "qoderclicn", "qodercn"),
    "ZCODE": ("ZCode", "zcode"),
    "PI": ("Pi", "pi"),
    "OMP": ("OMP", "omp"),
    "PRIME": ("Prime Agent", "prime-agent"),
    "GEMINI": ("Gemini CLI", "gemini"),
    "AIDER": ("Aider", "aider"),
    "GOOSE": ("Goose", "goose"),
    "AMP": ("Amp", "amp"),
    "KILO": ("Kilocode", "kilo"),
    "KIRO": ("Kiro", "kiro-cli"),
    "CRUSH": ("Charm Crush", "crush"),
    "AUGGIE": ("Auggie", "auggie"),
    "AUTOHAND": ("Autohand Code", "autohand"),
    "CLINE": ("Cline", "cline"),
    "CODEBUFF": ("Codebuff", "codebuff"),
    "FREEBUFF": ("Freebuff", "freebuff"),
    "COMMAND_CODE": ("Command Code", "command-code"),
    "CONTINUE": ("Continue", "cn"),
    "CURSOR": ("Cursor Agent", "cursor-agent", "agent"),
    "DROID": ("Droid", "droid"),
    "KIMI": ("Kimi", "kimi", "kimi-code"),
    "MISTRAL": ("Mistral Vibe", "vibe", "mistral-vibe"),
    "QWEN": ("Qwen Code", "qwen"),
    "ROVO": ("Rovo Dev", "acli"),
    "HERMES": ("Hermes", "hermes"),
    "DEVIN": ("Devin", "devin"),
    "OPENCLAW": ("OpenClaw", "openclaw"),
    "JCODE": ("Jcode", "jcode"),
}

# The original reserved names cannot be shadowed. Later additions yield to
# explicitly registered commands and compatible services of the same name.
RESERVED = frozenset({
    "CODEX", "CODEBUDDY", "CLAUDE", "GEMINI", "CURSOR", "COPILOT",
    "OPENCODE", "GOOSE", "AIDER", "QWEN",
})
EXTENDED = ENTRIES.keys() - RESERVED

# Existing profile keys are stable across upgrades. Orca uses different launch IDs for these.
_LAUNCH_IDS = {
    "QWEN": "qwen-code", "MIMO": "mimo-code", "MINIMAX": "minimax-code",
    "MISTRAL": "mistral-vibe", "PRIME": "prime-agent", "AUGGIE": "aug",
}
REQUIRES = {"CLAUDE_AGENT_TEAMS": ("CLAUDE", "claude"), "DSH": ("DSH_CORE", "dsh")}


def orca_id(provider: str) -> str:
    return _LAUNCH_IDS.get(provider, provider.lower().replace("_", "-"))


def dependency(provider: str, commands: dict | None, roots: list[tuple[str, str]]) -> str | None:
    if provider == "CLAUDE_AGENT_TEAMS" and (sys.platform == "win32" or os.getenv("WSL_DISTRO_NAME")):
        return None
    key, cli = REQUIRES[provider]
    return locate(key, (cli,), commands, roots)[2]


def locations() -> tuple[dict | None, list[tuple[str, str]]]:
    """The isolated demo receives search directories, never a user's executable PATH."""
    if DEMO_DIRS in os.environ:
        try:
            directories = json.loads(os.environ[DEMO_DIRS])
        except (ValueError, RecursionError):
            directories = []
        if not isinstance(directories, list):
            directories = []
        return {}, [("path", d) for d in directories if isinstance(d, str) and os.path.isabs(d)]
    try:
        commands = json.loads(os.environ.get("FACTORLAB_AGENT_EXECUTABLES", "{}"))
    except (ValueError, RecursionError):
        commands = None
    path = os.environ.get("PATH", os.defpath).split(os.pathsep)
    extra = os.environ.get("FACTORLAB_AGENT_PATH", "").split(os.pathsep)
    home = os.environ.get("HOME", "")
    if os.path.isabs(home):
        extra.extend(str(Path(home) / name) for name in STANDARD)
    roots = [(source, d) for source, dirs in (("path", path), ("standard", extra))
             for d in dict.fromkeys(dirs) if os.path.isabs(d)]
    return commands if isinstance(commands, dict) else None, roots


def locate(provider: str, names: tuple[str, ...], commands: dict | None,
           roots: list[tuple[str, str]]) -> tuple[str, str, str | None]:
    """Invalid explicit overrides never fall back to a different executable."""
    if commands is None or provider in commands:
        value = commands.get(provider) if commands else None
        candidates = [("host", names[0], value)]
    else:
        candidates = [(origin, alias, os.path.join(directory, alias))
                      for origin in ("path", "standard") for alias in names
                      for source, directory in roots if source == origin]
    for origin, name, item in candidates:
        if not isinstance(item, str) or not os.path.isabs(item) or "\x00" in item:
            continue
        try:
            bits = os.stat(item)
            if stat.S_ISREG(bits.st_mode) and os.access(item, os.X_OK):
                return origin, name, os.path.realpath(item)
        except OSError:
            continue
    return "missing", names[0], None


def file_stamp(path: str | None) -> dict | None:
    """Demo revision evidence is metadata only, never read a launcher or its target."""
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    return {"file": [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]}
