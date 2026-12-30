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
_SYN_DAYS = re.compile(
    r"(?<![.\d-])([0-9]+)\s*(?:个\s*)?(?:UTC\s*)?(工作日|weekdays?|business\s+days?)", re.I
)
_CN_NUMBER = re.compile(r"[零〇一二两三四五六七八九十百千]+(?=\s*个?\s*(?:UTC\s*)?(?:工作日|交易日|自然日|天|只|标的|分钟))")


def numeric_units(text: str) -> str | None:
    """Translate quantities only before recognized units, never identifiers or dates."""
    def convert(match: re.Match) -> str:
        total = digit = 0
        bound = 10000
        for char in match[0].replace("两", "二").replace("〇", "零"):
            if char in "十百千":
                scale = 10 ** ("十百千".index(char) + 1)
                if scale >= bound or (not digit and (total or scale != 10)):
                    raise ValueError("ambiguous quantity")
                total += (digit or 1) * scale
                bound, digit = scale, 0
            else:
                if digit:
                    raise ValueError("ambiguous quantity")
                digit = "零一二三四五六七八九".index(char)
        return str(total + digit)

    try:
        return _CN_NUMBER.sub(convert, text)
    except ValueError:
        return None


_ID = r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}"
_ID_LIST = re.compile(rf"(?<![A-Za-z0-9._-]){_ID}(?:\s*[,、，]\s*{_ID})+(?![A-Za-z0-9._-])")


