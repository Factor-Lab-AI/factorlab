---
name: factorlab-models
description: 在 FactorLab 业务仓实现单特征或多特征训练、按折冻结和重载模型，核对标签成熟、缺价与训练样本数，配置研究窗口与策略信号，验证 Studio 的 L3 任务。
---

# L3 算法训练

**只读排查从第一条工具调用开始按文件名访问。** 直接用 Read 打开 `AGENTS.md`、`factorlab.toml`、`configs/research.toml` 和 `configs/replay.toml`。不要先盘点业务仓，不要在仓根执行 `find`、`tree`、递归搜索或通配扫描。限制搜索深度、事后过滤输出仍可能枚举私有目录。禁止进入或列出 `artifacts/state`，包括只看旧运行的目录名。

## 只查每折样本、标签成熟或断价

按名读取获准的输入。需要确认文件时，用配套的 [diagnose.py](../factorlab-studio/scripts/diagnose.py) 的 `inputs` 检查明确路径，不写文件。随后用 `maturity` 一次完成精确验证、取数、预检及同版 Studio 复验。下面以三份 CSV 为例，`SKILLS` 指向整套 Skill 的父目录，按实际输入增删 `--input`，多模型加 `--model` 指定证券模型 ID。

```sh
SKILLS=../skills
.venv/bin/python -I -B "$SKILLS/factorlab-studio/scripts/diagnose.py" . inputs \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv
.venv/bin/python -I -B "$SKILLS/factorlab-studio/scripts/diagnose.py" . maturity \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv
```

直接读 `var/acceptance/maturity.json` 和 `var/acceptance/diagnosis.json`。后者的 `context.gap_opens` 给出各证券缺价的计划开盘时间及涉及的折，`context.folds` 给出训练边界和样本总数。报告缺价时使用日期，避免把从零开始的下标当成第几个交易日。只有用户明确需要序号时才根据完整交易日历从 1 计数。按折计数要区分入场、退出和未成熟，不能用断价个数代替标签数。

说明数据来源和计算口径。对账部分直接引用 `diagnosis.json.delivery_text` 的四行，保留每行的文件名和对应数字。工具已执行 `.venv/bin/factorlab verify --run` 和两次 `verify_project.py`，原始回执也在证据目录。不要再查原仓 SQLite、运行原仓 Studio 或改写回执。重载模型的示例不适用于本项查询。见[只读诊断和失败恢复](../factorlab-studio/docs/diagnostics.md)。

只查业务仓、配套资料、命令帮助和公开 API。不要通过 `inspect.getsource`、反编译或打开安装目录读取框架实现。首次 Red 已记录后，禁止清空、改写或删除 `var/acceptance/`。修正测试后用 `retest`，不要覆盖首次记录。新任务用新的 `--label`。

从指定业务仓读取 `factorlab.toml`、`configs/research.toml` 和依赖锁。确认用户选择的输入顺序、标签、预测对象、缺值规则和训练方法。先用小型合成样本固定预期，再按 `factorlab.api` 实现插件。

## 先确定改动方式

只读排查不改文件、不发布。新增或替换模型时，按下列顺序使用同套 `factorlab-studio/scripts/acceptance.py`，将 `ACCEPT` 设为脚本的实际路径。唯一注册只约束启用哪些模型，原有源码仍要保留。

1. 先在原仓 `tests/` 写业务断言，检查原注册与所需 ID、参数或业务数值的实际差异。用 `.venv/bin/python -I -B "$ACCEPT" red . --draft`，外部输入逐份追加 `--input data/文件名`。核对 `red.log` 的目标断言。只有缺脚本或导入失败不算有效 Red。
2. **新代码只写在 `var/acceptance/draft/models/<新模块>.py`。** 选择不与原模块重名的新文件。只在草稿的 `factorlab.toml` 变更注册，在草稿的 `configs/research.toml` 对齐特征顺序和信号。原有 `models/regression.py` 等文件必须在原路径逐字保留。业务测试仍在原仓 `tests/`，其中使用正式相对路径和 `sys.executable`。不要提前把草稿复制回原仓。
3. 从原仓根执行本页的 `publish .` 命令，携带相同输入和所需候选。工具自动使用草稿，先在副本预检和运行完整单测，全部通过才写入业务代码、更新注册并正式发布。需要调试时先用 `retest .`。绝不手改 `artifacts/current.json`、删除运行目录或在原仓执行模板单测。
4. 用户明确要求原地修改现有模块时，保留原件，按授权范围使用不带 `--draft` 的 `red .` 流程。不可将“换模型”或“换规则”自行解释为允许覆盖。详见[草稿与失败恢复](../factorlab-studio/references/acceptance.md)。

