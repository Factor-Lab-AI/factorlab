import json
import re
from pathlib import Path


GUIDE = Path(__file__).resolve().parents[2] / "skills/factorlab-data/references/collect.md"


def test_collect_guide_bounds_single_authorized_web_fetch():
    guide = GUIDE.read_text(encoding="utf-8")
    guide = guide.partition("## 从表格抓取行情")[2].partition("\n## ")[0]
    required = (
        "明确授权的现有",
        "原样使用用户给出的命令、`--config` 和 `--output`",
        "不得先探测、预览访问、额外 HEAD、直接 HTTP 或另跑一次采集",
        "预检、单测和夹具使用本地自建服务或冻结副本",
        "不复用授权目标地址",
        "消费这次下载的结果、快照或回执",
        "不把额外访问混入授权次数",
        "先查原目录中的输出、错误、快照与进程记录",
        "确认未执行前不自动重发",
        "参数、默认值和路径以 Skill 实际脚本为准",
        "遵守用户给定的边界",
        "仅在需要新建或更新抓取配置的变更任务中，将用户指定的地址和表格 ID 写入 `data/web.json`；只诊断时只读复用现有配置，不改写。",
    )
    missing = [phrase for phrase in required if phrase not in guide]
    forbidden = "将用户指定的地址和表格 ID 写入 `data/web.json`。下面"
    problems = missing + ([f"Unexpected: {forbidden}"] if forbidden in guide else [])
    assert not problems, problems


def test_collect_guide_keeps_diagnostic_scope_and_records():
    guide = GUIDE.read_text(encoding="utf-8")
    guide = guide.partition("## 只诊断时")[2].partition("\n## ")[0]
    required = (
        "不改业务文件、不新增测试、不展开无关探索",
        "最小输入，包括已有配置、快照、旧运行编号和证据目录",
        "优先用已允许的 Glob、Read",
        "一次无关命令被拒不能说明所有 Bash 都不可用",
        "不重试被拒指令、不绕过批准、不擅自改成未授权调用",
        "只用已授权的工具、范围和已知路径",
        "确实不能运行时，明确报告阻塞",
        "`error.json` 存原始 stderr",
        "直存原始 stdout、stderr 与退出码到指定文件",
        "只读复用现有配置",
        "只执行获准的最少动作",
        "仅用户指定单次时才限一次 run 或一次 fetch",
        "获准多次显式时钟重试、check 或 verify 时按次数执行，不合并、不省略",
        "失败也由原生程序按原授权直存",
        "禁止手工转录、重建输出、重复抓取或绕过拒绝；缺授权如实报告",
        "不新增业务测试、不改业务文件或配置、不发布",
        "CSV、网页、定时刷新和 collector 均适用",
        "按原编号 verify",
        "并核对旧运行、保留历史",
        "定位不能代替所要求的命令回执",
        "不强制未要求的动作",
        "网页不预探，后续复用该次结果，测试用不同的合成输入",
        "保留输入、既有产物与历史",
        "分别记录失败、未知和未执行",
    )
    missing = [phrase for phrase in required if phrase not in guide]
    if "仅保存原始 stderr" in guide:
        missing.append("Unexpected restriction to stderr only")
    assert not missing, missing


def test_collect_guide_requires_real_extra_candidate_trials():
    guide = GUIDE.read_text(encoding="utf-8")
    guide = guide.partition("## 需要额外候选时")[2].partition("\n## ")[0]
    required = (
        "仅在用户要求或需要对比非默认候选时追加试跑",
        "不强制未要求的额外试跑",
        "实际登记的层级、插件 ID、参数范围与获准输入",
        "真实有差异的非默认值",
        "核对实际注册和参数语法",
        "`acceptance.py publish`",
        "`--trial L2 drift '{\"lookback\":3}'`",
        "单引号包住 JSON 对象",
        "仅为示例",
        "按实际项目注册与允许范围替换",
        "且为非默认值",
        "`summary.json` 的 `extra_trials` 与 `trials` 是数量",
        "`preflight.json` 和 `published.json` 的 `trials` 是用于核对实际传入参数与候选结果的明细",
        "默认结果和流程未受影响",
        "不得只跑默认候选或用试跑次数代替实际参数证据",
    )
    problems = [phrase for phrase in required if phrase not in guide]
    if '{"参数":值}' in guide:
        problems.append("Unexpected placeholder JSON")
    example = re.search(r"--trial L2 drift '([^']+)'", guide)
    if example:
        try:
            if json.loads(example[1]) != {"lookback": 3}:
                problems.append("Unexpected trial parameters")
        except json.JSONDecodeError as exc:
            problems.append(f"Invalid trial JSON: {exc}")
    assert not problems, problems


