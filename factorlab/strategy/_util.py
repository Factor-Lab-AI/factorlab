"""Canonical JSON, digest and UTC instant helpers for L4 strategy."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from .errors import StrategyError


def canonical_json(value: object) -> str:
    try:
        return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise StrategyError("NON_JSON_VALUE", "value is not canonical JSON") from exc


def digest(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def parse_instant(value: object, *, field: str = "time", code: str = "TIME_META") -> datetime:
    if not isinstance(value, str) or not value:
        raise StrategyError(code, f"{field} must be a UTC ISO string", context={"field": field})
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise StrategyError(code, f"{field} is not an ISO instant", context={"field": field}) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise StrategyError(code, f"{field} requires a timezone", context={"field": field})
    return parsed.astimezone(timezone.utc)


def format_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def normalise_instant(value: object, *, field: str = "time", code: str = "TIME_META") -> str:
    return format_instant(parse_instant(value, field=field, code=code))
