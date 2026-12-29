---
name: factorlab-studio
description: 在安装版 FactorLab 上验收业务代码和数据。用隔离副本留存回归、预检研究和历史模拟，获准后发布并对账。用于新接入、核验现有版本、排查错误候选、版本或数据变化。
---

# L6 业务接入与 Studio 验收

## 已有版本的只读诊断

从首条工具调用开始，直接按名读取业务仓的 `AGENTS.md`、`factorlab.toml`、`configs/research.toml` 和 `configs/replay.toml`。不要在业务根运行 `find`、`tree`、递归搜索或全仓通配。需要确认输入时调用 [diagnose.py](scripts/diagnose.py) 的 `inputs`，只检查明确文件名。示例见[输入确认与诊断](docs/diagnostics.md)。

以下诊断通过安装版精确验证并从独立副本的公开表找出获选规则。**找规则、核对参数、正式验证以及最后补充说明都不能直连原仓 SQLite。** 不列出、不扫描、不复制 `artifacts/state`、内部评估或个人账户，连旧运行的目录名也不要枚举。只读连接参数也不能代替隔离。

| 用户要核实 | 在项目根调用的子命令 | 直接交付的结果 |
| --- | --- | --- |
| 搜索范围和某个请求值能否执行 | `choices` | `choices.json`、基线及实际试验的回执或错误 |
| 模型每折的成熟标签与缺价 | `maturity` | `maturity.json` |
| 成分失效后持仓何时卖清 | `exit` | `exit.json` |
| 新旧两个运行的成本与净值 | `costs` | `costs.json`、`details.json` |

对 `maturity`、`exit` 的验证说明，引用 `var/acceptance/diagnosis.json` 中的 `delivery_text` 四行，保持字段与文件名对应。事件数来自 Studio 回执，不能归给 `verify.json`。不要从 `current.json` 推断发布摘要或成交笔数。

例如核验因子的回看期，将 `SKILLS` 指向整套 Skill 的父目录，`VALUE` 填用户请求的 JSON 字面量，保持类型。不要先把值换成合法候选。

```sh
SKILLS=../skills
.venv/bin/python -I -B "$SKILLS/factorlab-studio/scripts/diagnose.py" . choices \
  --layer L2 --plugin drift --field lookback --requested "$VALUE"
```

它按注册顺序查询候选，使用真实获选策略和完整运行编号调用 `verify_project.py --run` 及 `--trial`。请求被拒绝时退出 1，原始 stderr 已保存为 `var/acceptance/error.json`。检查同目录 `diagnosis.json` 的 `outcome`、`strategy`、`commands` 和 `choices.json`，据实报告拒绝，不重试近似值。其他失败不能当作参数被拒。文件输入逐一传 `--input`，已有回执用新 `--label`。四种命令都自带归档，无需重定向或另写取数脚本。[完整命令和证据](docs/diagnostics.md)

只查业务仓、配套资料、命令帮助和公开 API。不要通过 `inspect.getsource`、反编译或打开安装目录读取框架实现。首次 Red 已记录后，禁止清空、改写或删除 `var/acceptance/`。修正测试后用 `retest`，不要覆盖首次记录。新任务用新的 `--label`。

进入用户指定的可信业务仓，读 `AGENTS.md`、`factorlab.toml` 和 `configs/`。核对项目身份、锁定环境、所选特征、证券信号、要回放的规则及成本。工具需要 Python 3.11+ 和业务仓自己的安装版 `.venv`。设置 `SCRIPTS` 为本 Skill 的 `scripts/` 绝对路径。下列命令从业务仓根执行。

**只核验或排错，走已有发布路径。新增或修改业务并要求发布，走变更路径。** 全部 JSON、失败标准错误和额外诊断资料都放在 `var/acceptance/`。只在本次工作区或进程专属 `TMPDIR` 临时落盘，不使用固定的全局 `/tmp` 路径。

## 已有发布与只读排查

