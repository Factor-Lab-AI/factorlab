"""Translate explicit offline edits, then validate every patch against the same ports."""

from __future__ import annotations

import math
import re
from datetime import date

from ..authoring.inputs import require

UNSUPPORTED = "ASSISTANT_UNSUPPORTED"
BAD_REPLY = "CHANNEL_OUTPUT_INVALID"
STUDY = {"generations", "iterations", "candidates", "budget", "patience", "min_delta", "seed"}
BOOK = {"initial_cash", "fee_bps", "slippage_bps", "symbols", "mode", "start", "end_excl"}
_LABELS = {
    "预算": "budget",
    "种子": "seed",
    "随机种子": "seed",
    "代数": "generations",
    "轮数": "iterations",
    "候选数": "candidates",
    "耐心": "patience",
    "最小改善量": "min_delta",
    "初始资金": "initial_cash",
    "本金": "initial_cash",
    "佣金": "fee_bps",
    "费率": "fee_bps",
    "滑点": "slippage_bps",
    "标的": "symbols",
    "起始日期": "start",
    "结束日期": "end_excl",
    "回看期": "lookback",
    "回看窗口": "lookback",
    "持股数": "count",
    "选股数": "count",
}
_NUMBER = re.compile(r"-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_EDIT = re.compile(
    r"(?:请)?(?:把|将)?((?:params\.)?\w+?)\s*(?:=|:|：|调整为|设为|改为|改成|为|\s)\s*(.+)"
)
_SPLIT = re.compile(r"[;；\n]|[,，](?=\s*(?:params\.)?\w+(?:\s*[=:：]|设为|改为|改成|调整为|\s+-?\d))")


def _scalar(token: str):
    if _NUMBER.fullmatch(token):
        if "." not in token and "e" not in token.lower():
            return int(token)
        value = float(token)
        require(math.isfinite(value), UNSUPPORTED)
        return value
    return {"true": True, "false": False}.get(token, token)


def choices(meta: dict) -> dict:
    return next(p["choices"] for p in meta["catalog"] if p["id"] == meta["target"])


def offline(text: str, meta: dict) -> dict:
    """Consume the entire request. Never silently apply the recognized half of a command."""
    text = text.strip().rstrip("。").strip()
    if text.lower() in ("使用当前配置", "use current settings"):
        return {"keep": True}
    if text.lower() in ("恢复原配置", "restore original settings"):
        return {"restore": True}
    paper = meta["layer"] == "L5"
    if paper and text in ("历史回放", "每日模拟"):
        return {"mode": "daily" if text == "每日模拟" else "replay"}
    search = re.fullmatch(r"搜索\s*(\d+)\s*组|search\s+(\d+)\s+trials?", text, re.IGNORECASE)
    if search and not paper:
        count = int(search[1] or search[2])
        return {
            "generations": 1,
            "iterations": 1,
            "candidates": count,
            "budget": count,
            "unlock": list(choices(meta)),
        }
    fields = BOOK if paper else STUDY
    params = {} if paper else choices(meta)
    result, seen = {}, set()
    # Commas inside a symbol list are values, not assignment separators.
    for part in _SPLIT.split(text):
        match = _EDIT.fullmatch(part.strip())
        require(match, UNSUPPORTED)
        key, token = match[1], match[2].strip()
        explicit = key.startswith("params.")
        key = key[7:] if explicit else _LABELS.get(key, "name" if key == "命名" else key)
        plugin_value = explicit or (key in params and key not in fields | {"name"})
        require((plugin_value, key) not in seen, UNSUPPORTED)
        seen.add((plugin_value, key))
        if plugin_value:
            require(key in params, UNSUPPORTED)
            require(not re.search(r"[,，=]", token), UNSUPPORTED)
            if key == "lookback":
                token = re.sub(r"\s*(?:个交易日|天|日)$", "", token)
            if token in ("auto", "自动搜索"):
                result.setdefault("unlock", []).append(key)
            else:
                result.setdefault("params", {})[key] = (
                    token if type(params[key][0]) is str else _scalar(token)
                )
        elif key == "name":
            result[key] = token
        elif key in fields:
            if key == "symbols":
                value = re.split(r"[\s,，、]+", token)
            elif key in ("start", "end_excl", "mode"):
                value = token
            else:
                multiplier = 1
                if key in ("fee_bps", "slippage_bps"):
                    if token.endswith(("%", "％")):
                        token, multiplier = token[:-1].strip(), 100
                    else:
                        token = re.sub(r"\s*(?:bps?|个?基点)$", "", token, flags=re.IGNORECASE)
                elif key == "initial_cash" and token.endswith("万"):
                    token, multiplier = token[:-1].strip(), 10000
                require(_NUMBER.fullmatch(token), UNSUPPORTED)
                value = _scalar(token) * multiplier
            result[key] = value
        else:
            raise ValueError(UNSUPPORTED)
    return result


