"""Pure validation and redaction rules for the FL Studio 2.1 model call log."""

from __future__ import annotations

import math
import re
from datetime import datetime

from . import orca_catalog

ERROR_FALLBACK = "MODEL_ERROR"
ROLE_LEGACY = "legacy"
ROLE_KEYS = ("lead", "researcher", "engineer", "reviewer", "analyst")
PROFILE_MODES = ("cli", "command", "compatible")

_ERROR_CODE_RE = re.compile(r"[A-Z][A-Z0-9_]{1,80}")
_PROVIDER_RE = re.compile(r"[A-Z][A-Z0-9_]{0,31}")
_MAX_LABEL_LENGTH = 200
_MAX_ROLE_LIMIT = 10000


def _has_control(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _clean_label(value: object, code: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise ValueError(code)
    minimum = 0 if allow_empty else 1
    if not minimum <= len(value) <= _MAX_LABEL_LENGTH:
        raise ValueError(code)
    if value != value.strip() or _has_control(value):
        raise ValueError(code)
    return value


def _require_int(
    value: object, code: str, *, minimum: int, maximum: int | None = None
) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(code)
    if maximum is not None and value > maximum:
        raise ValueError(code)
    return value


def sanitize_error(error: object) -> str:
    if type(error) is str:
        if error == "":
            return ""
        if _ERROR_CODE_RE.fullmatch(error) is not None:
            return error
    return ERROR_FALLBACK


def valid_cost(cost_usd: object) -> float | None:
    if cost_usd is None:
        return None
    if isinstance(cost_usd, bool) or not isinstance(cost_usd, (int, float)):
        raise ValueError("INVALID_COST")
    try:
        value = float(cost_usd)
    except OverflowError:
        raise ValueError("INVALID_COST") from None
    if not math.isfinite(value) or value < 0:
        raise ValueError("INVALID_COST")
    if value == 0:
        return 0.0
    return value


def parse_run(run: object) -> dict:
    if not isinstance(run, dict):
        raise ValueError("INVALID_RUN")
    run_id = _clean_label(run.get("run_id"), "INVALID_RUN")
    revision = _require_int(run.get("revision"), "INVALID_RUN", minimum=0)
    config = run.get("config")
    if not isinstance(config, dict):
        raise ValueError("INVALID_RUN")
    handoff = run.get("handoff")
    if not isinstance(handoff, dict):
        raise ValueError("INVALID_RUN")
    handoff_id = _clean_label(handoff.get("handoff_id"), "INVALID_RUN")
    context = handoff.get("context")
    if context is None:
        context = {}
    if not isinstance(context, dict):
        raise ValueError("INVALID_RUN")
    role_value = context.get("role")
    if role_value is None or role_value == "":
        role = ROLE_LEGACY
    else:
        role = _clean_label(role_value, "INVALID_RUN")
    shared_limit: int | None = None
    role_limits: dict[str, int] = {}
    if "design" in config:
        design = config["design"]
        if not isinstance(design, dict):
            raise ValueError("INVALID_RUN")
        shared_limit = _require_int(design.get("max_calls"), "INVALID_RUN", minimum=0)
        raw_limits = design.get("role_limits", {})
        if not isinstance(raw_limits, dict):
            raise ValueError("INVALID_RUN")
        for key, value in raw_limits.items():
            if type(key) is not str or key not in ROLE_KEYS:
                raise ValueError("INVALID_RUN")
            role_limits[key] = _require_int(
                value, "INVALID_RUN", minimum=0, maximum=_MAX_ROLE_LIMIT
            )
    return {
        "run_id": run_id,
        "handoff_id": handoff_id,
        "role": role,
        "revision": revision,
        "shared_limit": shared_limit,
        "role_limits": role_limits,
    }


def parse_profile(profile: object) -> dict:
    if not isinstance(profile, dict):
        raise ValueError("INVALID_PROFILE")
    profile_id = _clean_label(profile.get("id"), "INVALID_PROFILE")
    mode = profile.get("mode")
    if type(mode) is not str or mode not in PROFILE_MODES:
        raise ValueError("INVALID_PROFILE")
    provider = profile.get("provider")
    if type(provider) is not str or _PROVIDER_RE.fullmatch(provider) is None:
        raise ValueError("INVALID_PROFILE")
    model = profile.get("model")
    if type(model) is not str or not orca_catalog.valid_choice(model, mode):
        raise ValueError("INVALID_PROFILE")
    if "effort" in profile:
        effort = _clean_label(profile["effort"], "INVALID_PROFILE", allow_empty=True)
    else:
        effort = ""
    return {
        "profile_id": profile_id,
        "provider": provider,
        "model": model,
        "effort": effort,
        "mode": mode,
    }


def parse_command_id(command_id: object) -> str:
    if type(command_id) is not str:
        raise ValueError("INVALID_COMMAND_ID")
    if command_id == "":
        return ""
    if (
        len(command_id) > _MAX_LABEL_LENGTH
        or not command_id.strip()
        or _has_control(command_id)
    ):
        raise ValueError("INVALID_COMMAND_ID")
    return command_id


def parse_previous_id(previous_id: object) -> str:
    return _clean_label(previous_id, "INVALID_PREVIOUS_ID")


def parse_actor(actor: object) -> str:
    return _clean_label(actor, "INVALID_ACTOR")


def parse_call_id(call_id: object) -> str:
    return _clean_label(call_id, "INVALID_CALL_ID")


def parse_run_id(run_id: object) -> str:
    return _clean_label(run_id, "INVALID_RUN")


def elapsed_ms(started_at: object, finished_at: datetime) -> int:
    if type(started_at) is not str:
        raise ValueError("CALL_LOG_INVALID")
    try:
        started = datetime.fromisoformat(started_at)
    except ValueError:
        raise ValueError("CALL_LOG_INVALID") from None
    if started.tzinfo is None or started.utcoffset() is None:
        raise ValueError("CALL_LOG_INVALID")
    if not isinstance(finished_at, datetime):
        raise ValueError("CALL_LOG_INVALID")
    if finished_at.tzinfo is None or finished_at.utcoffset() is None:
        raise ValueError("CALL_LOG_INVALID")
    return max(0, int(round((finished_at - started).total_seconds() * 1000)))
