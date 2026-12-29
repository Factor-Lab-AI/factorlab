# 在原仓发布之前先完成隔离回归

把 `ACCEPT` 设为 [acceptance.py](../scripts/acceptance.py) 的路径，当前目录设为业务仓。与 [verify_project.py](../scripts/verify_project.py) 一起复制整个技能目录，使用业务仓安装的 Python。

## 哪些文件进入副本

- 项目声明、锁与 wheel 绑定、业务模块、研究和回放配置、`configs/*.json`、`tests/`，以及由 `--input` 逐个列出的本地数据文件。验证使用项目自身的解释器。测试脚本用相对路径和 `sys.executable`；在隔离解释器里可用 `runpy.run_path` 加载本地文件。
- Red 会按需带入原运行的已核验快照，帮助复现旧行为。Green 使用新建的临时发布。测试中的 `factorlab run` 和调用业务模板的 `unittest discover` 只影响测试副本。副本不包含原仓私有的 Studio 任务和账户。
- 三表 CSV 的例子如下。若还有财报、用户网页配置、待更新批次等测试输入，逐个追加。某份快照要在实现后才会生成时，在第一条命令只传已存在的文件。对同一业务仓的后续独立变更可在两条命令中指定同一个新的 `--label`，证据相应保存在 `var/acceptance/<label>/`。

```sh
.venv/bin/python -I -B "$ACCEPT" red . \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv
# 核对断言失败后实现需求
.venv/bin/python -I -B "$ACCEPT" publish . --strategy leaders \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv \
  --trial L2 drift '{"lookback":3}' --first-buy
```

## 检查证据

### 新增插件时先在草稿里实现

给 `red .` 加 `--draft`，适用于保留原有代码并增加新插件或只改配置的场景。先在业务根的 `tests/` 编写回归。原始断言失败后，[草稿工具](../scripts/draft.py) 会在证据目录创建两个文件夹。

- `originals/` 保留原注册、研究与回放配置，以及生产、因子、模型、策略四个目录中原有的顶层 Python 文件，包含未注册源码。文件摘要记在 `red.json`。只读这些原件。
- `draft/` 只放可编辑的三份配置和新模块。按原来的路径结构放置新脚本，例如 `draft/models/quality.py`。将草稿注册里的 `module` 写为 `quality`。保持项目名称、身份与协议，避免同名、大小写别名和链接。无需复制依赖、输入、历史发布、测试或已有源码。

从原仓执行 `retest .` 可在临时副本检查草稿。执行 `publish .` 时，工具在隔离环境合并原有代码与草稿，运行相同 Studio 预检及单测，复核原仓与草稿有没有漂移。通过后只增添新模块和替换有变化的配置，注册最后写入。检查 `attempts/<本次尝试>/applied.json`，再核对本次发布。

遇到 `SOURCE_CONFLICT` 或 `UNREGISTERED_DRAFT`，只修正草稿的模块文件名与注册。出现 `SOURCE_CHANGED`、`DRAFT_CHANGED`、`DRAFT_INSTALL_FAILED`、`CURRENT_CHANGED` 时先停止，核查真实差异和原件。草稿按文件写入，外部并发修改或中断需要核实实际落地状态。保留历史，禁止通过手改指针、删除发布目录、移走用户文件或覆盖原始证据来重试。

用户授权直接改已有源码或安装不注册为研究插件的采集工具时，使用原来的 `red .` 方式。草稿不会接管其他进程的手工编辑。采集、配置或正式发布仍要遵守授权范围。

### 按原始命令核对

汇总中的 `trials` 是一次 Studio 复验的总数。每个注册插件有一组默认值，计入 `default_trials`。显式追加的 `--trial` 计入 `extra_trials`。例如三个插件各跑一组默认值，另指定三组参数，交付时写“共 6 组，默认 3 组，额外 3 组”。不要把预检和正式复验的次数叠加。

发布成功时，向用户原样引用 `summary.json` 中的 `delivery_text`。这四行分别说明项目注册、正式运行及精确验证、Studio 正式发布核对、隔离预检的范围。用 `run.json` 对照 `verify.json` 的整个对象。与 `published.json` 比较时只核对双方实际提供的项目 ID、运行编号、来源摘要、完整发布映射及成交数。单次候选任务的 `trials[].release_sha256` 属于搜索结果，不能代替正式发布映射。

原始输出分开交付。`check.json` 中的 `project_sha256` 是项目摘要。数据摘要 `source_sha256` 由实际运行给出。若原始命令失败，保留已完成的输出，说明失败阶段。此时不能宣告发布成功。

| 时点 | 原件和核对内容 |
| --- | --- |
| 实现前 | `red.json` 指向首个有效尝试。检查 `tests-before/`、`red.log` 及 `test_exit`。只有真实业务断言才算有效 Red。 |
| 预检 | `preflight.json` 为临时副本的实际任务与模拟结果。 |
| 回归 | 测试副本运行后，再跑完整 `unittest`，保留 `tests-after/` 和 `green.log`。 |
| 发布 | `check.json` 是插件检查，`run.json` 记录完整运行，`verify.json` 绑定该运行，`published.json` 是基于该版本的独立 Studio 复验。 |
| 对账 | `summary.json` 中 `matches_verified_releases` 和 `preflight_same_releases` 分别表示正式发布与核验相符、预检与正式发布的摘要相同。可选的 `first.json` 是对应首笔买入核对结果。 |

每条命令都保存到 `attempts/<本次尝试>/`。查看其中的 `commands.json`，按步骤检查时间、工作目录、退出码、原始标准输出与标准错误及其 SHA-256。全部步骤成功才汇总顶层回执。首次失败原件保留在原位置，不能把后来的重跑当作第一次失败。

## 失败恢复

如需重跑整套测试，使用 `.venv/bin/python -I -B "$ACCEPT" retest .`，按原范围逐个追加 `--input`。此动作仅在新副本中生产和运行整套测试，单独创建 `attempts/<本次尝试>/retest.log` 和 `commands.json`。成功回执含 `scope=isolated`、退出码和日志摘要。旧的 Red、Green 和发布回执保持原样。重测成功只说明当前副本通过测试，正式发布需要单独的发布回执。

- `RED_NOT_OBSERVED` 表示缺少可见失败断言。先看最近尝试里的日志。若实现尚未开始，完善回归后再运行 Red。`RED_ALREADY_RECORDED` 表示首份证据已经保存，沿用它。
- `TESTS_FAILED` 或预检错误时，读取对应尝试的原始输出，修正业务问题后重试 `publish`，不要提前手动执行 `run`。测试代码在副本里也不得读取或写入其他项目。
- `EVIDENCE_EXISTS`、`EVIDENCE_CHANGED`、`CURRENT_CHANGED`、`INPUT_CHANGED` 或 `PROJECT_CHANGED` 时，核对证据目录、原仓指针、输入文件和项目声明，保留原件。若失败出现在正式 `run` 后，先核实实际当前运行，再使用 `verify_project.py --run` 复验。索引与历史版本由框架维护，不手工回写。
- `ALREADY_PUBLISHED` 表示该变更已完成发布。直接查看原回执。有新变更时再使用新的证据标签。
