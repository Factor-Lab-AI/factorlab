# 开发与复核测试证据

在框架根使用锁定环境和合成输入。按行为保留原始执行结果，按交付目标集中评审。直接引用已有日志和摘要，无需为每个阶段单独报审或重建档案。

## 按行为取证

先确定预期、反例和目标断言。以下以新增一个安装失败回滚测试为例，文件名和用例名按实际替换。

```sh
.venv/bin/python -B tools/tdd.py begin rollback --test tests/delivery/test_rollback.py --case test_failed_install_restores_empty_target
# 写测试，断言失败后原空目录保持不变
.venv/bin/python -B tools/tdd.py red rollback
# 核对失败位置，再写最小实现
.venv/bin/python -B tools/tdd.py green rollback
# 完成重构后执行。未重构时工具也会执行该测试文件并记录无变化
.venv/bin/python -B tools/tdd.py refactor rollback
.venv/bin/python -B tools/tdd.py verify rollback
```

- 每个独立行为一个周期。工具运行指定的整个本地测试文件，支持 `tests/factorlab/{unit,contract,integration}/test_*.py`、`tests/delivery/test_*.py` 和 `frontend/src/` 下的 `*.spec.ts` 或 `*.test.ts`。仅运行已审查的测试。
- Red 只改指定测试，目标断言须失败且进程退出 1。Python 多断言在 `begin` 用 `--assert-line 42` 指定目标行，参数化用例用带参数的完整名称。断言位置有歧义时拆分测试。Vitest 需人工核对实际失败位置。
- Green 后有源码变化，给 `refactor` 加 `--refactor-note "保持行为不变的理由"`，对照原件核对等价性。新行为另起 Red。失败或中断记录留在 `var/qa/tdd/<周期>/attempt-*/`，环境恢复后只重试未完成步骤。已冻结的测试或输入需调整时，在实现前另开周期。

## 核对范围

[工具](../../tools/tdd.py)按 `TREES`、`CONFIG` 和 `SUFFIXES` 采集原件，含未跟踪文件。额外合成输入可在 `begin` 加 `--input tests/delivery/fixture.json`。工具未覆盖的依赖、产物和环境，或配置本身的改动，按实际影响补充版本、输入摘要与原始命令结果。不得纳入真实数据、凭据或私有目录。

`stage.json` 关联时间、命令、退出码和结果，`objects/` 按 SHA-256 保存原件。保留 `command.json`、`run.log`、`junit.xml` 和 `verify` 的最终摘要。现场已变化时，`verify rollback --archived` 仅核对归档。按[编码规范](../../.agents/CODING.md#tdd-与证据)核对差异和复用条件，按 [QA 规范](../../.agents/QA.md)验收。

仅追溯既有缺口或豁免时用 `.venv/bin/python -B tools/tdd.py history` 查[历史记录](tdd-history.json)。按原编号、摘要和范围核实，只有 Owner 能批准或变更豁免。

## Skill 变更的用例范围

涉及 Skill 时按 [QA 门禁](../../.agents/QA.md#skill-变更回归门禁)核对当前候选的真实 Agent 调用、Skill 参与和实际结果。工程测试记录不能代替真实入口证据。