_COUNT = re.compile(r"(?<![.\d-])([0-9]+)\s*(?:只|个标的|(?:(?:synthetic|fictional)\s+)?(?:symbols?|securities))", re.I)
_DATE = re.compile(r"(?<!\d)[0-9]{4}-[0-9]{2}-[0-9]{2}(?!\d)")
_DELAY = re.compile(r"(?<![.\d-])([0-9]+)\s*(?:分钟|minutes?)", re.I)
_APPEND = re.compile(r"追加|增加|append|extend", re.I)
_SYNTHETIC = re.compile(r"合成|虚构|模拟行情|\b(?:SYN|synthetic|fictional)\b", re.I)
_EXISTING = re.compile(r"当前行情|当前版本|选中|已有|本地文件|CSV|current prices|existing data", re.I)
_UNSUPPORTED = re.compile(r"分时|分钟线|周线|月线|小时线|\b(?:intraday|weekly|monthly|hourly)\b|\d+\s*(?:min|m|h)\b", re.I)
_DAILY = re.compile(r"日K线|日线|日频|\b(?:daily|1d)\b", re.I)
_FREQUENCY = rf"(?:{_DAILY.pattern}|{_UNSUPPORTED.pattern})"
_FREQUENCY_EXCLUSION = re.compile(
    r"(?:不要(?:使用|用)?|不用|不使用|不需要|排除|而非|而不是|不含|无需|"
    r"\b(?:do\s+not|don't|not|without|exclude|instead\s+of|rather\s+than)\b)"
    rf"\s*{_FREQUENCY}(?:\s*(?:、|或(?:者)?|和|以及|\band\b|\bor\b)\s*{_FREQUENCY})*",
    re.I,
)
_FREQUENCY_ALIASES = {
    "分时": "intraday", "分钟线": "minute", "周线": "weekly", "月线": "monthly",
    "小时线": "hourly", "1h": "hourly",
}
_SYMBOL = re.compile(r"(?<![a-zA-Z0-9.\-])[a-zA-Z][a-zA-Z0-9.\-]{0,14}(?![a-zA-Z0-9.\-])")
_RESERVED = {"YFINANCE", "K", "API", "OHLCV", "USD", "US", "DAY", "DAYS", "SYN", "CSV", "DAILY", "ETF"}
_QUESTION = "请说明要创建的来源，例如“合成 3 只虚构证券的 10 个交易日日线”或“用 yfinance 获取 QQQ 最近 10 个交易日的日线”。也可选择已有行情或上传 CSV。"
_LABEL = r"(?:CSV|yfinance|合成行情|合成数据|当前行情|已有行情|当前版本|synthetic data|current prices)"
_CHOICE = re.compile(rf"(?<![a-z0-9_.-])({_LABEL})\s*/\s*(?={_LABEL}(?![a-z0-9_.-]))", re.I)
_COLLECTION = re.compile(
    r"(?:生成|编写|写|创建|制作)[^，。；！？]{0,50}(?:(?:日频|日线|分钟线|分钟级)?采集[^，。；！？]{0,12}(?:脚本|代码)|"
    r"(?:日线|分钟线|日频|分钟级)脚本)|"
    r"新建[^，。；！？]{0,48}来源[^。；！？]{0,40}(?:读取|采集|取本地)|"
    r"\b(?:create|write|generate|build)\b[^.!?]{0,60}\b(?:collection|collect)\s+script\b|"
    r"new\s+data\s+source.*(?:fetch|collect)",
    re.I,
)
_NO_EXECUTION = re.compile(
    r"(?:不要|请勿|不必|无需|禁止|不得)\s*(?:执行|运行|联网|自动(?:执行|运行))|"
    r"\b(?:do not|don't|never|without)\s+(?:execute|run|connect)\b", re.I,
)
_NEGATIVE_COLLECTION = re.compile(
    r"(?:不要|请勿|不必|无需|禁止|不想|不需要)\s*(?:再|帮我)?\s*(?:生成|编写|写|创建|制作|新建|采集|抓取)|"
    r"\b(?:do not|don't|never|without|not want to)\s+(?:create|write|generate|build|collect)\b",
    re.I,
)
_CONSULTATION = re.compile(
    r"只想了解|^(?:请问|我想知道)|(?:怎么|怎样)(?:生成|编写|写|创建|用|使用)|"
    r"(?:解释|介绍|讲解|说明)\s*如何|"
    r"^(?:请)?(?:帮我)?(?:解释|介绍|讲解|说明)|如何(?:生成|编写|写|创建|用|使用)|"
    r"^(?:(?:please|can you|could you)\s+)*(?:explain|describe|tell me|show me)\b|"
    r"^(?:can|could|should|may) I\b|"
    r"\bhow (?:to|(?:do|can|could|should|would) I|I (?:can|could|should|would))"
    r"\s+(?:create|write|generate|build|collect|use)\b",
    re.I,
)
_CLAUSE = re.compile(
    r"[，,；;。！？!?]|(?<![\w.])(?:but|instead)\s+|\band\s+(?=not\s+using\b)", re.I,
)
_SOURCE_EXCLUSION = re.compile(
    r"^(?:我\s*)?(?:请)?(?:不要|请勿|别|不想|不需要|无需|不必|禁止|避免|不)"
    r"\s*(?:再\s*)?(?:使用|用|采用)|"
    r"^(?:(?:I|please)\s+)?(?:(?:do not|don't|never)\s+(?:want to\s+)?use|"
    r"(?:not|without)\s+using)\b",
    re.I,
)
_DENIED = re.compile(r"未经授权|未获授权|并未授权|没有授权|不授权|\b(?:not authorized|unauthori[sz]ed)\b", re.I)
_CUSTOM_COLLECTION = re.compile(r"自定义|自行编写|\b(?:custom|bespoke)\b", re.I)
_COMPACT_YFINANCE = re.compile(r"\s*[A-Za-z][A-Za-z0-9.\-]*\s*[·•]\s*yfinance\s*[·•]\s*", re.I)
_SOURCE_COLLECTION = re.compile(
    r"采集[^，。；！？]{0,48}(?:行情|交易日|数据)|"
    r"^(?:please\s+)?collect\s+[^.!?]{0,80}\b(?:prices|quotes|bars|data)\b", re.I,
)
_PROVIDER_CHOICE = re.compile(
    r'\s*(?:或(?:者)?|二选一|和|以及|\b(?:or|and)\b)\s*(?:["“「]|[A-Za-z][A-Za-z0-9_.-]*|[\u4e00-\u9fff]{2,})', re.I,
)
_PROVIDER_LABEL = (
    r'(?:["“「](?P<quoted>[^"”」]{1,80})["”」]|'
    r'(?P<plain>[A-Za-z][A-Za-z0-9_.-]{0,63}|[\u4e00-\u9fff]{2,32}?))'
)
_WRITE_CHOICE = re.compile(r"(生成|编写)\s*/\s*(写|编写)(?=\s*采集)")
_SOURCE_NAME = (
    rf"(?:我(?:所)?(?:指定|选|提供)的\s*|my\s+(?:chosen|selected|specified)\s+)?"
    rf"(?!本地|第三方|行情|数据源|脚本|代码|我|(?:a|an|the|data|collection)\b)"
    rf"{_PROVIDER_LABEL}"
)
_PROVIDER = re.compile(
    rf"(?:使用|用|从|指定的|新建(?!来源|数据源)|(?:数据源|\bdata source)\s*[:：]\s*|\b(?:from|using|use)\s+(?:the\s+)?)\s*"
    rf"{_SOURCE_NAME}(?=\s*(?:提供|的|本地|来源|生成|写|编写|读取|使用|采集|抓取|拉取|为|取)|"
    rf"\s+(?:API|CSV|JSON|feed|to|for|and|or)\b|\s*(?:或|[,，。；;.!?]|$))",
    re.I,
)
_DATA_PROVIDER = re.compile(rf"(?:采集|抓取)\s*{_SOURCE_NAME}\s*(?=提供|的)", re.I)
_BARE_TICKER = re.compile(r"[A-Z][A-Z0-9-]{0,14}")
_FOR_PROVIDER = re.compile(
    rf"(?:为|\bfor\s+(?:the\s+)?)\s*{_SOURCE_NAME}"
    rf"(?=\s*(?:生成|写|编写|创建)(?!\s*[0-9])|\s+(?:API|CSV|JSON|feed|or)\b|\s*(?:[,，。；;.!?]|$))",
    re.I,
)
_SCHEMA_FIELDS = re.compile(
    r"(?P<context>(?:CSV|JSON(?:\s*数组)?|字段|键|columns?|fields?|keys?)(?:\s+|[，,]\s*))"
    r"(?P<fields>[A-Za-z_]\w*(?:/[A-Za-z_]\w*){2,})(?=\s|[，。；、,]|$)",
    re.I,
)
_HARD_REJECT = re.compile(
    r"[\\/`]|\.\.|https?:|其他项目|别的项目|命令|执行|SQL|\bpython\b|覆盖|删除|清空|不要合成|盘中",
    re.I,
)


