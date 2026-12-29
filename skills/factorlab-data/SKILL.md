---
name: factorlab-data
description: 为 FactorLab 业务仓接入用户 CSV、抓取授权的本地 HTML 行情表、按交易日收盘时间刷新快照或诊断源数据。把日历、成分、行情和可选财报映射到 DailyData，核对 Studio 实际使用的版本。
---

# L1 数据制作

只查业务仓、配套资料、命令帮助和公开 API。不要通过 `inspect.getsource`、反编译或打开安装目录读取框架实现。首次 Red 已记录后，禁止清空、改写或删除 `var/acceptance/`。修正测试后用 `retest`，不要覆盖首次记录。新任务用新的 `--label`。

在用户指定的业务仓读取 `AGENTS.md`、`factorlab.toml`、`configs/research.toml` 和 `configs/replay.toml`，确认锁定环境和 `factorlab.project/1`。根据获准的字段定义、原始行样例和用户规则确认标识、市场与日历、时区、币种、复权与可知时点。先用同形状的本地合成数据写回归。原始数据留在业务仓忽略的 `data/` 内。

## 动手前

**给现有 csv_daily 业务仓增加采集工具时，第一步复制配套业务回归。** 网页用 [fetch_web_regression.py](assets/fetch_web_regression.py) 放到 `tests/test_web_snapshot.py`，单次刷新用 [refresh_once_regression.py](assets/refresh_once_regression.py) 放到 `tests/test_refresh_snapshot.py`。保留模板的离线断言，先运行 Red，核对旧插件能读到原收盘、读不到修订收盘，再安装采集工具。真实采集单独执行并保存回执。新加的单测不得依赖用户站点、原临时端口或上次成功的刷新状态。只读核查无需复制任何文件。

**向用户交付时**，发布成功后直接引用 `summary.json` 中的 `delivery_text` 四行对账说明，再补充本层改动、测试和业务结果。若只做检查或诊断，只写已经执行的步骤。`check.json` 只含项目、`project_sha256` 与插件注册。不要把不同命令的结果概括成全部输出相同。

**发布前后都不要在原仓运行整套 unittest 或 pytest。** `publish` 已在副本用业务解释器执行 `-I -B -m unittest discover -s tests`，`green.log`、`test_result` 和对应尝试的 `commands.json` 是实际证据。需要补测时使用 `.venv/bin/python -I -B "$ACCEPT" retest .`，追加与发布相同的 `--input`。切勿在原仓直接调用会执行 `run` 的模板单测。

用户指定 `.venv/bin/factorlab` 命令行入口时，按授权在同一个业务仓另存每条命令的原始输出。比较时只配对同一命令、同一运行和同一发布。不同副本即使运行编号相同，`releases` 也可能不同。

所有交付证据，包括用户另取名的 JSON，统一写进 `var/acceptance/`。临时文件放在这里或进程专属 `TMPDIR`，禁写全局 `/tmp`。只读排查按要求复现和核验，保留原文件、发布指针及账户。

变更前在原仓 `tests/` 写出目标断言，核对真实失败。将 `ACCEPT` 设为同套 `factorlab-studio/scripts/acceptance.py` 的实际路径。各命令从业务根执行，每份输入都要追加 `--input data/文件名`。

- **新接入 CSV 插件，保留原有源码**。运行 `.venv/bin/python -I -B "$ACCEPT" red . --draft`，传入所需文件。在 `var/acceptance/draft/production/` 用独立模块名实现新来源，修改草稿的 `factorlab.toml` 和必要的 `configs/replay.toml`。原仓 `data/` 的文件只通过 `--input` 传入。不要提前覆盖原插件或注册。
- **现有 CSV 插件增加网页或定时采集工具**。按上面的配套回归流程，使用 `.venv/bin/python -I -B "$ACCEPT" red .`，**不加 `--draft`**。独立采集脚本无需注册，授权后写到原仓 `production/` 并执行真实采集，计算插件仍从原本的 CSV 路径读取。

草稿模式下，原仓只编辑 `tests/`，测试按正式路径引用新模块和配置。用 `retest .` 在临时副本合并草稿并测试，`publish .` 自动预检和安装，不再加 `--draft`。异常时保留现场，禁止手改 `artifacts/current.json` 或删除任何运行目录。详见[草稿说明](../factorlab-studio/references/acceptance.md)。

`publish` 一次完成隔离预检、回归、正式发布与复验，并保留测试原件和原始输出。保留首次真实失败，不要撤走实现后重演。自定义校验或额外拒绝分支要用单测直接触发，核对返回值或错误码。没有实测覆盖率时不要报百分比。