def test_collect_guide_opens_with_executable_flow_and_final_checks():
    guide = GUIDE.read_text(encoding="utf-8")
    first_section = guide.split("\n## ", 2)[1]
    guide = "## " + first_section
    if not guide.startswith("## 执行流程与结束检查\n"):
        guide = ""
    required = (
        "1. 按用户授权确认入口和最小输入",
        "2. 需要新采集工具时，先在业务仓 `tests/` 写回归并取得有效 Red",
        "只诊断时不新增测试、不改业务文件",
        "3. 网页目标只交给明确授权的现有 `fetch_web.py`",
        "以显式时钟调用 `refresh_once.py`",
        "原始 JSON、stderr 与退出码",
        "4. 变更任务在校验输出与业务覆盖、明确授权并通过隔离预检后，才用 `acceptance.py` 发布并核对回执；需要非默认候选时追加 `--trial` 并核对实际执行。",
        "结束前按任务逐项核对",
        "只诊断：只读复用已有输入和配置，只执行获准的最少动作；按要求留存原始回执并核对原编号，不发布、不改业务文件或配置。",
        "预检或失败：保留原运行指针。",
        "变更发布：仅明确授权并通过预检后才发布；发布成功时核对新的 `current` 对应新运行，旧历史保持。",
        "追加 `--trial` 并核对实际执行",
        "只执行了授权次数与范围",
        "分别记录失败、未知和未执行",
        "输入与既有产物保持原样",
        "状态、行数及覆盖、摘要和发布映射与实际文件及 Studio 读回一致",
    )
    missing = [phrase for phrase in required if phrase not in guide]
    forbidden = (
        "输入、既有产物、历史和运行指针保持原样",
        "4. 校验输出与业务覆盖后，用 `acceptance.py` 做隔离预检、发布并核对回执",
        "结束前逐项核对",
    )
    problems = missing + [f"Unexpected: {phrase}" for phrase in forbidden if phrase in guide]
    assert not problems, problems


def test_skill_diagnostic_covers_all_sources():
    scope = (GUIDE.parents[1] / "SKILL.md").read_text().partition("## 只诊断\n")[2].split("\n## ", 1)[0]
    required = (
        "CSV、网页、定时刷新和 collector 均适用。只读复用已有输入和配置，不新增业务测试、不改业务文件或配置、不发布。按授权执行 check、run、fetch、按原编号 verify。仅用户指定单次时才限一次 run 或一次 fetch；获准多次显式时钟重试、check 或 verify 时按次数执行，不合并、不省略，不强制未要求的动作。定位不能代替所要求的命令回执。失败也由原生程序按原授权直存原始 stdout、stderr 与退出码到指定文件（如 `error.json`、`verify.json`），并核对旧运行、保留历史。禁止手工转录、重建输出、重复抓取或绕过拒绝；缺授权如实报告。网页不预探，后续复用该次结果，测试用不同的合成输入。",
    )
    problems = [phrase for phrase in required if phrase not in scope]
    assert not problems, problems


def test_data_skill_relative_markdown_links_are_reachable():
    forbidden = ["references/daily-csv.md","assets/csv_daily.py","assets/csv_registration.toml","assets/sample_prices.py","assets/registration.toml","../factorlab-studio/references/acceptance.md"]
    problems = []
    for path in (GUIDE, GUIDE.with_name("collector.md"), GUIDE.parents[1] / "SKILL.md"):
        for link in re.findall(r"\]\(([^)]+)\)", path.read_text()):
            target = link.split("#", 1)[0]
            if "://" in target:
                continue
            if (path == GUIDE and target in forbidden) or not (path.parent / target).exists():
                problems.append((path.name, link))
    assert not problems, problems
