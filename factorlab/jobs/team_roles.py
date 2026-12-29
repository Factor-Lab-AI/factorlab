"""Pure validation and normalization helpers for Studio role assignments."""

from __future__ import annotations

ROLE_KEYS: tuple[str, ...] = (
    "lead",
    "researcher",
    "engineer",
    "reviewer",
    "analyst",
)
_MAX_VALUE_LENGTH = 200


def default_roles() -> dict[str, str]:
    """Return a fresh role mapping with every role set to empty."""
    return {key: "" for key in ROLE_KEYS}


def _fail() -> ValueError:
    return ValueError("INVALID_ROLES")


def _has_control_char(value: str) -> bool:
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def _validate_value(value: object) -> str:
    if not isinstance(value, str):
        raise _fail()
    if (
        len(value) > _MAX_VALUE_LENGTH
        or value != value.strip()
        or _has_control_char(value)
    ):
        raise _fail()
    return value


def normalize_roles(roles: object) -> dict[str, str]:
    """Validate roles and return a fresh mapping in canonical key order."""
    if not isinstance(roles, dict) or set(roles) != set(ROLE_KEYS):
        raise _fail()
    return {key: _validate_value(roles[key]) for key in ROLE_KEYS}
