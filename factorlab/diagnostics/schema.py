"""Whitelisted event schema for project-local diagnostics logs."""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone

EVENTS = frozenset({
    "cli.start", "cli.finish", "server.start", "server.stop",
    "worker.tick", "worker.error", "worker.recover",
    "api.request", "api.command", "api.stream",
    "model.start", "model.result",
    "browser.page", "browser.action", "browser.error", "browser.network", "browser.stream",
})
COMPONENTS = ("cli", "server", "api", "worker", "model", "browser")
LEVELS = ("INFO", "WARN", "ERROR")
PAGES = frozenset({"workbench", "data", "produce", "research", "compose", "books",
                   "settings", "records", "help", "other"})
LAYERS = frozenset({"L1", "L2", "L3", "L4", "L5", "L6"})
METHODS = frozenset({"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"})
RESULT_KINDS = ("success", "failure", "refused", "cancelled", "unknown")
RESULT_TYPES = ("question", "recipe", "patch", "source", "spec", "plugin", "proposal",
                "trial", "invalid", "unavailable")

COMMON_KEYS = ("v", "ts", "trace_id", "run_id", "component", "event", "level", "code")
OPTIONAL_KEYS = (
    "duration_ms", "route", "method", "http_status", "resource", "action", "status",
    "command_ref", "object_ref", "reply_sha256", "page", "worker", "layer", "operation",
    "provider", "model", "effort", "mode", "skill", "role", "result_kind",
    "result_type", "reply_format", "reply_bytes", "cost_usd", "input_tokens",
    "output_tokens", "result_fields", "item_count",
)

CODE_RE = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
TRACE_RE = re.compile(r"[0-9a-f]{32}")
RUN_RE = re.compile(r"[0-9a-f]{64}|")
HEX64_RE = re.compile(r"[0-9a-f]{64}")
TS_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})\.(\d{3})Z")
_LOWER_ID = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_PROVIDER = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
_MODEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,46}[A-Za-z0-9])?")
_SKILL = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,46}[a-z0-9])?")
_ROUTE_SEG = re.compile(r"(?:[a-z][a-z0-9_-]{0,31}|\{[a-z][a-z0-9_]{0,15}\})")
_FIELD_KEY = re.compile(r"[a-z][a-z0-9_]{0,47}")
_SENSITIVE = ("sk-", "bearer", "password", "passwd", "secret", "api_key", "apikey",
              "access_key", "private_key", "authorization", "cookie", "-----begin")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _micros(moment: datetime) -> int:
    delta = moment - _EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def format_ms(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def format_seconds(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def timestamp_us(value: str) -> int:
    match = TS_RE.fullmatch(value)
    if not match:
        raise ValueError("LOG_FILTER_INVALID")
    year, month, day, hour, minute, second, millis = (int(part) for part in match.groups())
    moment = datetime(year, month, day, hour, minute, second, millis * 1000, tzinfo=timezone.utc)
    return _micros(moment)


def valid_ts(value: object) -> bool:
    if not isinstance(value, str):
        return False
    match = TS_RE.fullmatch(value)
    if not match:
        return False
    year, month, day, hour, minute, second, millis = (int(part) for part in match.groups())
    try:
        datetime(year, month, day, hour, minute, second, millis * 1000, tzinfo=timezone.utc)
    except ValueError:
        return False
    return True


def _suspicious(value: str) -> bool:
    lowered = value.lower()
    return any(token in lowered for token in _SENSITIVE)


def _string_field(key: str, value: object):
    if not isinstance(value, str) or not value or _suspicious(value):
        return None
    if key == "route":
        if value == "/":
            return value
        if len(value) > 160 or not value.startswith("/"):
            return None
        parts = value.split("/")[1:]
        if not 1 <= len(parts) <= 8:
            return None
        for part in parts:
            if not _ROUTE_SEG.fullmatch(part):
                return None
            if re.search(r"\d{4,}|[0-9a-f]{12,}", part):
                return None
        return value
    if key == "method":
        return value if value in METHODS else None
    if key == "page":
        return value if value in PAGES else None
    if key == "layer":
        return value if value in LAYERS else None
    if key == "result_kind":
        return value if value in RESULT_KINDS else None
    if key == "result_type":
        return value if value in RESULT_TYPES else None
    if key in ("resource", "action", "status", "worker", "operation", "effort", "mode",
               "role", "reply_format"):
        return value if _LOWER_ID.fullmatch(value) else None
    if key == "provider":
        return value if _PROVIDER.fullmatch(value) else None
    if key == "model":
        return value if _MODEL.fullmatch(value) and ".." not in value else None
    if key == "skill":
        return value if _SKILL.fullmatch(value) and ".." not in value else None
    if key in ("command_ref", "object_ref"):
        return value if HEX64_RE.fullmatch(value) else None
    if key == "reply_sha256":
        return value if HEX64_RE.fullmatch(value) else None
    return None


def _integer_field(key: str, value: object):
    if type(value) is not int:
        return None
    if key == "duration_ms":
        return value if 0 <= value <= 1_000_000_000 else None
    if key == "http_status":
        return value if 100 <= value <= 599 else None
    return value if 0 <= value <= 1_000_000_000_000 else None


def _optional_value(key: str, value: object):
    if key in ("duration_ms", "http_status", "reply_bytes", "input_tokens",
               "output_tokens", "item_count"):
        return _integer_field(key, value)
    if key == "cost_usd":
        if type(value) not in (int, float) or not math.isfinite(value):
            return None
        return value if 0 <= value <= 1_000_000 else None
    if key == "result_fields":
        if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= 32:
            return None
        cleaned = []
        for item in value:
            if not isinstance(item, str) or not _FIELD_KEY.fullmatch(item) or _suspicious(item):
                return None
            cleaned.append(item)
        return cleaned
    return _string_field(key, value)


def clean_code(value: object) -> str:
    if isinstance(value, str) and CODE_RE.fullmatch(value):
        return value
    return ""


def clean_fields(fields: dict) -> dict:
    cleaned = {}
    for key in OPTIONAL_KEYS:
        if key not in fields:
            continue
        value = _optional_value(key, fields[key])
        if value is not None:
            cleaned[key] = value
    return cleaned


def project_event(raw: bytes) -> dict | None:
    """Validate one JSONL event line and return only whitelisted fields."""
    try:
        text = raw.decode("utf-8")
        document = json.loads(text)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(document, dict):
        return None
    if type(document.get("v")) is not int or document.get("v") != 1:
        return None
    if not valid_ts(document.get("ts")):
        return None
    trace_id = document.get("trace_id")
    if not isinstance(trace_id, str) or not TRACE_RE.fullmatch(trace_id):
        return None
    run_id = document.get("run_id")
    if not isinstance(run_id, str) or not RUN_RE.fullmatch(run_id):
        return None
    event = document.get("event")
    if not isinstance(event, str) or event not in EVENTS:
        return None
    component = document.get("component")
    if component not in COMPONENTS or event.split(".", 1)[0] != component:
        return None
    level = document.get("level")
    if not isinstance(level, str) or level not in LEVELS:
        return None
    code = document.get("code")
    if not isinstance(code, str) or (code and not CODE_RE.fullmatch(code)):
        return None
    projected = {
        "v": 1, "ts": document["ts"], "trace_id": trace_id, "run_id": run_id,
        "component": component, "event": event, "level": level, "code": code,
    }
    for key in OPTIONAL_KEYS:
        if key not in document:
            continue
        value = _optional_value(key, document[key])
        if value is not None:
            projected[key] = value
    return projected
