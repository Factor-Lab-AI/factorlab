"""Public model catalogue and immutable role choices. Never return a URL or executable."""

import os
import re

from . import bridge, model_calls, team
from .registry import digest
from .studio_rules import _validate_roles, role_limits

_EXTENDED = {"effort", "revision"}

# Only these public codes may cross from a channel into a receipt or a call record.
CHANNEL_ERRORS = frozenset({
    "CHANNEL_UNKNOWN", "CHANNEL_NOT_INSTALLED", "CHANNEL_UNSAFE",
    "CHANNEL_REVISION_STALE", "CHANNEL_MODEL_UNAVAILABLE", "CHANNEL_EFFORT_UNAVAILABLE",
    "CHANNEL_RUN_FAILED", "CHANNEL_TIMEOUT", "CHANNEL_EXIT_FAILED",
    "CHANNEL_OUTPUT_TOO_LARGE", "CHANNEL_OUTPUT_INVALID", "CHANNEL_EMPTY_RESPONSE",
    "CHANNEL_PROMPT_INVALID", "CHANNEL_CATALOG_INVALID", "CHANNEL_ADAPTER_REQUIRED",
})


def calls_enabled() -> bool:
    """Ordinary projects allow model calls by default; explicit off and demo disable."""
    return model_calls.enabled()


def disabled_result() -> dict:
    return dict(ok=True, ready=False, reason="MODEL_CALLS_DISABLED")


def _http_config() -> dict | None:
    try:
        providers = bridge._strict_json(os.environ.get("FACTORLAB_HTTP_MODELS", "{}"))
    except (ValueError, RecursionError):
        return None
    return providers if isinstance(providers, dict) else None


