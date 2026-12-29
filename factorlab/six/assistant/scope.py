"""Resolve one run's public settings. No private results are conversation inputs."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from factorlab.jobs import providers
from factorlab.project import digest, safe

from ..authoring.inputs import require
from . import recipes

SCOPE = "ASSISTANT_SCOPE"
SKILLS = {
    "L2": ("factorlab-factors", "a288bb1acd68beb0fa9ad14327eb8bb89b6c372c1be844ce1f298ad8c6d533ae"),
    "L3": ("factorlab-models", "d4fc625f152cbd22e1c7cb7efe13b2e3a66f1ab36449d014c2b2cc49a08d287b"),
    "L4": ("factorlab-strategies", "0437b4e686c06119aa36b45dc03915dc31d8ccf8fc0b4034c700eb1f6865445b"),
    "L5": ("factorlab-replay", "345e65cc071eaa510d47d9c9c226fb81e83001dfe82c8ff0c42cd26b2a4f99d1"),
}


def skill(layer: str) -> dict:
    """Resolve only the byte-pinned resource in this installation or source checkout."""
    name, expected = SKILLS[layer]
    package = Path(__file__).resolve().parents[2]
    checkout = package.parent
    try:
        folder = safe(package, "layer_skills")
        if (
            not folder.exists()
            and checkout.name not in ("site-packages", "dist-packages")
            and (checkout / "pyproject.toml").is_file()
            and (checkout / "scripts/build.py").is_file()
        ):
            folder = safe(checkout, "skills")
        file = safe(folder, name, "SKILL.md")
        require(file.is_file() and file.stat().st_size <= 16384)
        content = file.read_bytes()
        require(hashlib.sha256(content).hexdigest() == expected)
    except (OSError, ValueError):
        raise ValueError("ASSISTANT_SKILL_UNAVAILABLE") from None
    return {"name": name, "sha256": expected, "instructions": content.decode("utf-8")}


def _source(runtime, layer: str, source: str) -> dict:
    if not source:
        return {}
    require(re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", source), SCOPE)
    try:
        if layer == "L5":
            return runtime.books.configuration(source)
        config = runtime.jobs.configuration(source)
        require(config["layer"] == layer, SCOPE)
        return config
    except (KeyError, ValueError):
        raise ValueError(SCOPE) from None


def _book(plan: dict, original: dict) -> dict:
    config = {k: v for k, v in plan.items() if k != "timezone"}
    config.update(name="L5 · " + plan["strategy"].split("/")[1], mode="replay", frequency="1d")
    if original:
        require(original["strategy_sha"] == plan["strategy_sha"], SCOPE)
        # A daily editor cannot faithfully express a custom clock or part of a day.
        require(original.get("timezone", plan["timezone"]) == plan["timezone"], SCOPE)
        config.update({k: original[k] for k in config if k in original})
        config["frequency"] = "1d"
        # The account journal records full UTC midnights. The editor accepts trading dates.
        for key in ("start", "end_excl"):
            require(config[key][10:] in ("", "T00:00:00.000000Z"), SCOPE)
            config[key] = config[key][:10]
        config["symbols"] = config["symbols"] or plan["symbols"]
    return config


def _study(layer: str, target: str, original: dict) -> dict:
    config = {
        "name": f"{layer} · {target}",
        "layer": layer,
        "dataset": "project",
        "generations": 1,
        "iterations": 1,
        "candidates": 1,
        "patience": 0,
        "min_delta": 0.0,
        "budget": 1,
        "seed": 7,
        "params": {"plugin": target},
    }
    # An automatic or manual team is never cloned into a script evaluation.
    return {k: original.get(k, v) for k, v in config.items()} | {"profile_id": ""}


def describe(runtime, layer: str = "", source: str = "", target: str = "") -> dict:
    require(all(type(x) is str for x in (layer, source, target)) and layer in SKILLS, SCOPE)
    resource = skill(layer)
    original = _source(runtime, layer, source)
    paper = layer == "L5"
    plans = runtime.plans if paper else []
    catalog = [] if paper else runtime.options["catalog"][layer]
    available = {item["strategy" if paper else "id"]: item for item in plans or catalog}
    require(available, SCOPE)
    if original:
        fixed = original["strategy"] if paper else original["params"]["plugin"]
        require(not target or target == fixed, SCOPE)
        target = fixed
    target = target or next(iter(available))
    require(target in available, SCOPE)
    item = available[target]
    initial = _book(item, original) if paper else _study(layer, target, original)
    if source:
        initial["name"] = original["name"][:75] + " · 2"
    # A manual handoff may have had more candidates than the script search can evaluate.
    # Validate the copied settings before presenting a confirmation or charging for a turn.
    context = {"layer": layer, "target": target, "catalog": catalog, "plans": plans}
    initial, _ = recipes.apply(runtime, context, initial, {"keep": True})
    run = runtime.options["run_id"]
    pin = resource["sha256"]
    binding = digest([run, layer, source, target, pin, original, item, initial])
    local = {
        "provider": "LOCAL_RECIPE",
        "name": "本地规则",
        "mode": "local",
        "installed": True,
        "auth": "ready",
        "revision": pin,
        "description": "本机配置，不调用外部模型",
        "models": [{"id": "local-rules", "efforts": []}],
    }
    return {
        "run_id": run,
        "layer": layer,
        "source": source,
        "source_name": original.get("name", ""),
        "target": target,
        "binding": binding,
        "skill": {"name": resource["name"], "sha256": pin},
        "calls_enabled": providers.calls_enabled(),
        "local": local,
        "initial": initial,
        "catalog": catalog,
        "plans": plans,
    }
