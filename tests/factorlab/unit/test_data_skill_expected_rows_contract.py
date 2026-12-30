import hashlib
import json
from pathlib import Path

from factorlab.six.authoring import inputs, planner, sources
from factorlab.six.authoring.inputs import Files


LIMIT = 32 * 1024
REFERENCE = Path(__file__).resolve().parents[3] / "skills/factorlab-data/references/collector.md"


def test_collector_reference_declares_expected_rows_for_fixed_single_security_window():
    actual = REFERENCE.read_text(encoding="utf-8")
    required = (
        "单证券每日恰一行且明确要求最近 N 个不同有效交易日时，`expected_rows` 必须为 N",
        "脚本按用户定义过滤并校验有效行、按规则处理重复（无规则拒绝冲突键）、按日期排序取足 N，不足失败、不伪造补值",
        "指定完整日期集时核对集合",
        "多证券、多笔、修订、聚合或自然日不硬套 N",
        "仅行数确实不定才 `null`，并校验业务覆盖",
        "不靠平台读描述",
        "未声明行数时不强制 N，保持既有公开约束",
    )
    problems = [phrase for phrase in required if phrase not in actual]
    if "total" in actual:
        problems.append("Unexpected total field")
    assert not problems, problems


def test_collector_reference_pin_matches_file_bytes():
    raw = REFERENCE.read_bytes()
    assert inputs.SKILL_FILES["references/collector.md"] == hashlib.sha256(raw).hexdigest()


def test_collector_emitted_instruction_states_expected_rows_rule():
    actual = sources.Intent("collector", {"provider": "Fixture"}).instruction()
    required = (
        "For one security with one daily row and explicit latest N distinct valid trading days, set expected_rows=N:",
        "return exactly N filtered, validated, conflict-rejected, date-sorted rows or fail without fabrication or padding;",
        "match explicit full date sets; use null only when counts truly vary, validating coverage in code;",
        "No platform inference from descriptions.",
    )
    missing = [phrase for phrase in required if phrase not in actual]
    assert not missing, missing



def _extreme_prompt(message):
    files = Files(csv={}, mapping={}, headers={}, counts={})
    payload = dict(
        message=message, source="auto", mode="new",
        model={"mode": "command", "model": "unit", "effort": "low"}, confirm_calls=True,
    )
    request = sources.intent(message, {})
    try:
        prompt = planner._prompt(payload, inputs.skill(), files, {}, None, request)
    except ValueError as exc:
        return request, None, str(exc)
    return request, prompt, None



def test_collector_prompt_budget_for_real_intent_with_mixed_80_char_provider():
    prefix = "用「" + "星🌟" * 40 + "」写采集脚本"
    message = prefix + "😀" * (2400 - len(prefix))
    request, prompt, error = _extreme_prompt(message)
    parsed = json.loads(prompt) if prompt else {}
    size = len(prompt.encode("utf-8")) if prompt else None
    assert (
        request is not None
        and request.kind == "collector"
        and len(request.fields.get("provider", "")) == 80
        and size is not None
        and size <= LIMIT
        and parsed.get("message") == message
    ), f"error={error} bytes={size}"



def test_collector_prompt_budget_for_worst_case_80_emoji_provider():
    prefix = "用「" + "😀" * 80 + "」写采集脚本"
    message = prefix + "😀" * (2400 - len(prefix))
    request, prompt, error = _extreme_prompt(message)
    parsed = json.loads(prompt) if prompt else {}
    size = len(prompt.encode("utf-8")) if prompt else None
    assert (
        request is not None
        and request.kind == "collector"
        and len(request.fields.get("provider", "")) == 80
        and size is not None
        and size <= LIMIT
        and parsed.get("message") == message
    ), f"error={error} bytes={size}"