## 验收与交付

**向用户交付时**，发布成功后直接引用 `summary.json` 中的 `delivery_text` 四行对账说明，再补充本层改动、测试和业务结果。若只做检查或诊断，只写已经执行的步骤。`check.json` 只含项目、`project_sha256` 与插件注册。不要把不同命令的结果概括成全部输出相同。

**发布前后都不要在原仓运行整套 unittest 或 pytest。** `publish` 已在副本用业务解释器执行 `-I -B -m unittest discover -s tests`，`green.log`、`test_result` 和对应尝试的 `commands.json` 是实际证据。需要补测时使用 `.venv/bin/python -I -B "$ACCEPT" retest .`，追加与发布相同的 `--input`。切勿在原仓直接调用会执行 `run` 的模板单测。

用户指定 `.venv/bin/factorlab` 命令行入口时，按授权在同一个业务仓另存每条命令的原始输出。比较时只配对同一命令、同一运行和同一发布。不同副本即使运行编号相同，`releases` 也可能不同。

所有交付证据，包括用户另取名的 JSON，统一写进 `var/acceptance/`。临时文件放在这里或进程专属 `TMPDIR`，禁写全局 `/tmp`。只读排查按要求复现和核验，保留原文件、发布指针及账户。

`publish` 一次完成隔离预检、回归、正式发布与复验，并保留测试原件和原始输出。保留首次真实失败，不要撤走实现后重演。自定义校验或额外拒绝分支要用单测直接触发，核对返回值或错误码。没有实测覆盖率时不要报百分比。

## 接入训练和信号

1. 把 [return_score.py](assets/return_score.py) 或自定义新模型写到草稿的 `models/`，参考 [registration.toml](assets/registration.toml) 合并草稿中的 `[[models]]`。发布后代码才进入业务仓的同名路径。每个插件文件自包含，`module` 用不带扩展名的文件名。无参 `build()` 返回 `ModelPlugin`，实例的名称与版本分别匹配 `id` 和 `version`。同层 ID 唯一，ID 和模块名用英文字母开头的 1–64 位英文字母、数字或下划线。
2. 选择 [单特征配置](assets/research.toml) 或 [双特征配置](assets/research_multi.toml)。前者依赖 `intraday_return`，后者还依赖 `momentum`。单独接入模型时，按现有业务因子替换这些名称。全部注册模型共用同一组有序特征，完整运行会拟合每一个。建仓示例 `trend_score` 只接受一个特征。用户需要多特征时，适配该模型或替换其注册，保留原源码和用户仍需使用的配置。
3. `features` 是非空且不重复的有序列表。合法项为 `factor:<已注册因子 ID>`、`d1:open`、`d1:close`、`d1:volume`。策略的 `signal` 指向 `model:<证券模型 ID>`，如 `model:return_score`。若训练的是市场模型，策略仍需一个 `entity_kind="security"` 的信号来源。
4. 在 `configs/research.toml` 保留示例的九个键。窗口用从零开始的整数交易日序号，右端不含，满足 `1 <= warmup < search_start < search_end < decision_start < decision_end`、`horizon >= 1` 和 `decision_end + horizon < 交易日总数`。信号后下个交易日开盘入场，再过 `horizon` 个交易日开盘退出。缺入场、缺退出和未成熟标签不参与拟合。给预热后到第一次比较前留够完整训练样本。
5. 默认参数由插件的 `default_params` 决定。`search` 公开给 Studio 的每组候选包含默认值、类型完全一致且不重复。示例默认 `ridge=0.01`，也能选 `0.1`。要让完整运行使用某个试验值，更新代码默认值及插件版本，并同步注册中的版本和候选。

