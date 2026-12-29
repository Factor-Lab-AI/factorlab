"""L4 strategy errors with stable codes and de-identified context."""
from __future__ import annotations

from collections.abc import Mapping


class StrategyError(ValueError):
    """Contract violation raised by L4 strategy ports and checks."""

    def __init__(self, code: str, message: str = "", *, context: Mapping[str, object] | None = None):
        self.code = code
        self.context = dict(context or {})
        text = f"{code}: {message}" if message else code
        super().__init__(text)