def test_collector_binding_rejects_substituted_targets():
    skill = REFERENCE.parents[1].joinpath("SKILL.md").read_text()
    split = skill.split("## 先分流", 1)[1].split("\n## ", 1)[0]
    reference = REFERENCE.read_text()
    instruction = sources.Intent("collector", {}).instruction()
    mixed = ("混合输入仅筛授权目标，复查输出不越界且足量",
             "From mixed input select only authorized targets; recheck output scope and sufficiency")
    valid = ("范围、数量合规即可输出", "Accept in-scope, sufficient results")
    wrong = ("错标即使足量也报错并保留旧结果",
             "Wrong targets fail even at full count; preserve old results")
    multiple = ("授权多目标可同出，自定义标识亦适用",
                "Authorized targets may share output, including custom IDs")
    native = ("非行情按自身的站点、订单等标识执行同一规则",
              "For non-market sources apply the same rules to native identifiers such as sites and orders")
    binding = ("绑定并预览指定来源、对象/证券、文件、频率、范围、过滤和单位",
               "Bind and preview requested source, objects/securities, files, frequency, range, filters and units")
    override = ("拒绝环境变量、唯一输入、默认文件或默认值替换固定对象",
                "Reject overrides from env, sole input, default files/values")
    dynamic = ("仅明确授权才在允许范围动态选择",
               "Select dynamically only within explicitly authorized scope")
    incomplete = ("匹配不足或冲突即失败", "Fail on insufficient matches or conflicts")
    credentials = ("凭据只读获准环境变量，不用于选目标",
                   "Read credentials only from approved env vars, never for target selection")
    scenarios = (
        ("QQQ/XYZ mixed input can yield sufficient QQQ", (mixed, valid), (wrong, incomplete)),
        ("10 XYZ rows cannot masquerade as 10 QQQ rows", (mixed, valid), (wrong,)),
        ("requested multiple targets can share one output", (valid, multiple), (wrong, incomplete)),
        ("LocalPairs A and B can both be returned", (multiple, binding), (wrong,)),
        ("non-market site uses its own site identifier", (native, valid), (wrong, incomplete)),
        ("env, sole input or defaults cannot replace a fixed target",
         (binding, dynamic), (override, incomplete, credentials)),
    )
    documents = (
        ("skill", split, 0),
        ("reference", reference, 0),
        ("instruction", instruction, 1),
    )
    forbidden = (
        ("混合对象、非行情对象或匹配不足均报错",
         "mixed objects, non-market objects or insufficient matches"),
        ("写死证券、提供方", "never hard-code a security or provider"),
    )
    problems = []
    for scenario, allowed, rejected in scenarios:
        for label, text, language in documents:
            for judgment, clauses in (("allow", allowed), ("reject", rejected)):
                for clause in clauses:
                    if clause[language] not in text:
                        problems.append((scenario, label, judgment, clause[language]))
            for clause in forbidden:
                if clause[language] in text:
                    problems.append((scenario, label, "contradiction", clause[language]))
    assert not problems, problems


def test_full_collector_prompt_fits_with_long_messages_and_provider():
    problems = []
    for provider in ("星🌟" * 40, "😀" * 80):
        for fill in ("测", "😀"):
            prefix = f"用「{provider}」写采集脚本"
            message = prefix + fill * (2400 - len(prefix))
            request, prompt, error = _extreme_prompt(message)
            if (error or not prompt or request is None or request.kind != "collector"
                    or request.fields.get("provider") != provider
                    or len(prompt.encode("utf-8")) > LIMIT
                    or json.loads(prompt)["message"] != message):
                problems.append((fill, len(provider), error))
    assert not problems, problems


def _large_collector_files():
    headers = {
        "bars": ("security_id", "session", "available_at", "open", "high", "low",
                 "close", "volume", "currency", "split_ratio", "execution_open",
                 "adjusted_open", "adjusted_close", "source_revision"),
        "sessions": ("session", "open_at", "close_at", "exchange", "timezone"),
        "membership": ("security_id", "universe_id", "effective_from", "effective_until",
                       "available_at", "asset_class", "currency"),
        "reports": ("security_id", "period_end", "available_at", "revenue", "net_income",
                    "total_assets", "total_liabilities", "operating_cash_flow"),
    }
    return Files(csv={}, mapping={"bars": {"security_id": "symbol"}},
                 headers=headers, counts={"bars": 252000, "sessions": 2520,
                                        "membership": 1800, "reports": 16000})