## 其中一折实际接收什么

- `fit(samples, features, params, context)` 中每个样本含 `sid, signal_at, features, label`。特征映射键包含前缀，取值用传入的 `features` 顺序。拟合统计量、筛选、缩放及填充依据仅来自该折训练样本。
- 示例使用业务锁已有的 NumPy。保留特征齐全且已知标签的行，至少两条，逐列减去训练均值，保持原尺度。岭惩罚只作用于系数。预测遇到某列缺值时用该折均值填充，原因标记 `IMPUTED`。对量纲相差很大的特征，如需标准化，应把折内尺度一起冻结并在预测时应用。
- `fit` 可返回 `FrozenModel`。其 `plugin, plugin_version, output, entity_kind, target, state_format` 匹配插件定义。`feature_names` 与输入的特征名和顺序一致，`mean, scale, weights` 与特征等长，尺度为正，数值有限。另一种状态为可被 JSON 序列化的字典，须约定并版本化 `state_format`。使用原生数值、列表和字典，先转换 NumPy 数组与标量。
- `predict(state, rows)` 一次处理同一信号的截面，输入仅含 `sid, signal_at, features`。返回每个证券唯一的 `sid, signal_at, score, reason`。保持信号时刻和证券身份，分数用有限数值或有明确原因的空值。插件只访问框架传入的投影。

## 验证

先在业务仓根用 `.venv/bin/python` 运行下面的合成用例，比较示例插件重载前后的输出。再按[从当前发布重载](references/reload.md)读取已核验的 M 发布，用 `state_sha256` 对照本次 `prediction` 行。Studio 数据中心隐藏 `state_json`，状态只在业务仓本地读取和验证。

```python
import json
import runpy
from factorlab.api import model_from_json

plugin = runpy.run_path("models/return_score.py")["build"]()
features = ("factor:intraday_return", "factor:momentum")
samples = [
    {"features": dict(zip(features, values)), "label": label}
    for values, label in [((0.01, 0.1), 0.02), ((-0.02, 0.2), -0.01)]
]
rows = [{"sid": "A", "signal_at": "2025-03-05T16:00:00Z",
         "features": {"factor:intraday_return": 0.02, "factor:momentum": None}}]
state = plugin.fit(samples, features, plugin.default_params, {})
text = json.dumps(state.to_state_dict(), allow_nan=False)
restored = model_from_json(text, registry={plugin.name: plugin})
assert restored.feature_names == tuple(features)
assert plugin.predict(restored, rows) == plugin.predict(state, rows)
```

按业务仓实际的规则、插件、候选和输入文件执行。以下示例会在隔离副本里跑单测，再在已通过预检的原业务仓中发布，核对两折绑定与真实模型任务。

```sh
.venv/bin/python -I -B "$ACCEPT" publish . --strategy leaders \
  --trial L3 return_score '{"ridge":0.1}'
```

报告特征顺序、信号模型、两折重载结果和真实试验分数。预检和正式运行的 `run_id` 可相同，`releases` 可能因发布时间不同而变，分别保存。

## 已有模型的排查

- 训练失败时从业务配置取原始特征顺序。在本地验证脚本调用实际插件的 `fit`，直接对比训练参数和冻结的 `feature_names`。把用户要求的诊断 JSON 写入 `var/acceptance/`，不修改用户声明去适配错误的状态。
- `maturity` 在隔离 Studio 里按折统计 `label_value` 的 fit 行，核对 `feature_binding.n_train`，排除评分行。计划开盘由交易日历决定，缺价时换用下一条有效行会改变持有期和标签的可知时点。分别报告缺入场、缺退出、未成熟的行数，不能把这三类合并成同一种缺值。
- 用户自定义稳健中心、损失函数或增益时，按折独立求解并冻结实际参数。用乱序特征字典、少样本、异常值和缺特征样本对照手算结果。模型仍按输入的有序特征名读值。