## 选择输入与交付

| 用户要做什么 | 处理方法 |
| --- | --- |
| 接入现有 CSV 或供应商文件 | 按[字段映射](references/daily-csv.md)保留原始文件，在生产插件中处理列名、类型与时区。先核对行数、修订数、开盘事件和前导零标识。 |
| 从授权网页采集行情 | 先读[网页采集](references/collect.md)。用 [fetch_web.py](assets/fetch_web.py) 与同目录 [snapshot.py](assets/snapshot.py) 抓取本机合成表格，校验并原子写入本地快照。 |
| 安排收盘后更新 | 先读[手动触发与重试](references/collect.md)。使用 [refresh_once.py](assets/refresh_once.py) 和同目录 [snapshot.py](assets/snapshot.py)，以显式时钟核对停用、到期、重启防重以及失败后更正批次重试。 |
| 复现坏数据、检查可知时间 | 只诊断时保持原文件、注册及已有发布，按[首个坏字段定位](references/daily-csv.md)输出文件、行号和列名。核查财报时，先按 `available_at` 过滤，再按报告期和当时可见的修订顺序选取。 |

所有证据文件使用用户指定目录。约定为 `var/acceptance/` 时，`location.json`、`fetch.json`、单次刷新回执和失败命令的原始标准错误都放在该目录。业务配置和成功快照各自放在约定的业务路径。取证优先在独立副本中做，保留已有证据。

## 编写并注册来源

1. 接入文件时按[字段、映射与反例](references/daily-csv.md)把 [csv_daily.py](assets/csv_daily.py) 按上面的变更方式放到草稿的 `production/`，将 [csv_registration.toml](assets/csv_registration.toml) 合入唯一的 `[source]`。仅需无外部文件的合成测试时，可用 [sample_prices.py](assets/sample_prices.py) 和 [样例注册](assets/registration.toml)。
2. 自定义来源也用本层单个 Python 文件的无参 `build()` 返回 `factorlab.api.DailyData`。读取文件放在调用时，用 `__file__` 定位项目根。让 `id/version` 与返回对象相符，`module` 为文件名去掉扩展名。保留项目身份。用户业务字段和调整规则改变时同步插件版本。
3. 保留完整交易日历和成分的有效、可知区间。分别传入研究开收价、原始成交开盘价和拆股比例。按可知时间保留修订。仅在有可用财报时提供 `reports`。对照所有已注册因子的 `requires`，确保依赖齐全。
4. 按实际交易日数量核对研究窗口，满足 `decision_end + horizon < len(sessions)`。将 `benchmark` 指向有开盘报价的证券。样例用虚构 A–D 和 60 个交易日，切换数据时同步检查基准、特征覆盖、标签成熟和模型训练样本。

## 发布与对账

- **用户提供 CSV**。在 `red` 前仅写业务测试。核对列名、类型、时区、修订和原始开盘价。诊断坏字段时先读[定位示例](references/daily-csv.md)，输出路径为 `var/acceptance/location.json`，只输出文件名、行号和字段名。
- **网页或按时更新**。按[独立复跑步骤](references/collect.md)先完成 `red`，再将获准的入口与 `snapshot.py` 一同放入业务仓 `production/`。适用原版工具时原样复制。按用户授权执行一次数据获取或时钟触发，保存回执。原服务停掉后单测也必须可再跑，不能用第二次抓取覆盖首次取证。避免安装系统任务。只排错时按用户要求直接调用 Skill 里的工具。
- **输入文件范围**。`red` 与 `publish` 都为每个已有的必要文件传一次 `--input`。首次采集缺少 `bars.csv`，在 `red` 时仅传已经存在的日历、成分与网页配置；工具生成新行情后再将其加入 `publish`。测试需用的 `data/web.json`、待更新及更正批次也逐个传入。工具会将 `configs/*.json` 和业务 Python 模块放入测试副本。

三表发布示例中将 `leaders` 换成实际获选规则。提供财报时追加 `--input data/reports.csv`。

```sh
.venv/bin/python -I -B "$ACCEPT" publish . --strategy leaders \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv
```

核对 `published.json` 的 `data_rows`、`source_sha256` 和 `releases`。多次收盘修订可对应一个开盘事件，`execution` 应等于不同证券与交易日组合数。对照 `dataset/<id>/<version>` 的公开行、回放来源和实际消费财报的因子。只核验已有发布时，改用 `verify_project.py` 的预检及 `--run` 两种模式，保全业务输入与原仓账户。
