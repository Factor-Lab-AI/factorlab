"""Structured L1 production errors with stable codes and safe context."""
from __future__ import annotations


class ProductionError(ValueError):
    """An L1 recipe, source, calibration or publication error."""

    def __init__(self, code: str, message: str = "", **context):
        self.code = code
        self.context = context
        self.message = message or code
        super().__init__(f"{code}: {self.message}")

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, **self.context}
