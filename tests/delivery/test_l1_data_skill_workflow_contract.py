from pathlib import Path


SKILL = Path(__file__).resolve().parents[2] / 'skills/factorlab-data/SKILL.md'


def test_skill_frontloads_authorized_execution_and_raw_receipts():
    skill = SKILL.read_text()
    scope = skill.split("## 先分流", 1)[0]
    required = (
        "先提取已授权动作、禁止事项和必交原始回执",
        "照常逐项审批",
        "无关命令被拒不代表获准目标不可执行",
        "不重试被拒动作、不绕过权限、不改用未授权调用",
        "Glob、Read",
        "避免 ls、pwd、--help 探针",
        "报告阻塞或失败",
        "不猜错误码、不手写冒充原始输出",
    )
    missing = [phrase for phrase in required if phrase not in scope]
    assert not missing, missing


def test_skill_publish_checks_non_default_trials():
    scope = SKILL.read_text().split("## 发布与对账", 1)[-1]
    required = (
        "发布前按实际登记和允许范围核对并列齐 --trial 的层、插件及合法非默认 JSON 明细",
        "一次获批的 publish",
        '--trial "$TRIAL_LAYER" "$TRIAL_PLUGIN" "$TRIAL_JSON"',
        "preflight.json、published.json 的 trials 明细",
        "summary.json 的 extra_trials",
        "禁止先默认发布再补回执或补跑证据",
        "仅跑默认不能宣称交付完整",
        "未授权不发布、不额外试跑",
    )
    problems = [phrase for phrase in required if phrase not in scope]
    assert not problems, problems


def test_skill_requires_native_receipt_writes():
    scope = SKILL.read_text().split("## 先分流", 1)[0]
    required = (
        "目标已审批、输出目录受控",
        "原生程序直存授权 JSON、stderr 到指定文件",
        "禁止手工转录、重建输出、重复抓取或绕过拒绝",
        "缺授权则如实报告缺口，不伪造回执",
    )
    problems = [phrase for phrase in required if phrase not in scope]
    assert not problems, problems


def test_skill_routes_missing_tools_through_behavior_red_before_execution():
    skill = SKILL.read_text().split("## 先分流", 1)[0]
    guide = SKILL.with_name("references").joinpath("collect.md").read_text()
    guide = guide.partition("## 执行流程与结束检查")[2].partition("结束前按任务逐项核对")[0]
    required = ["用获准的 Glob、Read 核实工具是否已存在，路径或命令清单不证明已安装。","仅已有工具的获准只读或诊断可核配置后直行，原生直存回执、保留旧运行编号；不新增测试或申请不存在的动作。","新增或修改先列前置条件、次数及预期；首改业务测试，走项目 Red 确认行为断言失败，再备脚本、获准依赖和配置。","按指定时钟和顺序逐次执行禁用、未到、到点、重复，或失败、更正、同刻重试；不合并次数、不漏额外试跑。"]
    problems = []
    for name, scope in (("skill", skill), ("guide", guide)):
        positions = [scope.find(clause) for clause in required]
        if -1 in positions or positions != sorted(positions):
            problems.append((name, positions))
        if "工具与路径已明确时直接在授权范围执行" in scope:
            problems.append((name, "path alone authorizes execution"))
    assert not problems, problems


def test_skill_first_publish_includes_requested_non_default_trials():
    skill = SKILL.read_text()
    front = skill.partition("## 先分流")[0]
    publish = skill.partition("## 发布与对账")[2]
    rules, _, example = publish.partition("\n```sh\n")
    command = example.partition("\n```")[0]
    required = (
        "“除默认值外试跑”属于非默认要求",
        "先核实际注册与授权范围，自选合规非默认候选",
        "首次 publish 即带 --trial",
        "明确要求不可省略，无要求不强推，信息不足先澄清",
    )
    problems = [(label, clause) for label, text in (("front", front), ("before example", rules))
                for clause in required if clause not in text]
    if '--trial "$TRIAL_LAYER" "$TRIAL_PLUGIN" "$TRIAL_JSON"' not in command:
        problems.append("First publish example omits trial arguments")
    if '--trial L2 drift' in publish or '"lookback":3' in publish:
        problems.append("Fixed trial parameters in the publish guide")
    assert not problems, problems


def test_workflow_keeps_collector_route_and_checks_prerequisites_before_steps():
    skill = SKILL.read_text()
    guide = SKILL.with_name("references").joinpath("collect.md").read_text()
    flow = guide.partition("## 执行流程与结束检查")[2].partition("结束前按任务逐项核对")[0]
    problems = []
    route = next((line for line in skill.splitlines() if line.startswith("| 新建采集脚本")), "")
    if "(references/collector.md)" not in route or any(word in route for word in ("csv_daily", "[source]", "DailyData")):
        problems.append("missing independent collector route in the selection table")
    if not 0 <= flow.find("路径或命令清单不证明已安装") < flow.find("1. 按用户授权"):
        problems.append("check prerequisites before numbered execution")
    assert not problems, problems


def test_publish_example_requires_task_specific_input_files():
    section = SKILL.read_text().partition("## 发布与对账")[2]
    instructions = section.partition("```sh")[0]
    assert (
        "先按任务补齐全部 --input（含网页配置或时钟等）；三表仅是示例"
        in instructions
        and "按需传合法登记参数" in instructions
    )
