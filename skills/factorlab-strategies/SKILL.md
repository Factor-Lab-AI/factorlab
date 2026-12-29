---
name: factorlab-strategies
description: 在 FactorLab 业务仓编写选股、排序和目标权重 Rule，注册 Studio 可调参数，跟踪证券信号、获选规则、决策与真实模拟成交。
---

# L4 策略

**只读排查从第一步按名读取。** 直接用 Read 打开 `AGENTS.md`、`factorlab.toml`、`configs/research.toml`、`configs/replay.toml` 和获准的输入。不要在业务根执行 `find`、`tree` 或递归搜索，禁止列出 `artifacts/state` 和私有运行目录。需要核实文件名用下方 `inputs` 命令。

## 只查成分退出、卖出时点和余仓

在业务根用配套的 [diagnose.py](../factorlab-studio/scripts/diagnose.py) 取当前版本的决策和清仓证据。下面以三份 CSV 和证券 B 为例，替换为用户的证券文本和实际输入。将 `SKILLS` 设为整套 Skill 的父目录。遇到多次退出，追加 `--excluded-at` 指定带时区的首次排除收盘。

```sh
SKILLS=../skills
.venv/bin/python -I -B "$SKILLS/factorlab-studio/scripts/diagnose.py" . inputs \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv
.venv/bin/python -I -B "$SKILLS/factorlab-studio/scripts/diagnose.py" . exit --sid B \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv
```

工具会执行精确 `verify --run`、隔离预检和同版 Studio 复验。在 `var/acceptance/` 读 `exit.json`、`diagnosis.json` 及原始回执。根据 `context.prior_fills`、`splits`、`prior_quantity` 和 `remaining_quantity` 解释卖出量与余仓的关系。区分排除日前后不同决策触发的卖单，再核对 `decision_id` 与 `fill_id`。

**交付时先解释卖出与持仓，再原样引用 `diagnosis.json.delivery_text` 的四行作为验证说明。** 独立列出数据文件和 `exit.json` 位置。不要把四行改写成“各回执逐项一致”。`current.json` 是运行索引。`verify.json` 有成交笔数和正式发布摘要。回放事件数、净值行数与追溯成交数要归到 `published.json`。预检与正式发布的摘要分开说明。不要用发布任务的 `summary.json` 模板替代只读诊断的说明。

只读诊断的首次查询与补充核对都在副本完成。不要打开或复制原仓账户、任务和内部评估，不连接任何原仓 SQLite，也不需要再用 SQL 查价格。证据不足时保留错误，见[只读诊断和失败恢复](../factorlab-studio/docs/diagnostics.md)。

只查业务仓、配套资料、命令帮助和公开 API。不要通过 `inspect.getsource`、反编译或打开安装目录读取框架实现。首次 Red 已记录后，禁止清空、改写或删除 `var/acceptance/`。修正测试后用 `retest`，不要覆盖首次记录。新任务用新的 `--label`。

从业务仓 `factorlab.toml` 和 `configs/research.toml` 确定要用的模型、信号时点、选股个数、并列顺序、单只上限、缺分和退出条件。按用户定义确定少于目标个数时是保留现金还是在剩余标的间分配预算。在 `tests/` 先用一个可以手算的截面固定这些预期。

## 先确定改动方式

只读排查不改文件、不发布。新增或替换规则时，按下列顺序使用同套 `factorlab-studio/scripts/acceptance.py`，将 `ACCEPT` 设为脚本的实际路径。唯一注册只约束启用哪些规则，原有源码仍要保留。

1. 先在原仓 `tests/` 写业务断言，检查原注册与所需 ID、参数或业务数值的实际差异。用 `.venv/bin/python -I -B "$ACCEPT" red . --draft`，外部输入逐份追加 `--input data/文件名`。核对 `red.log` 的目标断言。只有缺脚本或导入失败不算有效 Red。
2. **新代码只写在 `var/acceptance/draft/strategies/<新模块>.py`。** 选择不与原模块重名的新文件。只在草稿的 `factorlab.toml` 变更注册。`strategies/leaders.py` 等旧文件必须在原路径逐字保留。`var/acceptance/originals/factorlab.toml` 即原注册备份。业务测试仍在原仓 `tests/`，其中使用正式相对路径和 `sys.executable`。不要提前把草稿复制回原仓。
3. 从原仓根执行本页的 `publish .` 命令，携带相同输入和所需候选。工具自动使用草稿，先在副本预检和运行完整单测，全部通过才写入业务代码、更新注册并正式发布。需要调试时先用 `retest .`。绝不手改 `artifacts/current.json`、删除运行目录或在原仓执行模板单测。
4. 用户明确要求原地修改现有模块时，保留原件，按授权范围使用不带 `--draft` 的 `red .` 流程。不可将“换模型”或“换规则”自行解释为允许覆盖。详见[草稿与失败恢复](../factorlab-studio/references/acceptance.md)。

## 验收与交付

**向用户交付时**，发布成功后直接引用 `summary.json` 中的 `delivery_text` 四行对账说明，再补充本层改动、测试和业务结果。若只做检查或诊断，只写已经执行的步骤。`check.json` 只含项目、`project_sha256` 与插件注册。不要把不同命令的结果概括成全部输出相同。

**发布前后都不要在原仓运行整套 unittest 或 pytest。** `publish` 已在副本用业务解释器执行 `-I -B -m unittest discover -s tests`，`green.log`、`test_result` 和对应尝试的 `commands.json` 是实际证据。需要补测时使用 `.venv/bin/python -I -B "$ACCEPT" retest .`，追加与发布相同的 `--input`。切勿在原仓直接调用会执行 `run` 的模板单测。

