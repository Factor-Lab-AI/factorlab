"""Bound standalone sources to the user's request, never to model-supplied code."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from hashlib import sha256

from factorlab.production.authoring.recipe import validate_recipe
from factorlab.production.authoring.sample import DEFAULT_START, DEMO_CURRENCY, DEMO_DOMAIN, build_synthetic
from factorlab.project import digest

from .inputs import INVALID_INPUT, require

_DAY = re.compile(
    r"(?<![.\d-])([0-9]+)\s*(?:个\s*)?(交易日|自然日|天|trading\s+(?:days?|sessions?)|sessions?|calendar\s+days?|days?)", re.I
)
_COUNT = re.compile(r"(?<![.\d-])([0-9]+)\s*(?:只|个标的|(?:(?:synthetic|fictional)\s+)?(?:symbols?|securities))", re.I)
_DATE = re.compile(r"(?<!\d)[0-9]{4}-[0-9]{2}-[0-9]{2}(?!\d)")
_DELAY = re.compile(r"(?<![.\d-])([0-9]+)\s*(?:分钟|minutes?)", re.I)
_APPEND = re.compile(r"追加|增加|append|extend", re.I)
_SYNTHETIC = re.compile(r"合成|虚构|模拟行情|\b(?:SYN|synthetic|fictional)\b", re.I)
_EXISTING = re.compile(r"当前行情|当前版本|选中|已有|本地文件|CSV|current prices|existing data", re.I)
_UNSUPPORTED = re.compile(r"分时|分钟线|周线|月线|小时线|\b(?:intraday|weekly|monthly|hourly)\b|\d+\s*(?:min|m|h)\b", re.I)
_SYMBOL = re.compile(r"(?<![a-zA-Z0-9.\-])[a-zA-Z][a-zA-Z0-9.\-]{0,14}(?![a-zA-Z0-9.\-])")
_RESERVED = {"YFINANCE", "K", "API", "OHLCV", "USD", "US", "DAY", "DAYS", "SYN", "CSV", "DAILY", "ETF"}
_QUESTION = "请说明要创建的来源，例如“合成 3 只虚构证券的 10 个交易日日线”或“用 yfinance 获取 QQQ 最近 10 个交易日的日线”。也可选择已有行情或上传 CSV。"
_LABEL = r"(?:CSV|yfinance|合成行情|合成数据|当前行情|已有行情|当前版本|synthetic data|current prices)"
_CHOICE = re.compile(rf"(?<![a-z0-9_.-])({_LABEL})\s*/\s*(?={_LABEL}(?![a-z0-9_.-]))", re.I)


def plain_choices(text: str) -> str:
    """Spell out alternatives between known source names before the privacy check."""
    connector = "或" if re.search(r"[\u4e00-\u9fff]", text) else " or "
    return _CHOICE.sub(r"\1" + connector, text)


@dataclass(frozen=True)
class Intent:
    kind: str
    fields: dict
    question: str = ""

    def instruction(self) -> str:
        if self.kind == "clarify":
            return ('The source is unclear. Return only {"question":"..."} asking for one source and the '
                    'missing details. Use words instead of slashes to separate choices.')
        if self.kind == "yfinance":
            return ('This is a source definition only. Never access a market. Return exactly this source '
                    'object, without any script or additional fields: ' + json.dumps({"source": self.fields}))
        return ('Create independent synthetic weekday prices. Use the following explicitly requested recipe '
                'parameters exactly, without inventing dates or other settings: ' + json.dumps(self.fields))


def intent(message: str, previous: dict) -> Intent:
    """Only unmistakable requests may yield prices or a provider definition."""
    text = message.strip()
    unknown = Intent("clarify", {}, _QUESTION)
    if _EXISTING.search(text) or _UNSUPPORTED.search(text) or re.search(
        r"[\\/`]|\.\.|https?:|其他项目|别的项目|命令|执行|脚本|SQL|\bpython\b|覆盖|删除|清空|不要合成|实时|盘中", text, re.I
    ):
        return unknown
    dates = _DAY.findall(text)
    starts = _DATE.findall(text)
    delays = _DELAY.findall(text)
    synthetic = _SYNTHETIC.search(text)
    if re.search("yfinance", text, re.I):
        if previous or synthetic or len(dates) != 1 or starts or delays:
            return unknown
        days, span = dates[0]
        chinese = re.search(r"[\u4e00-\u9fff]", text)
        symbols = [s.upper() for s in _SYMBOL.findall(text.rstrip("."))
                   if s.upper() not in _RESERVED and (s.isupper() or chinese)]
        if len(symbols) != 1 or symbols[0].endswith((".", "-")) or not 1 <= int(days) <= 365:
            return unknown
        return Intent("yfinance", dict(
            provider="yfinance", symbol=symbols[0], interval="1d", days=int(days),
            unit="sessions" if span.lower().startswith(("交易日", "trading", "session")) else "calendar",
        ))
    if (not synthetic and not previous) or re.search(r"真实|抓取|拉取|下载|联网|采集|\b(?:fetch|download|real|live)\b", text, re.I):
        return unknown
    count = _COUNT.findall(text)
    append = _APPEND.search(text)
    if (len(dates) > 1 or len(count) > 1 or len(starts) > 1 or len(delays) > 1
            or (count and not 1 <= int(count[0]) <= 32)
            or (dates and not 1 <= int(dates[0][0]) <= (365 if append else 3650))
            or (append and (not previous or count or starts))
            or (delays and (int(delays[0]) > 1440 or not re.search(r"可知|收盘|延迟|delay|close", text, re.I)))):
        return unknown
    fields = {}
    if starts:
        try:
            fields["start"] = date.fromisoformat(starts[0]).isoformat()
        except ValueError:
            return unknown
    if delays:
        fields["delay_minutes"] = int(delays[0])
    if dates:
        fields["append_days" if append else "days"] = int(dates[0][0])
    if count:
        fields["symbols"] = [f"SYN{i:02d}" for i in range(1, int(count[0]) + 1)]
    return Intent("synthetic", fields)


def synthetic_data(recipe: dict, name: str, version: str):
    """Independent synthetic inputs have their own identity and no inherited price rows."""
    values = validate_recipe(recipe, "sample")
    days = values.get("days", 60)
    symbols = values.get("symbols", ["SYN01", "SYN02", "SYN03", "SYN04"])
    require(days * len(symbols) <= 20000, INVALID_INPUT)
    return build_synthetic(
        name, version, DEMO_DOMAIN | {"universe": name}, DEMO_CURRENCY, days, symbols,
        date.fromisoformat(values["start"]) if "start" in values else DEFAULT_START,
        values.get("delay_minutes", 0),
    )


def definition(spec: dict) -> dict:
    # The script comes solely from the installed, trusted template. It is never executed by Studio.
    from factorlab.production.authoring.yfinance_source import render_yfinance_script

    require(type(spec) is dict and set(spec) == {"provider", "symbol", "days", "unit", "interval"}
            and spec["provider"] == "yfinance" and spec["interval"] == "1d", INVALID_INPUT)
    script = render_yfinance_script(spec["symbol"], spec["days"], spec["unit"])
    pin = sha256(script.encode()).hexdigest()
    return dict(source_id=digest([spec, pin]), spec=spec, script=script, script_sha256=pin, collected=False)
