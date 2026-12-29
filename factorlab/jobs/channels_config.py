"""Pure validation and rendering helpers for Studio model channels."""

from __future__ import annotations

import math
import re

PROVIDER_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,31}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
EFFORT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")

_INVALID = "CHANNELS_CONFIG_INVALID"
_CATALOG_INVALID = "CHANNELS_CATALOG_INVALID"
_CODEX_INVALID = "CODEX_MODELS_INVALID"
_COMMAND_KEYS = frozenset(
    {"provider", "name", "executable", "args", "models", "timeout_s"}
)
_MODEL_KEYS = frozenset({"id", "efforts"})


def _has_control_char(text: str) -> bool:
    return any(ord(char) < 32 or ord(char) == 127 for char in text)


def _validate_provider(value: object) -> str:
    if not isinstance(value, str) or PROVIDER_RE.fullmatch(value) is None:
        raise ValueError(_INVALID)
    return value


def _validate_name(value: object) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 100
        or not value.strip()
        or _has_control_char(value)
    ):
        raise ValueError(_INVALID)
    return value


def _validate_executable(value: object) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 1024
        or not value.startswith("/")
        or value.endswith("/")
        or _has_control_char(value)
        or ".." in value.split("/")
    ):
        raise ValueError(_INVALID)
    return value


def _validate_args(value: object) -> list[str]:
    if not isinstance(value, list) or len(value) > 64:
        raise ValueError(_INVALID)
    result: list[str] = []
    for arg in value:
        if (
            not isinstance(arg, str)
            or not 1 <= len(arg) <= 256
            or _has_control_char(arg)
        ):
            raise ValueError(_INVALID)
        remainder = arg.replace("{model}", "").replace("{effort}", "")
        if "{" in remainder or "}" in remainder:
            raise ValueError(_INVALID)
        result.append(arg)
    return result


def valid_model(name: str) -> bool:
    """The optional context-window suffix is part of a CLI selector, never an argument."""
    if len(name) > 128 or ".." in name:
        return False
    return MODEL_RE.fullmatch(re.sub(r"\[\d{1,3}[mk]\]\Z", "", name, flags=re.ASCII)) is not None


def _normalize_models(
    value: object, error: str, *, minimum: int, maximum: int | None = None
) -> list[dict]:
    if not isinstance(value, list) or len(value) < minimum:
        raise ValueError(error)
    if maximum is not None and len(value) > maximum:
        raise ValueError(error)
    result: list[dict] = []
    seen_ids: set[str] = set()
    for model in value:
        if not isinstance(model, dict) or set(model) != _MODEL_KEYS:
            raise ValueError(error)
        model_id = model["id"]
        if (
            not isinstance(model_id, str)
            or not valid_model(model_id)
            or model_id in seen_ids
        ):
            raise ValueError(error)
        seen_ids.add(model_id)
        efforts = model["efforts"]
        if not isinstance(efforts, list) or len(efforts) > 32:
            raise ValueError(error)
        normalized_efforts: list[str] = []
        seen_efforts: set[str] = set()
        for effort in efforts:
            if (
                not isinstance(effort, str)
                or EFFORT_RE.fullmatch(effort) is None
                or effort in seen_efforts
            ):
                raise ValueError(error)
            seen_efforts.add(effort)
            normalized_efforts.append(effort)
        result.append({"id": model_id, "efforts": normalized_efforts})
    return result


def _validate_models(value: object) -> list[dict]:
    return _normalize_models(value, _INVALID, minimum=1, maximum=64)