def _http(config: dict | None = None):
    if config is None:
        config = _http_config() or {}
    for provider, models in config.items():
        if (
            not bridge._PROVIDER_RE.fullmatch(provider)
            or not isinstance(models, list)
            or not models
        ):
            continue
        if not all(
            isinstance(row, dict)
            and set(row) == {"id", "efforts"}
            and isinstance(row["id"], str)
            and bridge._MODEL_RE.fullmatch(row["id"])
            and ".." not in row["id"]
            and isinstance(row["efforts"], list)
            and all(
                isinstance(e, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", e)
                for e in row["efforts"]
            )
            and len(set(row["efforts"])) == len(row["efforts"])
            for row in models
        ):
            continue
        if len({r["id"] for r in models}) != len(models):
            continue
        name = "本地 API" if provider == "LOCAL" else provider
        ok = team.check(
            dict(
                id="check",
                name=name,
                provider=provider,
                model=models[0]["id"],
                mode="compatible",
            )
        )["ready"]
        yield dict(
            provider=provider,
            name=name,
            mode="compatible",
            installed=ok,
            auth="ready" if ok else "missing",
            models=models,
            revision=digest(
                [provider, models, os.environ.get(f"FACTORLAB_{provider}_BASE_URL")]
            ),
            description="兼容服务 · 仅检查本机配置",
        )


def catalog():
    from . import agent_discovery, channels

    http = list(_http())
    overrides = {entry["provider"] for entry in http} & agent_discovery.EXTENDED
    local = [item for item in channels.catalog()
             if not (item["provider"] in overrides and item["mode"] == "cli")]
    reserved = {item["provider"] for item in local}
    return local + [item for item in http if item["provider"] not in reserved]


def validate(payload: dict) -> None:
    mode = payload.get("mode")
    extra = set(payload) - {"name", "mode", "provider", "model", "id"}
    if extra and extra != _EXTENDED:
        raise ValueError("INVALID_PROFILE")
    if mode in ("cli", "command") and extra == _EXTENDED:
        from . import channels

        channels.validate(payload)
        return
    if mode not in ("manual", "compatible") or (extra and mode == "manual"):
        raise ValueError("INVALID_PROFILE")
    if (
        not isinstance(payload["provider"], str)
        or not isinstance(payload["model"], str)
        or not re.fullmatch("[A-Z][A-Z0-9_]{0,31}", payload["provider"])
        or not bridge._MODEL_RE.fullmatch(payload["model"])
        or ".." in payload["model"]
    ):
        raise ValueError("INVALID_PROFILE")
    if mode == "manual":
        return
    from . import channels, channels_cli

    alias = payload["provider"]
    if alias in channels_cli.RESERVED_PROVIDERS or any(
        item["provider"] == alias for item in channels._load_commands()
    ):
        raise ValueError("CHANNEL_UNKNOWN")
    config = _http_config()
    if config is None:
        raise ValueError("CHANNEL_UNKNOWN")
    registered = next((item for item in _http(config) if item["provider"] == alias), None)
    # Studio 2.1 also supports a free-form HTTP alias when the host supplies
    # only BASE_URL/API_KEY. It must never override an explicitly listed model.
    if registered is None:
        if extra or alias in config:
            raise ValueError("CHANNEL_UNKNOWN")
        return
    if payload.get("revision") != registered["revision"]:
        raise ValueError("CHANNEL_REVISION_STALE")
    models = {item["id"]: item["efforts"] for item in registered["models"]}
    if payload["model"] not in models:
        raise ValueError("CHANNEL_MODEL_UNAVAILABLE")
    if payload["effort"] not in ["", *models[payload["model"]]]:
        raise ValueError("CHANNEL_EFFORT_UNAVAILABLE")


def check(profile, *, probe=False):
    if probe and not calls_enabled():
        return dict(ready=False, reason="MODEL_CALLS_DISABLED")
    if profile["mode"] in ("cli", "command"):
        from . import channels

        return channels.check(profile, probe=probe)
    if profile["mode"] == "compatible":
        try:
            validate(profile)
        except ValueError as exc:
            return dict(ready=False, reason=str(exc))
    return team.check(profile, probe=probe)


def require_ready(profile: dict) -> None:
    if profile["mode"] == "manual":
        raise ValueError("MODEL_UNAVAILABLE")
    status = check(profile)
    if not status["ready"]:
        reason = status.get("reason")
        raise ValueError(reason if reason in CHANNEL_ERRORS else "MODEL_UNAVAILABLE")


def endpoint_pin(profile):
    if profile["mode"] == "cli":
        from . import channels

        if not calls_enabled():
            raise ValueError("MODEL_CALLS_DISABLED")
        return channels.cli_pin(profile)
    return (
        digest(bridge._resolve_endpoint(profile["provider"]))
        if profile["mode"] == "compatible"
        else ""
    )


def verify_pin(profile, pin):
    if profile["mode"] == "cli":
        if not pin or pin != endpoint_pin(profile):
            raise ValueError("CHANNEL_REVISION_STALE")
        return
    if pin and pin != endpoint_pin(profile):
        raise ValueError("ENDPOINT_CHANGED")
    if profile["mode"] == "compatible":
        validate(profile)


def verify_team(payload, registry):
    if set(payload) != {"name", "roles", "role_limits"}:
        raise ValueError("INVALID_TEAM")
    role_limits(payload["role_limits"])
    for pid in set(_validate_roles(payload["roles"]).values()) - {"", "manual"}:
        registry.profile(pid)


def smoke(profile, *, is_enabled=None):
    """Explicit, synthetic one-shot validation. No research or user input."""
    if not calls_enabled():
        return disabled_result()
    try:
        require_ready(profile)
        if profile["mode"] == "cli":
            endpoint_pin(profile)
            if not calls_enabled():
                return disabled_result()
            if is_enabled is not None and not is_enabled(profile):
                return dict(ok=True, ready=False, reason="AGENT_DISABLED")
        result = bridge.request_proposal(
            profile,
            dict(
                handoff_id="studio-test",
                context=dict(iteration=1, summary='Reply exactly with {"ok":true}'),
                allowed_params={"ok": {"type": "bool"}},
            ),
            dict(layer="L2", dataset="project", params={}, seed=1),
        )
        if result == {"ok": True}:
            return dict(ok=True, ready=True, reason="TEST_PASSED")
    except Exception as exc:
        if isinstance(exc, ValueError) and str(exc) in CHANNEL_ERRORS:
            return dict(ok=True, ready=False, reason=str(exc))
    return dict(ok=True, ready=False, reason="TEST_FAILED")
