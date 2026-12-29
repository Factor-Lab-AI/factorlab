"""Controlled L1 recipe validation and local deterministic rule extraction."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date
import re

from .csv_input import COLUMNS

SOURCES = ("sample", "example", "current", "csv")
ALLOWED_RECIPE_KEYS = frozenset({
    "days", "append_days", "delay_minutes", "symbols", "start", "rename", "rebuild",
})
CANONICAL_COLUMNS = frozenset(
    column for table in COLUMNS.values() for column in table
)
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _invalid(detail: str = "") -> None:
    raise ValueError("PRODUCTION_INPUT_INVALID" + (f": {detail}" if detail else ""))


def _unsupported(detail: str = "") -> None:
    raise ValueError("PRODUCTION_UNSUPPORTED" + (f": {detail}" if detail else ""))


def require_source(source: object) -> str:
    if not isinstance(source, str) or source not in SOURCES:
        _invalid("source")
    return source


def validate_name_version(name: object, version: object) -> tuple[str, str]:
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        _invalid("name")
    if not isinstance(version, str) or not _NAME_RE.fullmatch(version):
        _invalid("version")
    return name, version


def _valid_symbol(value: object) -> bool:
    if not isinstance(value, str) or not value or len(value) > 128:
        return False
    return not any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value)


def validate_recipe(recipe: object, source: str | None = None) -> dict[str, object]:
    """Validate a recipe mapping against the strict source allowlist."""
    if not isinstance(recipe, Mapping):
        _invalid("recipe")
    normalized: dict[str, object] = {}
    for key, value in recipe.items():
        if not isinstance(key, str) or key not in ALLOWED_RECIPE_KEYS:
            _invalid("recipe key")
        if key == "days":
            if type(value) is not int or not 1 <= value <= 3650:
                _invalid("days")
            normalized[key] = value
        elif key == "append_days":
            if type(value) is not int or not 1 <= value <= 365:
                _invalid("append_days")
            normalized[key] = value
        elif key == "delay_minutes":
            if type(value) is not int or not 0 <= value <= 1440:
                _invalid("delay_minutes")
            normalized[key] = value
        elif key == "symbols":
            if not isinstance(value, list) or not 1 <= len(value) <= 32:
                _invalid("symbols")
            if any(not _valid_symbol(symbol) for symbol in value):
                _invalid("symbols")
            if len(set(value)) != len(value):
                _invalid("symbols")
            normalized[key] = sorted(value)
        elif key == "start":
            if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
                _invalid("start")
            try:
                date.fromisoformat(value)
            except ValueError:
                _invalid("start")
            normalized[key] = value
        elif key == "rename":
            if not isinstance(value, Mapping):
                _invalid("rename")
            renamed: dict[str, str] = {}
            for old, new in value.items():
                if not isinstance(old, str) or not old.strip():
                    _invalid("rename")
                if any(ord(ch) < 32 or ord(ch) == 127 for ch in old):
                    _invalid("rename")
                if not isinstance(new, str) or not new or new not in CANONICAL_COLUMNS:
                    _invalid("rename")
                renamed[old] = new
            normalized[key] = renamed
        else:  # rebuild (all other allowlisted keys are handled above)
            if type(value) is not bool:
                _invalid("rebuild")
            normalized[key] = value
    if "days" in normalized and "append_days" in normalized:
        _invalid("contradictory actions")
    if source is not None:
        if "days" in normalized and source not in ("sample", "example"):
            _unsupported("days")
        if "symbols" in normalized and source not in ("sample", "example"):
            _unsupported("symbols")
        if "start" in normalized and source not in ("sample", "example"):
            _unsupported("start")
        if "append_days" in normalized and source != "current":
            _unsupported("append_days")
        if "rename" in normalized and source != "csv":
            _unsupported("rename")
    return normalized


# Bilingual deterministic offline extraction: shipped presets and numeric tweaks only.
_SAFE_PHRASES = (
    re.compile(r"四只\s*虚构证券"),
    re.compile(r"虚构证券"),
    re.compile(r"fictional\s+(?:symbols?|securities?)", re.I),
    re.compile(r"原始开盘价"),
    re.compile(r"开盘成交价"),
    re.compile(r"raw\s+open\s+prices", re.I),
    re.compile(r"open\s+execution\s+prices", re.I),
    re.compile(r"raw\s+execution\s+open", re.I),
    re.compile(r"opening\s+trade\s+price", re.I),
    re.compile(r"opening\s+price", re.I),
)
_UNSUPPORTED_TEXT = re.compile(
    r"(分钟线|小时线|周线|月线|分钟级|小时级|日内|实时|盘中|实盘|"
    r"网页|网站|爬虫|抓取|采集|https?://|网络|联网|"
    r"命令行|代码|执行|因子|训练|策略|回测|模拟盘|下单|选股|预测|涨跌|"
    r"删除|清空|覆盖|改写|注册|插件|路径|密码|密钥|账户|仓位|权重|组合|收益|回报|净值|"
    r"曲线|图表|报表|模型|定时|刷新|"
    r"股票|个股|股价|股票代码|证券代码|上市公司|公司|企业|标的|指数|基金|期货|期权|债券|"
    r"加密|比特币|黄金|原油|商品|外汇|汇率|板块|行业|概念|证券|"
    r"成交量|成交额|成交|价格|报价|开盘价|收盘价|最高价|最低价|成交价|价位|量能|"
    r"复权|拆股|分红|配股|股本|市值|市盈率|估值|财务|财报|营收|利润|亏损|"
    r"加倍|翻倍|换成|替换|重写|篡改|编造|伪造|填充|插值|平滑|随机|"
    r"修改规则|修改脚本|改脚本|写脚本|执行脚本|"
    r"\btick\b|\bintraday\b|minute[- ]?bars?|\bhourly\b|\bweekly\b|\breal[- ]?time\b|"
    r"\blive\b|\burl\b|\bapi\b|\bshell\b|\bterminal\b|\bpython\b|\bsql\b|"
    r"\bfactor\b|\btrain(?:ing)?\b|\bstrategy\b|\bbacktest\b|\bskill\b|\bplugin\b|"
    r"\bpath\b|\btoken\b|\bsecret\b|\bdelete\b|\bremove\b|\bdrop\b|\bclear\b|"
    r"\boverwrite\b|\bmodel\b|\bportfolio\b|\bweights?\b|\breturns?\b|\bchart\b|"
    r"\brefresh\b|\baccount\b|\bstocks?\b|\bequity\b|\bequities\b|\btickers?\b|"
    r"\bcompanies\b|\bcompany\b|\bindices\b|\bindex\b|\betfs?\b|\bfunds?\b|"
    r"\bfutures?\b|\boptions?\b|\bbonds?\b|\bcrypto\b|\bbitcoin\b|\bforex\b|"
    r"\bsectors?\b|\bvolumes?\b|\bprices?\b|\bquotes?\b|\bohlc\b|\bsplit\b|"
    r"\bdividends?\b|\bmodify\b|\bedit\b|\brewrite\b|\bdouble\b|"
    r"\btriple\b|\bscale\b|\bmultiply\b)",
    re.I,
)
_QUANTITY_PATTERNS = (
    re.compile(r"\d+\s*(?:只|支|条|位|家|个?\s*(?:证券|股票|标的|个股))"),
    re.compile(r"[零一二三四五六七八九十百千万两]+\s*(?:只|支)"),
    re.compile(
        r"\b\d+\s+(?:symbols?|securities|stocks?|tickers?|companies|assets?|instruments?)\b",
        re.I,
    ),
    re.compile(
        r"(?:证券|股票|标的|symbols?|securities|stocks?)\s*(?:数量|个数|只数|count|number)",
        re.I,
    ),
)
_SYNTHETIC_HINT = re.compile(
    r"(合成|示例|虚构|模拟|sample|synthetic|fictional|example|demo)", re.I
)
_CSV_HINT = re.compile(r"(csv|三份|表格|表|文件|\btables?\b|\bfiles?\b)", re.I)
_ALLOWED_EN_WORDS = frozenset("""
a adjust after again all an and append artifact artifacts at available availability
b bar bars build business c calendar change check close create csv current d daily data date
day days delay existing example extend fictional field fields file files for four from
generate import including in just keep keeping load logic make manifest market membership min
mins minute minutes new of on only original please plus preserve preserving produce
production read recorded rebuild regenerate regenerating re release reuse sample script
session sessions set snapshot sqlite starting start synthetic table tables the these this
three to together trading unchanged update use utc version while
""".split())
_ALLOWED_ZH_PHRASES = (
    "基于", "一份", "三份", "交易日历", "个交易日", "可知时间", "调整为", "调整到",
    "调整至", "收盘后", "收盘时", "设置为", "重新生成", "重新构建", "重新产出",
    "重新发布", "生产逻辑", "发布清单", "原版本", "交易日", "起始日期", "开始日期",
    "使用", "读取", "解析", "新建", "创建", "制作", "生成", "导入", "核对", "日历",
    "成分", "行情", "字段", "保留", "生产", "脚本", "数据", "快照", "包含", "记录",
    "同步", "更新", "追加", "增加", "延长", "再加", "补充", "多加", "补齐", "新增",
    "扩充", "原有", "沿用", "当前", "现有", "版本", "逻辑", "重建", "构建", "重新",
    "产物", "发布", "清单", "全部", "所有", "直接", "帮我", "麻烦", "起始", "开始",
    "日期", "保持", "不变", "合成", "示例", "虚构", "模拟", "日线", "日频", "时间",
    "可知", "可用", "才可知", "后才可知", "才可用", "后才可用", "之后", "方可",
    "延迟", "推迟", "分钟", "收盘", "调整", "改为", "改成", "更换", "更改",
    "修改", "设为", "设置", "调成", "调为", "为", "把", "将", "对", "用", "这", "的",
    "和", "与", "并", "以及", "按", "从", "自", "起", "原", "只", "个", "天", "日",
    "请", "都",
)
_ALLOWED_ZH_RE = re.compile(
    "|".join(re.escape(item) for item in sorted(set(_ALLOWED_ZH_PHRASES),
                                               key=len, reverse=True))
)
_APPEND_CN = re.compile(
    r"(?:追加|增加|延长|再加|补充|多加|补齐|新增|扩充)\s*(\d+)\s*个?\s*"
    r"(?:交易|工作)?\s*(?:日|天)"
)
_APPEND_EN = re.compile(
    r"\b(?:append|add|extend(?:\s+by)?|plus)\s+(\d+)\s+(?:more\s+)?"
    r"(?:trading\s+|business\s+|sample\s+)?(?:days?|sessions?)\b",
    re.I,
)
_DAYS_CN = re.compile(r"(\d+)\s*个?\s*(?:交易|工作)?(?:日|天)(?!线)")
_DAYS_EN = re.compile(
    r"\b(\d+)\s+(?:trading\s+|business\s+|sample\s+|total\s+)?(?:days?|sessions?)\b",
    re.I,
)
_DELAY_CN = re.compile(r"(\d+)\s*分钟")
_DELAY_EN = re.compile(r"\b(\d+)\s*(?:minutes?|mins?)\b", re.I)
_DELAY_CONTEXT = re.compile(
    r"(收盘|延迟|推迟|可知|可用|close|delay|delayed|available|known|after)",
    re.I,
)
_ZERO_DELAY = re.compile(
    r"(收盘时(?:立即)?可知|收盘即可知|取消延迟|无延迟|不延迟|立即可知|"
    r"\bno\s+delay\b|\bwithout\s+delay\b|\bzero\s+delay\b)",
    re.I,
)
_START_PATTERNS = (
    re.compile(r"(?:起始日期|开始日期|起始|起日)\s*(?:为|是|设为|=|:|：)?\s*(\d{4}-\d{2}-\d{2})"),
    re.compile(r"(?:从|自)\s*(\d{4}-\d{2}-\d{2})\s*(?:开始|起)"),
    re.compile(
        r"\b(?:start(?:ing)?(?:\s+date)?|from)\s*"
        r"(?:on\s+|date\s+|is\s+|[:=]\s*)?\s*(\d{4}-\d{2}-\d{2})\b",
        re.I,
    ),
)
_ANY_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_REBUILD = re.compile(
    r"(重新生成|重新构建|重建|重新产出|重新发布|\brebuild\b|"
    r"\bregenerat(?:e|ing)?\b|\bre-?generate\b|\bbuild\s+again\b)",
    re.I,
)
_GEN_INTENT = re.compile(
    r"(生成|创建|制作|新建|导入|使用|读取|解析|\bgenerate\b|\bcreate\b|\bmake\b|"
    r"\bbuild\b|\bproduce\b|\bimport\b|\bload\b|\bread\b|\buse\b)",
    re.I,
)
_DATA_HINT = re.compile(
    r"(合成|示例|日线|日频|csv|\bdaily\b|\bsample\b|\bsynthetic\b|\bbars?\b|行情)",
    re.I,
)


def _overlaps(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    return any(span[0] < end and span[1] > start for start, end in spans)


def _sanitize_for_scope(text: str) -> str:
    cleaned = text
    for pattern in _SAFE_PHRASES:
        cleaned = pattern.sub(lambda match: " " * len(match.group(0)), cleaned)
    return cleaned


def _positive_residual(text: str, spans: list[tuple[int, int]]) -> bool:
    chars = list(text)
    for start, end in spans:
        chars[start:end] = [" "] * (end - start)
    residual = "".join(chars)

    def keep_english(match: re.Match[str]) -> str:
        return " " if match.group(0).lower() in _ALLOWED_EN_WORDS else match.group(0)

    residual = re.sub(r"[A-Za-z]+", keep_english, residual)
    residual = _ALLOWED_ZH_RE.sub(" ", residual)
    residual = re.sub(r"[\s,，。.!！?？:：;；、+&()（）\-/_\"'“”‘’]+", "", residual)
    return residual == ""


def _parse_start(text: str) -> tuple[str | None, list[tuple[int, int]]]:
    dates: list[str] = []
    spans: list[tuple[int, int]] = []
    for pattern in _START_PATTERNS:
        for match in pattern.finditer(text):
            dates.append(match.group(1))
            spans.append((match.start(), match.end()))
    if dates:
        distinct = sorted(set(dates))
        if len(distinct) > 1:
            _unsupported("start")
        value = distinct[0]
        try:
            date.fromisoformat(value)
        except ValueError:
            _invalid("start")
        return value, spans
    if _ANY_DATE.search(text):
        _unsupported("date")
    return None, []


def offline_recipe(message: str, source: str) -> dict:
    """Extract a deterministic local recipe for shipped presets and numeric tweaks."""
    source = require_source(source)
    if not isinstance(message, str):
        _invalid("message")
    text = message.strip()
    if not text or len(text) > 2400:
        _invalid("message")
    clean = _sanitize_for_scope(text)
    if (_UNSUPPORTED_TEXT.search(clean)
            or any(pattern.search(clean) for pattern in _QUANTITY_PATTERNS)):
        _unsupported("scope")

    append_matches = list(_APPEND_CN.finditer(text)) + list(_APPEND_EN.finditer(text))
    append_spans = [(match.start(), match.end()) for match in append_matches]
    append_values = sorted({int(match.group(1)) for match in append_matches})
    if append_values:
        if source != "current":
            _unsupported("append_days")
        if len(append_values) > 1:
            _unsupported("append_days")
        if not 1 <= append_values[0] <= 365:
            _unsupported("append_days")

    day_matches = [
        match for pattern in (_DAYS_CN, _DAYS_EN) for match in pattern.finditer(text)
        if not _overlaps((match.start(), match.end()), append_spans)
    ]
    day_spans = [(match.start(), match.end()) for match in day_matches]
    day_values = sorted({int(match.group(1)) for match in day_matches})
    if day_values:
        if source not in ("sample", "example"):
            _unsupported("days")
        if len(day_values) > 1:
            _unsupported("days")
        if not 1 <= day_values[0] <= 3650:
            _unsupported("days")

    delay_matches = list(_DELAY_CN.finditer(text)) + list(_DELAY_EN.finditer(text))
    delay_spans = [(match.start(), match.end()) for match in delay_matches]
    zero_matches = list(_ZERO_DELAY.finditer(text))
    zero_spans = [(match.start(), match.end()) for match in zero_matches]
    delay_minutes = None
    if delay_matches:
        if not _DELAY_CONTEXT.search(text):
            _unsupported("delay_minutes")
        delay_values = sorted({int(match.group(1)) for match in delay_matches})
        if len(delay_values) > 1:
            _unsupported("delay_minutes")
        delay_minutes = delay_values[0]
        if delay_minutes > 1440:
            _unsupported("delay_minutes")
        if delay_minutes > 0 and zero_matches:
            _unsupported("delay_minutes")
    elif zero_matches:
        delay_minutes = 0

    start_date, start_spans = _parse_start(text)
    if start_date is not None and source not in ("sample", "example"):
        _unsupported("start")
    if not _positive_residual(
        clean, [*append_spans, *day_spans, *delay_spans, *zero_spans, *start_spans]
    ):
        _unsupported("intent")

    rebuild = bool(_REBUILD.search(text))
    recipe: dict[str, object] = {}
    if day_values:
        recipe["days"] = day_values[0]
    if append_values:
        recipe["append_days"] = append_values[0]
    if delay_minutes is not None:
        recipe["delay_minutes"] = delay_minutes
    if start_date is not None:
        recipe["start"] = start_date
    if not recipe:
        if rebuild:
            recipe["rebuild"] = True
        elif source == "sample":
            if (_GEN_INTENT.search(text) and _DATA_HINT.search(text)
                    and _SYNTHETIC_HINT.search(text)):
                recipe["days"] = 60
            else:
                _unsupported("intent")
        elif source == "example":
            if (_GEN_INTENT.search(text) and _DATA_HINT.search(text)
                    and (_SYNTHETIC_HINT.search(text) or _CSV_HINT.search(text))):
                recipe["days"] = 60
            else:
                _unsupported("intent")
        elif source == "csv":
            if (_GEN_INTENT.search(text) and _DATA_HINT.search(text)
                    and _CSV_HINT.search(text)):
                recipe = {}
            else:
                _unsupported("intent")
        else:
            _unsupported("intent")
    return validate_recipe(recipe, source)