用户指定 `.venv/bin/factorlab` 命令行入口时，按授权在同一个业务仓另存每条命令的原始输出。比较时只配对同一命令、同一运行和同一发布。不同副本即使运行编号相同，`releases` 也可能不同。

所有交付证据，包括用户另取名的 JSON，统一写进 `var/acceptance/`。临时文件放在这里或进程专属 `TMPDIR`，禁写全局 `/tmp`。只读排查按要求复现和核验，保留原文件、发布指针及账户。

`publish` 一次完成隔离预检、回归、正式发布与复验，并保留测试原件和原始输出。保留首次真实失败，不要撤走实现后重演。自定义校验或额外拒绝分支要用单测直接触发，核对返回值或错误码。没有实测覆盖率时不要报百分比。

## 编写规则

1. 把 [top_scores.py](assets/top_scores.py) 作为起点，写入草稿的 `strategies/<module>.py`。发布后工具将新模块安装到业务仓同名路径。用无参 `build()` 返回 `factorlab.api.Rule(name, version, decide, params)`。按[注册片段](assets/registration.toml)合并 `[[strategies]]`，保留原项目身份。ID 要与规则名相同，模块名去掉扩展名。ID 和模块名以英文字母开头，后续只能用字母、数字或下划线，总长至多 64。
2. 业务仓的 `signal` 必须指向已注册的证券模型，例如 `model:return_score`。该键在研究配置中定义，所有在册规则共用。策略收到的 `visible` 是同一决策时点、成员过滤后的 `[{"sid": "A", "value": 0.12}, ...]`。执行价格、持仓成本、未来盈亏和上一轮账户状态均由框架管理。若用户要求依赖这些字段，先核对能否用现有端口表达。
3. `decide(visible, params)` 只返回本次完整目标组合 `{sid: weight}`。目标只能引用可见证券，权重为有限非负实数且总和 ≤ 1。遗漏原持仓意味着目标为 0。返回 `{}` 表示可执行时清仓。用显式次级键解决并列。规则处理当前截面，跨折状态与重启恢复交给框架。
4. `Rule.params` 控制完整运行。开放给 Studio 的参数写入 `search`，每组 1–256 个不重复候选，类型与默认值一致且包含默认值。参数名避开 `plugin`、`note`、`constructor`、`prototype`。采用候选时修改默认值并同步规则和注册的版本。

## 手算一组目标

先逐条列出新规则中的条件和拒绝分支，为每条分支写能直接触发它的业务单测。分别断言门槛等于分数、仅一只入选、足额入选、并列、缺分和清仓的返回值。**若实现包含手写参数校验，必须测试该校验的正常与拒绝路径。** 只运行 Studio 的合法候选无法覆盖拒绝路径。

例如，使用 `floor` 并要求非法阈值抛出 `INVALID_FLOOR` 的规则，可将以下函数放入业务测试，在实际测试方法中调用 `assert_floor_guard(self, rule)`。按规则声明调整参数和错误码。若使用数量参数，分别用 0、负值、非整数和布尔值测试对应的保护条件。

~~~python
def assert_floor_guard(test_case, rule):
    visible = [{"sid": "A", "value": 0.3}, {"sid": "B", "value": 0.2}]
    for value in (None, True, "0.1", float("nan"), float("inf"), float("-inf")):
        with test_case.subTest(floor=repr(value)):
            with test_case.assertRaisesRegex(ValueError, "INVALID_FLOOR"):
                rule.decide(visible, {**rule.params, "floor": value})
~~~

示例用总预算 75%，默认选前两名，在实际入选者之间等权。下面的断言可在装有示例的业务仓根用 `.venv/bin/python -I` 执行。

```python
import runpy

rule = runpy.run_path("strategies/top_scores.py")["build"]()
rows = [{"sid": "B", "value": 0.2}, {"sid": "A", "value": 0.2},
        {"sid": "C", "value": None}]
assert rule.decide(rows, rule.params) == {"A": 0.375, "B": 0.375}
assert rule.decide(rows, {"count": 1}) == {"A": 0.75}
assert rule.decide(rows[1:], rule.params) == {"A": 0.75}
assert rule.decide(rows[2:], rule.params) == {}
```

若规则是固定两个仓位、每个 40%、空缺留现金，则单只入选的预期是 40%，应把权重逻辑改为每个入选者分配固定比例。另测移出成分、缺信号后的原持仓处理和总权重超限拒绝。

## 从候选到实际回放

- 先保存用户要求的原配置备份。完整运行会比较所有在册规则，包括建仓示例 `leaders`。用户指定唯一规则时，仅注册这一项，保留原源码。对多候选回放从 S 的 `strategy_version.rule`、`signal` 和 `decision.weights` 核实获选者。
- 按所选规则、实际输入和候选执行 `.venv/bin/python -I -B "$ACCEPT" publish . --strategy top_scores --trial L4 top_scores '{"count":1}'`。有意空仓时追加 `--expect-no-fills`，测试精确断言零成交，并验证全部事件的现金和净值。需要对照其他候选时在副本中执行。
- 诊断超额权重时，在本地测试截面直接调用 `decide`，记录原始目标与权重和，按题意保留不合法的业务稿。成分退出时比对排他上界、首次不在池的信号、当日 S 目标以及下个可执行开盘的订单和成交。应能由 `decision_id` 追到原持仓和实际卖出数量。
- 回答成分退出问题时，先说明卖出量与原持仓的关系。若涉及价格，先用推演 Skill 的 [verify_fill_costs](../factorlab-replay/SKILL.md#分方向复算成交) 复算。卖出乘数为 `1 - slippage_bps / 10000`，2 bp 滑点时应乘 0.9998。买入时才乘 1.0002。只报告已经与成交记录核对的数值。
