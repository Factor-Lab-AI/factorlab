"""Run-bound diagnostics port. HTTP routes cannot choose a path or another run."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from factorlab import diagnostics
from factorlab.public_errors import public_code


@dataclass(frozen=True)
class StudioDiagnostics:
    root: Path
    run_id: str

    public_code = staticmethod(public_code)

    def now(self) -> float:
        return diagnostics.clock.monotonic()

    def bind(self, trace_id: str):
        return diagnostics.bind(self.root, run_id=self.run_id, trace_id=trace_id)

    def emit(self, event: str, **fields) -> bool:
        return diagnostics.emit(event, **fields)

    def query(self, **filters) -> dict:
        return diagnostics.query(self.root, run_id=self.run_id, **filters)
