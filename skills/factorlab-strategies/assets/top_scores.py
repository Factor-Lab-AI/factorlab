"""Allocate 75% of capital to the highest visible scores."""

from factorlab.api import Rule


def decide(visible, params):
    count = params["count"]
    if type(count) is not int or count < 1:
        raise ValueError("INVALID_COUNT")
    ranked = sorted((row for row in visible if row["value"] is not None),
                    key=lambda row: (-row["value"], row["sid"]))
    chosen = ranked[:count]
    return {row["sid"]: 0.75 / len(chosen) for row in chosen}


def build() -> Rule:
    return Rule("top_scores", "1.0", decide, {"count": 2})
