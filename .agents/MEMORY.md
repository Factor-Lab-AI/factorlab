# FactorLab 共享记忆

只保留已核实的长期事实，约束以项目规范和已确认的契约为准。

## Confirmed Business Rules

业务仓通过 `factorlab.toml` 显式声明。插件是受信任的本地代码。

## User Preferences

按交付目标集中评审和反馈，直接引用可核对的原始结果。

## Engineering Lessons

框架安装和业务仓首验须能脱离框架源码及相邻仓。

## Known Pitfalls

不同项目可以有同名插件。解析和复用要区分实际项目根与版本。

## Testing Lessons

合成验收只覆盖已验证场景。补测能验证当前行为，不能还原历史 Red。

## Environment Notes

Studio 静态资源随 wheel 安装，运行时无需前端工具链。

## Known Limitations

可信插件以本机用户权限运行，框架不提供恶意代码隔离。

## Decision References

[权限与分工](../AGENTS.md) · [架构](ARCHITECTURE.md) · [接口契约](../docs/contract.md) · [验收标准](QA.md)
