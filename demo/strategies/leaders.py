"""Allocate equal weights to the highest visible scores. Execution belongs to L5."""

from __future__ import annotations

from factorlab.api import Rule


def decide(visible: list[dict], params: dict) -> dict[str, float]:
    ranked = sorted((r for r in visible if r["value"] is not None),
                    key=lambda r: (-r["value"], r["sid"]))
    count = params["count"]
    if type(count) is not int or count <= 0:
        raise ValueError("INVALID_COUNT")
    chosen = ranked[:count]
    return {r["sid"]: 1.0 / len(chosen) for r in chosen}


def build() -> Rule:
    return Rule("leaders", "1.0", decide, {"count": 2})
