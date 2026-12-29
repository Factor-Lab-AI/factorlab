# FactorLab 共享记忆

按类别维护长期、已核实的项目知识。记忆用于查阅，约束以项目规范和已确认契约为准。

## Confirmed Business Rules

- FactorLab 独立交付通用框架和建仓 Skill。业务仓维护数据生产、因子、模型、策略、回放配置和本地产物。
- 业务项目通过 `factorlab.toml` 显式声明。插件属于受信任本地代码，身份与实际项目路径及版本绑定。

## User Preferences

- 先建独立框架仓和 Skill，暂不改 `stock`。默认禁止 Git 提交和推送；需求开发完成并获得 owner 确认发起 PR 后，由接受 owner 需求的 Bot 通知 `github-manager` 处理提交、推送和 PR；PR 合入后由 `orca配置管理员` 清理临时 worktree 与 Bot 临时会话。
- 凡涉及 Skill 的需求都要通过真实 Agent 调用验收，包括复用已有 Skill 的功能。按 [QA 规范](QA.md#skill-变更回归门禁)核实调用与结果，模拟测试不能替代。

## Engineering Lessons

- 运行和测试以实际项目根为边界。框架安装及业务仓首验须能脱离框架源码目录和相邻仓目录。

## Known Pitfalls

- 新仓没有首个提交时，Git 差异可能漏掉交付文件。评审使用可复核的基线原件、范围清单和逐文件摘要。
- 相同插件名可以出现在不同业务项目。解析和复用须包含项目根与版本，防止跨项目串用。

## Testing Lessons

- 首期用合成日频数据贯通；验收须绑定冻结对象。迁入模块的历史结果和豁免须按原范围查证。

## Environment Notes

- 框架基线为 Python 3.11+、uv 与 hatchling。Studio 的 Vue 构建资源随 wheel 安装。

## Known Limitations

- 真实数据、旧锁、封闭区、实盘和自动外发均未授权。合成验收只覆盖声明的合成场景。

## Decision References

- 已确认的范围见[项目入口](../AGENTS.md)，架构边界见[架构规范](ARCHITECTURE.md)，详细接口见[接口契约](../docs/contract.md)。