def valid_name(value: object) -> str:
    require(type(value) is str and 1 <= len(value.strip()) <= 80 and value.isprintable())
    return value.strip()


def _study(runtime, meta: dict, base: dict, patch: dict) -> tuple[dict, int]:
    extra = patch.pop("params", {})
    remove = patch.pop("unlock", [])
    require(set(patch) <= STUDY and type(extra) is dict and type(remove) is list, BAD_REPLY)
    options = choices(meta)
    require(
        set(extra) <= options.keys()
        and all(type(k) is str and k in options for k in remove)
        and len(set(remove)) == len(remove)
        and not set(remove).intersection(extra),
        BAD_REPLY,
    )
    fixed = {k: v for k, v in base["params"].items() if k not in remove}
    cfg = runtime.registry.validate(base | patch | {"params": fixed | extra}, runtime.options)
    require(abs(cfg["seed"]) <= 2**53 - 1, "INVALID_CONFIG")
    trials = min(cfg["budget"], cfg["generations"] * cfg["iterations"] * cfg["candidates"])
    return cfg, trials


def _book(runtime, meta: dict, base: dict, patch: dict) -> tuple[dict, None]:
    require(set(patch) <= BOOK, BAD_REPLY)
    cfg = base | patch
    plan = next(p for p in meta["plans"] if p["strategy"] == meta["target"])
    for field in ("initial_cash", "fee_bps", "slippage_bps"):
        value = cfg[field]
        require(
            type(value) in (float, int)
            and (1 <= value <= 2**53 - 1 if field == "initial_cash" else 0 <= value < 10000),
            "INVALID_PLAN",
        )
    symbols = cfg["symbols"]
    require(
        cfg["mode"] in ("daily", "replay")
        and type(symbols) is list
        and symbols
        and all(type(s) is str for s in symbols)
        and set(symbols) <= set(plan["symbols"])
        and len(set(symbols)) == len(symbols),
        "INVALID_PLAN",
    )
    try:
        start, end = (date.fromisoformat(cfg[k]).isoformat() for k in ("start", "end_excl"))
    except (TypeError, ValueError):
        raise ValueError("INVALID_PLAN") from None
    require(
        (start, end) == (cfg["start"], cfg["end_excl"])
        and plan["start"] <= start < end <= plan["end_excl"],
        "INVALID_PLAN",
    )
    runtime.books.validate_window(cfg)
    return cfg, None


def apply(runtime, meta: dict, current: dict, changes: dict) -> tuple[dict, int | None]:
    """Neither the caller nor the model can choose a different upstream or execution mode."""
    require(type(changes) is dict and changes, BAD_REPLY)
    patch = changes.copy()
    if "keep" in patch:
        require(len(patch) == 1 and patch.pop("keep") is True, BAD_REPLY)
    restore = patch.pop("restore", False)
    require(type(restore) is bool, BAD_REPLY)
    base = meta["initial"] if restore else current
    if "name" in patch:
        base = base | {"name": valid_name(patch.pop("name"))}
    validate = _book if meta["layer"] == "L5" else _study
    return validate(runtime, meta, base, patch)
