"""Observe one authorized model exchange, independently of task and grant ledgers."""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable, Mapping
from contextvars import ContextVar

# Per-exchange facts only. A missing usage report must never inherit a previous bill.
_facts: ContextVar[dict | None] = ContextVar("model_diagnostics", default=None)
_FIELDS = frozenset(
    """
days append_days delay_minutes start symbols rename rebuild provider interval unit
lookback ridge count weight offset name params unlock keep restore generations iterations
candidates budget patience min_delta seed initial_cash fee_bps slippage_bps end_excl mode
approve note ok operation kind defaults choices version direction window signal
""".split()
)
_PRIVATE = re.compile(
    r"(?i)(?:[\\/@]|bearer|secret|private|sentinel|password|cookie|token|credential|"
    r"api[-_]?key|sk[-_]|ghp_|github_pat_|AKIA|[a-f0-9]{32,})"
)
_FAILURES = {
    "bridge: model response is invalid": "CHANNEL_OUTPUT_INVALID",
    "bridge: model response is too large": "CHANNEL_OUTPUT_TOO_LARGE",
    "bridge: model tool calls are not allowed": "CHANNEL_OUTPUT_SCHEMA_INVALID",
    "bridge: model endpoint returned an error": "MODEL_HTTP_ERROR",
    "bridge: model endpoint redirect is not allowed": "MODEL_REDIRECT_BLOCKED",
    "bridge: model request failed": "MODEL_UNAVAILABLE",
}


def usage(data: object) -> None:
    """Copy bounded numeric fields only. Do not infer costs or a token count."""
    facts = _facts.get()
    if facts is None or not isinstance(data, dict):
        return
    for name, alias in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens")):
        n = data.get(name, data.get(alias))
        if type(n) is int and 0 <= n <= 10**12:
            facts[name] = n


def failure(code: str) -> None:
    facts = _facts.get()
    if facts is not None:
        facts["code"] = code


def _identity(value: object) -> str:
    if (
        type(value) is str
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}", value)
        and not _PRIVATE.search(value)
    ):
        return value
    return ""


def _format(raw: str) -> str:
    text = raw.lstrip()
    if text.startswith("```"):
        return "fenced_json"
    return "json" if text.startswith(("{", "[")) else "text"


def _error_code(exc: Exception, parsing: bool, shape: str) -> str:
    from .jobs.providers import CHANNEL_ERRORS

    if isinstance(exc, TimeoutError):
        return "CHANNEL_TIMEOUT"
    code = str(exc) if isinstance(exc, ValueError) else ""
    if code in CHANNEL_ERRORS | {
        "HYPOTHESIS_REPLY_INVALID",
        "HYPOTHESIS_SPEC_INVALID",
        "CHANNEL_OUTPUT_SCHEMA_INVALID",
        "CHANNEL_OUTPUT_PARSE_FAILED",
        "MODEL_CALLS_DISABLED",
        "ENDPOINT_CHANGED",
        "AGENT_DISABLED",
    }:
        return code
    if parsing:
        return "CHANNEL_OUTPUT_PARSE_FAILED" if shape == "text" else "CHANNEL_OUTPUT_SCHEMA_INVALID"
    return _FAILURES.get(code, "MODEL_UNAVAILABLE")


def _result(parsed: Mapping, operation: str) -> dict:
    kind = next((k for k in ("question", "recipe", "patch", "source", "spec") if k in parsed), "")
    payload = parsed[kind] if kind else parsed
    keys = sorted(_FIELDS.intersection(payload)) if isinstance(payload, dict) else []
    if operation == "trial":
        return dict(
            result_type="trial",
            result_fields=keys,
            code="" if parsed == {"ok": True} else "TEST_FAILED",
        )
    return dict(
        result_type=kind or ("plugin" if operation == "hypothesis" else "proposal"),
        result_fields=keys,
    )


def exchange(
    profile: dict,
    *,
    layer: str,
    operation: str,
    skill: str,
    invoke: Callable[[], str],
    parse: Callable[[str], dict],
    role: str = "",
) -> dict:
    """Do not retry, change a pin, log a payload or reinterpret a caller's exception."""
    from .jobs import bridge
    from . import diagnostics

    common = dict(operation=operation, layer=layer, skill=skill, role=role)
    common.update(
        {key: _identity(profile.get(key)) for key in ("provider", "mode", "model", "effort")}
    )
    common["effort"] = common["effort"] or "default"
    common = {k: v for k, v in common.items() if v}
    diagnostics.emit("model.start", status="started", **common)
    started = time.monotonic()
    bridge.last_cost.set(None)
    facts: dict = {}
    token = _facts.set(facts)
    parsing = False
    try:
        raw = invoke()
        if isinstance(raw, str):
            body = raw.encode("utf-8", errors="replace")
            facts.update(
                reply_format=_format(raw),
                reply_bytes=len(body),
                reply_sha256=hashlib.sha256(body).hexdigest(),
            )
        parsing = True
        parsed = parse(raw)
        facts.update(_result(parsed, operation))
        return parsed
    except Exception as exc:
        facts.setdefault("code", _error_code(exc, parsing, facts.get("reply_format", "")))
        facts["result_type"] = "invalid" if parsing else "unavailable"
        raise
    finally:
        _facts.reset(token)
        cost = bridge.last_cost.get()
        if cost is not None:
            facts["cost_usd"] = cost
        failed = bool(facts.get("code"))
        outcome = (
            "refused"
            if facts.get("code") == "MODEL_REFUSED"
            else "failure"
            if failed
            else "success"
        )
        diagnostics.emit(
            "model.result",
            level="ERROR" if failed else "INFO",
            result_kind=outcome,
            status="failed" if failed else "success",
            duration_ms=int((time.monotonic() - started) * 1000),
            **common,
            **facts,
        )
