"""Lightweight public facade for portable FactorLab projects."""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = ["load_panel", "__version__"]


def __getattr__(name: str) -> object:
    if name == "load_panel":
        from .io.artifacts import read_rows

        def load_panel(path: str, *, expected_sha: str, columns: list[str] | None = None) -> list[dict]:
            """Read a pinned bars projection without opening a mutable database."""
            return read_rows(path, "bars", columns=columns, expected_sha=expected_sha)

        return load_panel
    raise AttributeError(name)
