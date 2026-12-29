"""Public error type for the local L6 admin interface."""
from __future__ import annotations

from typing import Any


class SixError(Exception):
    """An expected failure that can be shown to the local operator."""

    def __init__(self, code: str, message: str, status: int = 422, **detail: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail
