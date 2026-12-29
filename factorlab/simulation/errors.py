"""Simulation error type and stable error codes."""
from __future__ import annotations


class SimulationError(ValueError):
    """Stable simulation error carrying a machine-readable ``code``."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)