def _validate_timeout(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(_INVALID)
    try:
        timeout = float(value)
    except (OverflowError, ValueError):
        raise ValueError(_INVALID) from None
    if not math.isfinite(timeout) or timeout < 1 or timeout > 600:
        raise ValueError(_INVALID)
    return timeout


def normalize_commands(data: object) -> list[dict]:
    if not isinstance(data, dict) or set(data) != {"commands"}:
        raise ValueError(_INVALID)
    commands = data["commands"]
    if not isinstance(commands, list):
        raise ValueError(_INVALID)
    result: list[dict] = []
    providers: set[str] = set()
    for command in commands:
        if not isinstance(command, dict) or set(command) != _COMMAND_KEYS:
            raise ValueError(_INVALID)
        provider = _validate_provider(command["provider"])
        if provider in providers:
            raise ValueError(_INVALID)
        providers.add(provider)
        result.append(
            {
                "provider": provider,
                "name": _validate_name(command["name"]),
                "executable": _validate_executable(command["executable"]),
                "args": _validate_args(command["args"]),
                "models": _validate_models(command["models"]),
                "timeout_s": _validate_timeout(command["timeout_s"]),
            }
        )
    return result


def normalize_catalog(data: object) -> dict[str, list[dict]]:
    if not isinstance(data, dict):
        raise ValueError(_CATALOG_INVALID)
    result: dict[str, list[dict]] = {}
    for provider, models in data.items():
        if not isinstance(provider, str) or PROVIDER_RE.fullmatch(provider) is None:
            raise ValueError(_CATALOG_INVALID)
        result[provider] = _normalize_models(models, _CATALOG_INVALID, minimum=0)
    return result


def extract_codex_models(data: object) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        raise ValueError(_CODEX_INVALID)
    result: list[dict] = []
    by_id: dict[str, dict] = {}
    for entry in data["models"]:
        if not isinstance(entry, dict):
            continue
        if entry.get("visibility") != "list":
            continue
        slug = entry.get("slug")
        if (
            not isinstance(slug, str)
            or not valid_model(slug)
        ):
            continue
        existing = by_id.get(slug)
        if existing is None:
            existing = {"id": slug, "efforts": []}
            by_id[slug] = existing
            result.append(existing)
        seen_efforts = set(existing["efforts"])
        levels = entry.get("supported_reasoning_levels")
        if isinstance(levels, list):
            for level in levels:
                if not isinstance(level, dict):
                    continue
                effort = level.get("effort")
                if (
                    isinstance(effort, str)
                    and EFFORT_RE.fullmatch(effort) is not None
                    and effort not in seen_efforts
                ):
                    seen_efforts.add(effort)
                    existing["efforts"].append(effort)
    return result


def merge_models(base: list[dict], extra: list[dict]) -> list[dict]:
    result: list[dict] = []
    by_id: dict[str, dict] = {}
    for models in (base, extra):
        for model in models:
            model_id = model["id"]
            existing = by_id.get(model_id)
            if existing is None:
                existing = {"id": model_id, "efforts": []}
                by_id[model_id] = existing
                result.append(existing)
            seen_efforts = set(existing["efforts"])
            for effort in model["efforts"]:
                if effort not in seen_efforts:
                    seen_efforts.add(effort)
                    existing["efforts"].append(effort)
    return result


def render_args(
    template: list[str] | tuple[str, ...], model: str, effort: str
) -> list[str]:
    if (
        not isinstance(model, str)
        or not valid_model(model)
    ):
        raise ValueError(_INVALID)
    if not isinstance(effort, str) or (
        effort != "" and EFFORT_RE.fullmatch(effort) is None
    ):
        raise ValueError(_INVALID)
    rendered_items: list[tuple[str, bool]] = []
    for token in template:
        has_placeholder = "{model}" in token or "{effort}" in token
        if effort == "" and "{effort}" in token:
            if (
                token == "{effort}"
                and rendered_items
                and rendered_items[-1][0].startswith("-")
                and "=" not in rendered_items[-1][0]
                and not rendered_items[-1][1]
            ):
                rendered_items.pop()
            continue
        rendered_items.append(
            (
                token.replace("{model}", model).replace("{effort}", effort),
                has_placeholder,
            )
        )
    return [text for text, _ in rendered_items]
