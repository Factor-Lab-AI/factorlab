"""Controlled L1 recipe authoring engine with lazy public exports."""
from __future__ import annotations

import importlib

__all__ = [
    "SAMPLE_FILES",
    "from_snapshot",
    "make_data",
    "offline_recipe",
    "render_script",
    "write_inputs",
]

_MODULES = {
    "from_snapshot": ".engine",
    "make_data": ".engine",
    "write_inputs": ".engine",
    "offline_recipe": ".recipe",
    "render_script": ".script",
}


def __getattr__(name: str):
    if name == "SAMPLE_FILES":
        from .sample import SAMPLE_FILES

        return SAMPLE_FILES
    module = _MODULES.get(name)
    if module is None:
        raise AttributeError(name)
    value = getattr(importlib.import_module(module, __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