def test_collector_prompt_budget_with_large_metadata():
    files = _large_collector_files()
    problems = []
    for provider in ("星🌟" * 40, "😀" * 80):
        for tail in ("测", "测😀", "😀"):
            prefix = f"用「{provider}」写采集脚本"
            remaining = 2400 - len(prefix)
            message = prefix + (tail * remaining)[:remaining]
            request = sources.intent(message, {})
            payload = dict(message=message, source="auto", mode="new",
                           model=dict(model="unit", effort="low"))
            try:
                prompt = planner._prompt(payload, inputs.skill(), files, {}, None, request)
            except ValueError as exc:
                problems.append((tail, len(provider), str(exc), "bytes unavailable"))
                continue
            parsed = json.loads(prompt)
            size = len(prompt.encode())
            if (request.kind != "collector" or request.fields["provider"] != provider
                    or LIMIT - size < 320 or parsed["message"] != message
                    or parsed["fields"] != {key: list(cols) for key, cols in files.headers.items()}
                    or parsed["counts"] != files.counts):
                problems.append((tail, len(provider), size, LIMIT - size))
    assert not problems, problems


def test_collector_prompt_and_sample_preserve_integer_precision(tmp_path, monkeypatch):
    message = "用「Fixture」写采集脚本"
    request, prompt, error = _extreme_prompt(message)
    sent = json.loads(prompt) if prompt else {}
    reference = sent.get("skill", {}).get("collector", "")
    instruction = sent.get("instruction", "")
    problems = []
    if request is None or request.kind != "collector" or error:
        problems.append(("actual prompt", error))
    if "Parse INTEGER from raw text via int or exact finite integral Decimal; enforce int64. Reject missing, fractional or out-of-range values; never pass through binary float, truncate or round. Keep leading-zero identifiers as TEXT." not in instruction:
        problems.append("emitted instruction lacks lossless conversion")
    if "INTEGER（量、计数、ID 等）从原始字符串直接转 int；十进制先精确解析，须有限且数学上整数，再转 int 并验 int64。" not in reference or "不经二进制浮点、不截断、不舍入。需保留前导零的标识符用 TEXT。" not in reference:
        problems.append("emitted reference lacks lossless conversion")
    if reference != REFERENCE.read_text():
        problems.append("standalone and emitted references differ")

    section = reference.partition("### INTEGER 无损示例")[2]
    example = section.partition("```python\n")[2].partition("\n```")[0]
    from factorlab.production.collectors import preview_collector

    spec = dict(version=1, title="Synthetic quantities", provider="Local",
                description="Read local synthetic quantities", dependencies=[],
                table="quantities", columns=[
                    {"name": "id", "type": "TEXT"},
                    {"name": "quantity", "type": "INTEGER"},
                    {"name": "adjustment", "type": "INTEGER"},
                ], keys=["id"], time_column=None, expected_rows=None)
    try:
        preview = preview_collector(spec, example)
    except ValueError as exc:
        problems.append(("preview rejected the documented script", str(exc)))
    else:
        namespace = {}
        exec(preview["script"], namespace)
        monkeypatch.chdir(tmp_path)
        source = tmp_path / "quantities.csv"
        collect = namespace["collect"]
        for raw, expected in (
            ("9007199254740992", 2**53),
            ("9007199254740993", 2**53 + 1),
            ("9007199254740993.0", 2**53 + 1),
            (str(2**63 - 1), 2**63 - 1),
            (str(-2**63), -2**63),
        ):
            source.write_text(f"id,quantity,adjustment\n0007,{raw},\n")
            rows = collect()
            if rows != [{"id": "0007", "quantity": expected, "adjustment": None}] or type(rows[0]["quantity"]) is not int:
                problems.append((raw, rows))
        source.write_text("id,quantity,adjustment\n0007,3,9007199254740993.0\n")
        if collect() != [{"id": "0007", "quantity": 3, "adjustment": 2**53 + 1}]:
            problems.append("nonempty optional integer lost precision")
        for raw in ("1.5", str(2**63), str(-2**63 - 1), "NaN", "Infinity", "", None):
            line = "0007" if raw is None else f"0007,{raw},"
            source.write_text(f"id,quantity,adjustment\n{line}\n")
            try:
                collect()
            except ValueError:
                continue
            problems.append(("accepted invalid INTEGER", raw))
    assert not problems, problems


def test_integer_example_retains_source_identity_contract():
    reference = REFERENCE.read_text()
    identity = reference.partition("## 身份计算")[2].partition("## 两条保存路径")[0]
    assert "仅改变标题不改脚本摘要" in identity
