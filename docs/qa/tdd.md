# 开发与复核测试证据

在框架根运行，使用锁定的开发环境和合成输入。请先执行 `.venv/bin/python -B tools/tdd.py history`。对照[历史记录](tdd-history.json)的冻结摘要和行为范围。同一缺口沿用原编号、原结论和已有决定。新功能与修复按各自增量验收，不扩大旧决定的范围。新证据仅在对应归档下复核，后续重跑不改变原始失败位置。只有明确的 owner 决定能改变豁免状态。

## Skill 变更的用例范围

凡涉及 Skill 的需求，按 [Skill 变更回归门禁](../../.agents/QA.md#skill-变更回归门禁)记录当前候选、用例、实际入口、Agent 和模型、Skill 版本或摘要、脱敏调用记录、原答和结果。QA 逐项核对真实调用与预期。开发测试记录另行留存。

例如，Studio 新增使用既有数据 Skill 的导入入口，即使 Skill 文件未改，也要在安装版普通项目中通过该入口调用真实 Agent。核对实际加载的 Skill、模型提出的字段映射与最终入库数据。取消确认应核实零调用，另用确认发送的成功场景证明链路可用。仅检查文件摘要、通道可用性或模拟回复不足以放行。

Skill 本身或行为变更时，分别列出受影响 Skill 的全部旧用例和本次新增用例。每次复验都用当前候选的逐项结果核对这两份清单。

例如，若仅修改 `factorlab-models`，用例库中已有 `models-01` 至 `models-04`，本次为新场景增加一题，则五题都要在同一候选上通过。只重跑上次失败的 `models-03` 和新增题不能放行。未受影响的其他 Skill 无需重跑。若修改共享脚本同时影响策略，就并入策略 Skill 的全部新旧用例。

## 按行为取证

先在任务中写下目标、预期结果、合成输入和反例，准备可导入的最小接口。以下示例中，测试文件只有一个名为 `test_failed_install_restores_empty_target` 的用例，其函数体内只有一条目标 assert。名字和行号以实际文件为准。

```sh
.venv/bin/python -B tools/tdd.py begin rollback --test tests/delivery/test_rollback.py --case test_failed_install_restores_empty_target
# 写测试。校验安装失败后用户原有空目录及其父目录保持不变
.venv/bin/python -B tools/tdd.py red rollback
# 核对原始日志和目标行，再写最小实现
.venv/bin/python -B tools/tdd.py green rollback
# 无代码改动时也要复跑并保留记录
.venv/bin/python -B tools/tdd.py refactor rollback
.venv/bin/python -B tools/tdd.py verify rollback
```

- 每个独立行为用独立周期。Python 目标用例有多处断言时，在 begin 用 `--assert-line 42` 预先指定目标 assert 的起始行。参数化用例提供带参数的完整用例名。工具核对 pytest 报出的最终文件、行号、异常类型和测试函数内的断言。前置检查或辅助函数提前失败不能替代目标行为。同一行多断言、同名函数歧义、非 assert 形式的异常测试需要拆成能精确定位的用例。Vitest 按用例名和异常类型核对，应人工确认实际失败位置。
- 选择 `tests/factorlab/{unit,contract,integration}/test_*.py`、`tests/delivery/test_*.py` 或 `frontend/src/` 中的 `*.spec.ts`、`*.test.ts`。每阶段运行整个指定文件，仅运行经审查的本地测试。Red 只允许改变选定测试，须收集到目标用例且退出 1。导入错误、跳过或无关失败均无效。其他同时失败的用例不自动取得目标证据。
- Green 后有源码变化，工具会列出改动文件并要求在 refactor 末尾提供 `--refactor-note "保持行为不变的理由"`。新增条件、可接受输入变化等新行为应先开新周期取得失败证据。评审对照 Green 和 Refactor 原件审查声明，不能靠填写说明证明等价。
- 失败和中断尝试保留在 `var/qa/tdd/<周期>/attempt-*/`。修复环境后只重试未完成步骤。测试、配置或已冻结输入需要调整时，在实现前另开周期，保留原记录。配置或打包元数据本身是修改对象时，用逐阶段全文件清单和原件单独记录，明确配置差异和绑定命令。

## 核对范围

工具按 [TREES、CONFIG 和 SUFFIXES](../../tools/tdd.py) 读取框架、模板、技能、构建脚本、前端和测试源文件，含未跟踪项。额外合成输入在 begin 逐个附加 `--input tests/delivery/fixture.json`。不得绑定真实数据、凭据和私有目录。工具不会发现所有外部依赖。构建产物、环境及其他实际输入需单独绑定。未覆盖的输入应逐阶段保留运行前后清单和副本。

`stage.json` 串联原件、执行时间和结果，`objects/` 按 SHA-256 保存文件，命令、日志和报告分别为 `command.json`、`run.log`、`junit.xml`。当前验收用 `verify` 核对现场，保留输出的最终摘要。后续改动后用 `verify rollback --archived` 对照原摘要检查归档。旧格式无断言行或重构说明时保留缺项。提交评审前还要核对周期间差异、功能断言、最终清单、覆盖率和适用范围内的回归结果。详见[编码规范](../../.agents/CODING.md)和[独立验收标准](../../.agents/QA.md)。工具不代替技术 Review、独立 QA 或 owner 裁定。