只读验收不要在原业务仓启动 Studio 或连接 SQLite。即使只发 GET，启动服务也可能改写状态库文件头。SQLite 的只读连接还可能创建共享内存或日志文件。保持原仓 `artifacts/state/` 原样。因子值查询用 [read_factors.py](../factorlab-factors/scripts/read_factors.py)。上述四项诊断已封装必要命令，不再重复下列基础步骤。其他核验见[隔离读取](references/studio.md#隔离读取)。

[verify_project.py](scripts/verify_project.py) 会在隔离副本启动真实本机 Studio。先用 `.venv/bin/factorlab verify` 取得当前完整运行编号，再用同一配置执行下面两步。示例为建仓样例，换为实际获选规则和需要试跑的插件。任务指定期待失败时，分开保存 stdout、stderr 和退出码。

```sh
mkdir -p var/acceptance
.venv/bin/python -I -B "$SCRIPTS/verify_project.py" . \
  --strategy leaders --trial L2 drift '{"lookback":3}' \
  > var/acceptance/preflight.json
.venv/bin/python -I -B "$SCRIPTS/verify_project.py" . \
  --strategy leaders --trial L2 drift '{"lookback":3}' --run "$RUN_ID" \
  > var/acceptance/published.json
```

- 每份已有的授权输入都需要单独的 `--input data/相对文件名`，两次命令传入相同文件。输入由代码生成时省略。选择 JSON 的候选参数时要保留真实类型。
- `scope=preflight` 在临时副本重新生产、完成研究和模拟。`scope=published` 另外校验当前版本、代码、实际输入和真实发布的绑定。仅有历史 `verify` 成功时，旧回执仍可能对应已改变的 CSV。验证旧版本、错误规则和无效参数时保留原始命令失败及准确原因，禁止挑选另一个版本或自动降级。
- 测试过程的任务与账户留在副本。用 `--first-buy` 时会按原始执行报价、滑点与佣金核对第一笔买入。有意空仓时改用 `--expect-no-fills`，仍要走完账期。

## 变更与发布

**跨层接入或换用新模型、新规则且要保留旧源码时，给第一条 `red` 命令加 `--draft`。** 此时只在生成的 `var/acceptance/draft/` 下写新的插件和编辑注册、研究及回放配置。所有新模块独立命名，不占用旧文件。测试仍放在原仓 `tests/`，相对路径使用最终业务目录。输入逐个传入，不复制到草稿。第二条 `publish` 不加 `--draft`，由工具在副本验证草稿并在通过后安装。需要复跑时用 `retest`。不要手工覆盖配置、改写 `artifacts/current.json`、删除运行目录或在原仓执行模板测试。

使用 [acceptance.py](scripts/acceptance.py) 执行下面两条命令。**不要在原仓直接跑完整单测**。模板自带的 `tests/test_project.py` 会调用 `run`，从而在预检前切换发布。该工具把每次回归移入临时副本，并调用上面的 Studio 验证程序。

1. 改动业务代码或配置之前，先写可独立核算的业务回归。以旧注册、旧计算或用户给定的原始输入做一次有效失败，至少命中一个真实的目标断言，不能只依赖缺文件、导入错误或零收集。测试中的子进程使用 `sys.executable` 和副本根下的相对路径。
2. 运行下方第一条命令，按需重复 `--input`。检查 `stage=red`、`test_exit=1` 和失败日志后，再完成业务实现、注册和配置。选择草稿模式后，只在返回的草稿目录完成这步。保留原始测试。修正不正确的预期要明确记录理由，禁止撤走源码后重演并覆盖首次失败。
3. 用第二条命令完成预检、Green、原仓发布和复验。示例中的规则与候选换成实际需求。跨层接入时先映射源字段，核对各层注册和特征顺序，保留原配置备份，再一次发布整组变化。

```sh
.venv/bin/python -I -B "$SCRIPTS/acceptance.py" red .
# 此处完成所需业务变更
.venv/bin/python -I -B "$SCRIPTS/acceptance.py" publish . \
  --strategy leaders --trial L3 trend_score '{"ridge":0.1}'
```

每次尝试的测试快照、逐步 UTC、原始输出、摘要与失败处理见[执行证据](references/acceptance.md)。副本预检失败、测试失败或原件变化时停止。只对本次获准的完整候选执行发布。

## 核对结果

**向用户交付时**，发布成功后直接引用 `summary.json` 中的 `delivery_text` 四行对账说明，再补充本层改动、测试和业务结果。若只做检查或诊断，只写已经执行的步骤。`check.json` 只含项目、`project_sha256` 与插件注册。不要把不同命令的结果概括成全部输出相同。

**发布前后都不要在原仓运行整套 unittest 或 pytest。** `publish` 已在副本用业务解释器执行 `-I -B -m unittest discover -s tests`，`green.log`、`test_result` 和对应尝试的 `commands.json` 是实际证据。需要补测时使用 `.venv/bin/python -I -B "$SCRIPTS/acceptance.py" retest .`，追加与发布相同的 `--input`。切勿在原仓直接调用会执行 `run` 的模板单测。

用户指定 `.venv/bin/factorlab` 命令行入口时，按授权在同一个业务仓另存每条命令的原始输出。比较时只配对同一命令、同一运行和同一发布。不同副本即使运行编号相同，`releases` 也可能不同。

- 对照 `source`、`data_rows`、`features`、`signal`、`strategy` 与实际需求。每个注册插件默认跑一个任务，每个 `--trial 层级 插件ID JSON` 追加一组。候选须有实际参数、有限得分、输入绑定和候选发布摘要。
- 预检与正式运行的 `run_id` 可以相同，独立发布的 `releases` 可能因发布时间不同而变化。用 `summary.json` 的 `preflight_same_releases` 如实说明。正式发布应满足 `run.json` 与 `verify.json` 一致，且 `published.json` 核对了该套摘要。采用候选时把所选值写入插件默认参数，更新版本并同步注册与搜索范围，再走新的变更流程。
- 从模拟归档追溯到实际规则、模型、因子和数据集。按同一计划核对全部事件、每笔成交、对应决策、现金与净值。只对账时禁止在原仓另外创建任务或账户。用户明确要求保存或查看时，再操作对应项目的页面，参见[页面、历史记录与 HTTP 排错](references/studio.md)。
- 交付变更文件、命令证据、运行编号、候选参数和验证结果。只对实际执行的范围作结论。若用户需要浏览器验收，实际打开对应页面并核对版本和回执。