def collector_text_for_scan(text: str) -> str:
    """Normalize schema field lists and equivalent write verbs for privacy checks."""
    text = _WRITE_CHOICE.sub(r"\1或\2", text)
    return _SCHEMA_FIELDS.sub(lambda match: match["context"] + match["fields"].replace("/", " "), text)


_HEADER_EXAMPLE = re.compile(
    r"(?P<label>字段|列名|开收价|开收盘价|表头|columns?|fields?)"
    r"(?P<separator>为|是|[:：])?\s*(?P<names>[A-Za-z_]\w*(?:/[A-Za-z_]\w*)+)"
    r"(?=\s|[，。；、？,?]|$)", re.ASCII | re.I,
)
_PUBLIC_COLUMNS = frozenset(
    "code day o h l c v sid date symbol open high low close volume bar_end execution_open "
    "open_at available_at open_available_at split_ratio".split()
)


def plain_headers(question: str, message: str) -> str:
    """Accept only contiguous public field names already declared as a group in this turn."""
    groups = ["/" + m["fields"] + "/" for m in _SCHEMA_FIELDS.finditer(message)]

    def render(match: re.Match) -> str:
        names = match["names"]
        if (set(names.lower().split("/")) <= _PUBLIC_COLUMNS
                and any("/" + names + "/" in group for group in groups)):
            return match[0].replace("/", "、")
        return match[0]

    return _HEADER_EXAMPLE.sub(render, question)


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
        if self.kind == "controlled":
            return ('Return an outer object with only the "source" key. The inner source object has exactly five fields: '
                    'provider, symbol, days, unit and interval. Use this exact wrapped object: '
                    + json.dumps({"source": self.fields})
                    + '. Return no code, and do not access a market. Ask a question if clarification is needed.')
        if self.kind == "yfinance":
            return ('This is a source definition only. Never access a market. Return exactly this source '
                    'object, without any script or additional fields: ' + json.dumps({"source": self.fields}))
        if self.kind == "collector":
            return (''
                    'Return exactly {"kind":"collector","spec":{...},"code":"..."} for one protocol v1 '
                    'collector using the factorlab-data collector reference and the user language. '
                    'Parse INTEGER from raw text via int or exact finite integral Decimal; enforce int64. Reject missing, fractional or out-of-range values; never pass through binary float, truncate or round. Keep leading-zero identifiers as TEXT. '
                    'For one security with one daily row and explicit latest N distinct valid trading days, set expected_rows=N: '
                    'return exactly N filtered, validated, conflict-rejected, date-sorted rows or fail without fabrication or padding; '
                    'match explicit full date sets; use null only when counts truly vary, validating coverage in code; '
                    "No source/ID presets. Allow multiple targets, mixed inputs and non-market sources. Bind and preview requested source, objects/securities, files, frequency, range, filters and units. From mixed input select only authorized targets; recheck output scope and sufficiency. Accept in-scope, sufficient results. Authorized targets may share output, including custom IDs. For non-market sources apply the same rules to native identifiers such as sites and orders. Select dynamically only within explicitly authorized scope. Reject overrides from env, sole input, default files/values, sample targets or provider defaults. Fail on insufficient matches or conflicts; preserve old results. Wrong targets fail even at full count; preserve old results. Never guess or pad. Read credentials only from approved env vars, never for target selection. No platform inference from descriptions. "
                    'Preserve the requested provider and collection parameters: ' + json.dumps(self.fields, ensure_ascii=False))
        return ('Plan only this synthetic change. SYN weekdays in UTC, session times, prices and volumes use local defaults. '
                'Do not ask for rows, holidays or reconfirmation. Preserve explicit identifiers in order. '
                'Use the following explicitly requested recipe '
                'parameters exactly, without inventing dates or other settings: ' + json.dumps(self.fields))


