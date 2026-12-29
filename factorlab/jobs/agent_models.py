"""Offline choices only. An authoritative listing is not extended with these examples."""
from __future__ import annotations

DEFAULT = "@agent-default"
_CURSOR_LEVELS = {"none", "minimal", "low", "medium", "high", "xhigh", "extra-high", "max"}

# The Orca launch picker defaults plus the existing Studio choices.
_CODEBUDDY_EFFORTS = ["minimal", "low", "medium", "high", "xhigh", "max"]
_CODEBUDDY_MODEL_IDS = (
    "default-model", "fast-model", "balanced-model", "primary-model", "deep-model",
    "claude-sonnet-5",
    "claude-sonnet-5-1m",
    "claude-sonnet-4.6",
    "claude-opus-5.5",
    "claude-sonnet-5.5",
    "claude-haiku-5.5",
    "claude-opus-5",
    "claude-opus-4.8-1m",
    "claude-opus-4.7-1m",
    "claude-opus-4.6-1m",
    "gemini-3.1-pro",
    "gemini-3.5-flash",
    "gpt-6.2-astra",
    "gpt-6.2-sol",
    "gpt-6-astra",
    "gpt-6.1-sol",
    "gpt-6-sol",
    "gpt-6-luna",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-5.6-luna",
    "glm-5.4",
    "glm-5.3-ioa",
    "glm-5.3-flash-ioa",
    "glm-5.3-flashx",
    "glm-5.2-ioa",
    "glm-5.2-internal-ioa",
    "minimax-m3.1-flash",
    "minimax-m3-ioa",
    "kimi-k3.1-pro-highspeed",
    "kimi-k3.1-pro",
    "kimi-k3-ioa",
    "kimi-k2.8-preview",
    "hy4std",
    "hy4.1-flash",
    "minimax-m4",
    "minimax-m4-highspeed",
    "echo",
    "deepseek-v4.1-flash",
    "kimi-k3.2-flash",
    "deepseek-v4-pro-ioa",
    "mimo-v2.6-pro",
)



def _choices(names, efforts=()):
    return [{"id": name, "efforts": list(efforts)} for name in names]


def offline(provider: str) -> list[dict]:
    standard = ("low", "medium", "high")
    extended = (*standard, "xhigh")
    if provider == "CODEX":
        common = ("minimal", *extended)
        return (
            _choices(("gpt-6-astra", "gpt-6-luna"), extended)
            + _choices(("gpt-5.6-sol", "gpt-5.6-terra"), (*common, "max", "ultra"))
            + _choices(("gpt-5.6-luna",), (*common, "max"))
            + _choices(("gpt-5.5", "gpt-5.2-codex"), common)
        )
    if provider == "CODEBUDDY":
        return _choices(_CODEBUDDY_MODEL_IDS, _CODEBUDDY_EFFORTS)
    if provider == "CURSOR":
        return _choices(("auto",)) + _choices(("gpt-5.3-codex", "claude-opus-4-8"), standard)
    if provider == "CLAUDE":
        return _choices(("fable", "opus", "sonnet", "haiku"), (*extended, "max"))
    if provider == "GEMINI":
        return _choices(("gemini-3.1-pro-preview", "gemini-3.8-flash", "gemini-3-flash-preview",
                         "gemini-2.5-pro", "gemini-3.5-flash-lite"))
    if provider == "GROK":
        return _choices(("grok-4.7", "grok-4.6"), extended) + _choices(("grok-4.5",), standard)
    # A sentinel for an explicit decision to delegate model choice. Never pass
    # this string to an agent as a model or use it to stand in for an empty listing.
    return _choices((DEFAULT,))


def cursor_options(models: list[dict]) -> list[dict]:
    """Don't offer an effort if the Cursor choice is already a concrete variant."""
    choices = []
    for item in models:
        name = item["id"]
        fixed = (name in {"auto", "default"}
                 or name.endswith(("-thinking", "-fast", *("-" + v for v in _CURSOR_LEVELS))))
        levels = [] if fixed else [v for v in item["efforts"] if v in _CURSOR_LEVELS]
        choices.append({"id": name, "efforts": levels})
    return choices


def cursor_target(model: str, effort: str) -> str:
    if not effort:
        return model
    suffix = "xhigh" if effort == "extra-high" else effort
    thinking = "-thinking" if model.startswith("claude-") else ""
    prefix = "cursor-" if model in ("grok-4.5", "grok-4.6") else ""
    return f"{prefix}{model}{thinking}-{suffix}"
