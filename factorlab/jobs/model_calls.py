"""One host switch decides whether Studio may start model processes or network calls."""

from __future__ import annotations

import os
from collections.abc import Mapping

from . import agent_discovery

ENV = "FACTORLAB_ENABLE_MODEL_CALLS"


def enabled(environ: Mapping[str, str] | None = None) -> bool:
    """Ordinary projects allow model calls unless the host explicitly disables them.

    Unset and ``1`` allow; ``0``, empty and any unexpected value disable. The
    isolated built-in demo is always disabled, even when ``1`` is set.
    """
    env = os.environ if environ is None else environ
    if agent_discovery.DEMO_DIRS in env:
        return False
    value = env.get(ENV)
    return value is None or value == "1"