def is_compact_yfinance(message: str) -> bool:
    return _COMPACT_YFINANCE.match(message) is not None


def _without_source_exclusions(text: str) -> str:
    clauses = _CLAUSE.split(text)
    positive = [clause for clause in clauses if not _SOURCE_EXCLUSION.match(clause.strip())]
    return text if len(positive) == len(clauses) else "，".join(positive)


def _non_daily_frequencies(text: str) -> set[str]:
    intervals = set()
    for match in _UNSUPPORTED.finditer(text):
        interval = "".join(match[0].lower().split())
        if interval.endswith("min"):
            interval = interval.removesuffix("min") + "m"
        intervals.add(_FREQUENCY_ALIASES.get(interval, interval))
    return intervals


def intent(message: str, previous: dict) -> Intent:
    """Only unmistakable requests may yield prices or a provider definition."""
    text = message.strip()
    unknown = Intent("clarify", {}, _QUESTION)
    if _DENIED.search(text):
        return unknown
    if _CONSULTATION.search(text) or _NEGATIVE_COLLECTION.search(_NO_EXECUTION.sub("", text)):
        return unknown
    text = _without_source_exclusions(text)
    synthetic = _SYNTHETIC.search(text)
    labels = {}
    matches = [*_PROVIDER.finditer(text), *_DATA_PROVIDER.finditer(text)]
    for match in matches or _FOR_PROVIDER.finditer(text):
        label = (match["quoted"] or match["plain"].rstrip(".")).strip()
        # A bare ticker after “for” or “为” does not identify a data provider.
        if not matches and not match["quoted"] and _BARE_TICKER.fullmatch(label):
            continue
        if _PROVIDER_CHOICE.match(text, match.end()):
            return unknown
        labels.setdefault(label.casefold(), label)
    requested = _COLLECTION.search(text) or (labels and _SOURCE_COLLECTION.search(text))
    scan = _NO_EXECUTION.sub("", text)
    collect = bool(not synthetic and not previous and requested)
    scan = collector_text_for_scan(scan) if collect else text
    if _HARD_REJECT.search(scan):
        return unknown
    mentions_yfinance = re.search(r"(?<![A-Za-z0-9_.-])yfinance(?![A-Za-z0-9_.-])", text, re.I)
    yfinance = mentions_yfinance and (not labels or labels.keys() == {"yfinance"})
    if len(labels) > 1:
        return unknown
    unsupported = bool(_UNSUPPORTED.search(text))
    symbol_text = text
    if yfinance and not synthetic:
        # Use this view only for frequency and ticker parsing, after the original safety checks.
        symbol_text, exclusions = _FREQUENCY_EXCLUSION.subn(" ", text)
        daily = bool(_DAILY.search(symbol_text))
        other = _non_daily_frequencies(symbol_text)
        conflicting = len(other) > 1 or (daily and bool(other))
        missing_choice = exclusions and not (daily or other)
        if conflicting or missing_choice:
            return unknown
        unsupported = bool(other)
    dates = _DAY.findall(text)
    if yfinance and not unsupported and any(not 1 <= int(days) <= 365 for days, _ in dates):
        return unknown
    if collect and yfinance and (unsupported or _CUSTOM_COLLECTION.search(text)):
        return Intent("collector", {"provider": "yfinance"})
    if unsupported and not collect:
        return unknown
    if collect and not yfinance:
        if not labels:
            return unknown
        return Intent("collector", {"provider": next(iter(labels.values()))})
    if not collect and (_EXISTING.search(text) or re.search(r"脚本|实时", text, re.I)):
        return unknown
    starts = _DATE.findall(text)
    if not yfinance:
        converted = numeric_units(text)
        if converted is None:
            return unknown
        text = converted
    delays = _DELAY.findall(text)
    if yfinance:
        if previous or synthetic or len(dates) != 1 or starts or delays:
            return unknown
        days, span = dates[0]
        chinese = re.search(r"[\u4e00-\u9fff]", text)
        symbols = [s.upper() for s in _SYMBOL.findall(symbol_text.strip().rstrip("."))
                   if s.upper() not in _RESERVED and (s.isupper() or chinese)]
        if len(symbols) != 1 or symbols[0].endswith((".", "-")) or not 1 <= int(days) <= 365:
            return unknown
        unit = "sessions" if span.lower().startswith(("交易日", "trading", "session")) else "calendar"
        if collect or is_compact_yfinance(text):
            return Intent("controlled", dict(
                provider="yfinance", symbol=symbols[0], days=int(days), unit=unit, interval="1d",
            ))
        return Intent("yfinance", dict(
            provider="yfinance", symbol=symbols[0], interval="1d", days=int(days), unit=unit,
        ))
    if (not synthetic and not previous) or re.search(r"真实|抓取|拉取|下载|联网|采集|\b(?:fetch|download|real|live)\b", text, re.I):
        return unknown
    dates = _DAY.findall(text) + _SYN_DAYS.findall(text)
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
    if re.search(r"收盘(?:即时可知|时就能看到|即知)", text):
        if delays and int(delays[0]):
            return unknown
        fields["delay_minutes"] = 0
    if delays:
        fields["delay_minutes"] = int(delays[0])
    if dates:
        fields["append_days" if append else "days"] = int(dates[0][0])
    # Exclude numeric clauses before reading enumerations (e.g. "001、002，12 个工作日").
    names = text
    for pattern in (_DATE, _SYN_DAYS, _DAY, _DELAY, _COUNT):
        names = pattern.sub(" ", names)
    lists = [
        match[0] for match in _ID_LIST.finditer(names)
        if "、" in match[0] or re.search(
            r"(?:标的|证券|代码|市场|为|symbols?|tickers?|securities|for)\s*[:：]?\s*$",
            names[:match.start()], re.I,
        )
    ]
    if lists:
        symbols = re.split(r"\s*[,、，]\s*", lists[0])
        if (len(lists) > 1 or len(symbols) > 32 or len(set(symbols)) != len(symbols)
                or (count and len(symbols) != int(count[0]))):
            return unknown
        fields["symbols"] = symbols
    elif count:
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
