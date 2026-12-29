# FactorLab 项目协作入口

FactorLab 提供独立的研究与模拟框架。业务仓由 `skills/factorlab-init` 初始化，业务用户维护数据生产、因子、模型、策略、回放配置和本地产物。首期验收使用合成日频数据。旧 `stock` 仅提供获准的迁入参考，禁止修改该仓、读取真实数据、旧锁及封闭区。实盘和自动外发不在当前授权内。

## 开工前阅读

先读角色 `SOUL.md`，再依次读取本文件、[共享记忆](.agents/MEMORY.md)、[编码规范](.agents/CODING.md)、[QA 规范](.agents/QA.md)、[架构](.agents/ARCHITECTURE.md)，最后读取当前任务、相关子目录规范和 [接口契约](docs/contract.md)。QA 独立维护其规范，协调方维护本次接口契约。恢复长任务及集成、验收前重查共享上下文。具体接口以经确认的契约为准。

## 技术栈与目录

框架使用 Python 3.11+、uv 和 hatchling，交付 `factorlab-framework` wheel，其中包含 Studio 的 Vue 静态资源。框架 Python 包承载 CLI 与 L1–L6 的公共契约和运行机制。相关目录以交付清单为准。

| 路径 | 职责 |
| --- | --- |
| `skills/factorlab-init/` | 业务仓初始化入口及模板 |
| `demo/` | 主工程内置合成演示项目，包含业务源码、配置与回归 |
| `scripts/build.py`、`scripts/demo.py` | 候选安装验证、发布与本机演示启动 |
| `docs/` | 公开接口与使用契约 |
| `tests/` | 框架、打包、模板和跨层回归 |
| `var/qa/` | 本地 QA 规划和验证证据 |

## 角色与交付

- **角色与 Bot 绑定**：Senior = `bot:senior-engineer`，Middle = `bot:middle-engineer`，Junior = `bot:junior-engineer`，QA = `bot:qa-engineer`，Owner = 用户。若由其他 Bot 承担某角色，必须在本文件显式更新，不得只写抽象角色名。
- **Senior（`bot:senior-engineer`）** 负责架构、公共接口、对自己派发任务的技术 Review 和最终技术验收，维护本文件、编码与架构规范。
- **Middle（`bot:middle-engineer`）** 负责模块交付和对自身所派任务的 Review，将可拆的低风险实现与单测派给 **Junior（`bot:junior-engineer`）**。Junior 负责边界明确的实现或测试，有风险向委派方升级。
- **QA（`bot:qa-engineer`）** 提前审查完整功能的可测性，维护 QA 规范并独立验收，拥有独立质量裁定权。Owner 确认重大或不可逆变更及质量门禁豁免。
- 直接派发给 Middle 的任务按来源确定 Review，不机械转给 Senior：worktree 派发由该 worktree Review；Owner 派发由 Owner Review；Senior 派发由 Senior Review。Bot 任务内由 worker 创建的 worktree 只作为执行环境，只向创建它的任务会话交付，不向其他 Bot 派发任务，避免循环。
- 新任务以 `--chat new` 开独立会话，后续澄清、Review 和复验回原会话。研发委派自上而下，最多两层，禁止同级委派和循环调用。澄清最多两轮，低风险可逆假设须记录，关键分歧交负责人。技术 Review 和 QA 退回各最多三轮，末轮修复后最终验收。

## 变更与验收

- 所有功能迭代凡新增、调整或移除用户交互方式，**必须在同一变更中同步更新帮助文档和使用说明**。任一项未更新或与实际操作不符，技术评审必须退回，**补齐并复核通过前不得合入**。详见[交互变更与文档同步](.agents/CODING.md#交互变更与文档同步)。
- **凡涉及 Skill 的需求，都必须通过实际用户入口调用真实 Agent 验收**，包括仅接入、加载、封装或使用已有 Skill 的功能。即使 `skills/` 没有改动，QA 也须核实当前候选的 Skill 参与记录与实际结果。缺少真实调用或证据不得放行。详见 [Skill 变更回归门禁](.agents/QA.md#skill-变更回归门禁)。
- Skill 本身或行为有变更时，包括只改 Skill 指令或配套文档，QA 在实施前确定受影响的 Skill 和新旧用例。每个受影响 Skill 的全部旧用例及本次新增用例须在同一候选版本上逐题通过。无需为此跑无关 Skill 或全仓测试。
- 每次更新同步验证主工程 [demo](demo/README.md)。从框架根执行 `python3 -I scripts/build.py`（缓存齐备可加 `--offline`）、`python3 -I scripts/demo.py --check` 和 `uv run pytest tests/delivery/test_demo_browser.py`，再覆盖本次实际改动的业务流程。交付记录列明 wheel 摘要、demo 运行 ID 与验证结果。验证失败不得把旧 demo 报成当前版本。演示限定本机合成，禁止借用个人配置、生产数据或真实模型。

- 并行工作隔离目录或负责文件，避免重叠。默认禁止 Git 提交和推送；需求开发完成并获得 owner 确认发起 PR 后，由接受 owner 需求的 Bot（Senior/Middle）通知 `github-manager` 负责提交、推送和创建 PR，PR 合入后由 `orca配置管理员` 清理临时 worktree 与 Bot 临时任务会话。
- 代码走 Red → Green → Refactor。完成条件包括需求与契约满足，TDD、相关测试与回归、构建和适用静态检查有可复核结果，完成技术 Review。需要独立验收的交付须同时取得技术通过及 QA PASS，或在明确批准的范围内取得 QA CONDITIONAL_PASS。未涉及 Skill 的纯文档变更自检。
- QA 规范由 QA 维护，重大质量变更与 Senior 协商。共享记忆由成员提议、Senior 审核，记录长期事实。涉及授权、架构和质量门禁的分歧须显式处理。
