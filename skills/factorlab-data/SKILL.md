---
name: factorlab-data
description: 为 FactorLab 业务仓接入用户 CSV、抓取授权网页行情、按收盘刷新快照、为任意来源新建版本化采集脚本或诊断源数据。新建采集脚本走 collector 协议，其余走 DailyData。
---
# L1 数据制作

仅查业务仓、资料、帮助、公开 API；禁 inspect.getsource、反编译、读安装目录。保全首次 Red 的 var/acceptance/；修正 retest，新任务换 --label。读 AGENTS.md、factorlab.toml、configs/{research,replay}.toml，验环境及 factorlab.project/1。按准用字段、样例和规则验标识、日历、时区、币种、复权、可知时间。变更先用同形合成回归；原件置忽略的 data/。

先提取已授权动作、禁止事项和必交原始回执，再选任务。用获准的 Glob、Read 核实工具是否已存在，路径或命令清单不证明已安装。仅已有工具的获准只读或诊断可核配置后直行，原生直存回执、保留旧运行编号；不新增测试或申请不存在的动作。新增或修改先列前置条件、次数及预期；首改业务测试，走项目 Red 确认行为断言失败，再备脚本、获准依赖和配置。按指定时钟和顺序逐次执行禁用、未到、到点、重复，或失败、更正、同刻重试；不合并次数、不漏额外试跑。照常逐项审批，不重复要求已给授权。无关命令被拒不代表获准目标不可执行；不重试被拒动作、不绕过权限、不改用未授权调用。查目录用获准索引、Glob、Read，避免 ls、pwd、--help 探针。目标不可运行则如实报告阻塞或失败；不猜错误码、不手写冒充原始输出。

确认目标已审批、输出目录受控后，由原生程序直存授权 JSON、stderr 到指定文件并记录退出码。禁止手工转录、重建输出、重复抓取或绕过拒绝。缺授权则如实报告缺口，不伪造回执。

“除默认值外试跑”属于非默认要求：先核实际注册与授权范围，自选合规非默认候选，首次 publish 即带 --trial；明确要求不可省略，无要求不强推，信息不足先澄清。

## 先分流：新建采集脚本，还是研究接入

- **新建采集脚本（优先）**：先读[项目采集脚本](references/collector.md)（collector 协议 v1）。按指定来源（如 BlueFeed CSV）实现 collect()，只产出 collector 声明及代码 `{"kind":"collector","spec":{...},"code":"..."}`。Studio 仅返结构化方案，待用户审阅确认后保存，不执行。独立 Agent 用 save_collector，交付来源 ID、production/collectors/<source_id>/collect.py、依赖与待用户确认的命令 `.venv/bin/python -I -m factorlab collect <source_id>`；另行授权才采集。不要求 csv_daily、无需 `[source]`、不产 DailyData。day 可作 time_column，无时间列用 null，依赖按来源。
  平台无预设来源或名单。允许多对象、混合输入和非行情来源。绑定并预览指定来源、对象/证券、文件、频率、范围、过滤和单位。按值过滤：混合输入仅筛授权目标，复查输出不越界且足量。范围、数量合规即可输出；授权多目标可同出，自定义标识亦适用。非行情按自身的站点、订单等标识执行同一规则。仅明确授权才在允许范围动态选择。拒绝环境变量、唯一输入、默认文件或默认值替换固定对象，也拒绝样例标的或供应商默认值。匹配不足或冲突即失败；错标即使足量也报错并保留旧结果。不猜测、不补齐。凭据只读获准环境变量，不用于选目标。
- **研究接入（仅当用户明确要求研究接入）**：要求接入研究、生成 DailyData、写生产插件或注册来源时，走「动手前」「编写并注册来源」「发布与对账」，沿用 csv_daily、草稿与发布工具。

## 只诊断

CSV、网页、定时刷新和 collector 均适用。只读复用已有输入和配置，不新增业务测试、不改业务文件或配置、不发布。按授权执行 check、run、fetch、按原编号 verify。仅用户指定单次时才限一次 run 或一次 fetch；获准多次显式时钟重试、check 或 verify 时按次数执行，不合并、不省略，不强制未要求的动作。定位不能代替所要求的命令回执。失败也由原生程序按原授权直存原始 stdout、stderr 与退出码到指定文件（如 `error.json`、`verify.json`），并核对旧运行、保留历史。禁止手工转录、重建输出、重复抓取或绕过拒绝；缺授权如实报告。网页不预探，后续复用该次结果，测试用不同的合成输入。

## 动手前

新增工具按[离线回归](references/collect.md#在临时服务退出后独立复跑)先做 Red，再安装。研究新 CSV 插件用 red . --draft，仅加工具 red .，发布无 --draft。见[草稿与 Red](references/collect.md#研究接入的草稿与-red)。原仓禁整套 unittest/pytest。

交付 summary.json 的 delivery_text 四行、改动、测试和业务结果。诊断只报已做步骤；check.json 仅项目、project_sha256、插件注册，逐命令留证。

## 选择输入与交付

| 任务 | 入口 |
| --- | --- |
| 新建采集脚本 | [collector](references/collector.md) |

- 原始 CSV、供应商文件和坏字段按[字段映射](references/daily-csv.md)；核行数、修订、开盘和前导零。财报按 available_at 筛后选报告期及可见修订。
- 网页与定时按[采集指南](references/collect.md)执行。取证优先用独立副本，保全旧证据；指定目录存回执（默认 var/acceptance/），配置及快照按约定存放。

## 编写并注册来源（研究接入）

草稿注册 csv_daily，按[注册与窗口清单](references/collect.md#研究接入的注册与窗口清单)核对输入和研究窗口。

## 发布与对账

CSV 按[定位](references/daily-csv.md)记录文件、行号、字段到 var/acceptance/location.json。网页与刷新按[离线复跑](references/collect.md)走 Red 后按授权执行；避免系统任务。red/publish 逐项 --input 必需已有文件（含配置、待更新与更正批次），首次无 bars.csv 则仅 publish 加新行情；工具复制 configs/*.json 和业务 Python 模块。

“除默认值外试跑”属于非默认要求：先核实际注册与授权范围，自选合规非默认候选，首次 publish 即带 --trial；明确要求不可省略，无要求不强推，信息不足先澄清。

发布前按实际登记和允许范围核对并列齐 --trial 的层、插件及合法非默认 JSON 明细。一次获批的 publish 先按任务补齐全部 --input（含网页配置或时钟等）；三表仅是示例，有财报加 data/reports.csv。填实际策略，--trial 按需传合法登记参数，TRIAL_JSON 用 JSON 对象。

```sh
.venv/bin/python -I -B "$ACCEPT" publish . --strategy "$STRATEGY" \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv \
  --trial "$TRIAL_LAYER" "$TRIAL_PLUGIN" "$TRIAL_JSON"
```

核对 preflight.json、published.json 的 trials 明细、实际参数和 summary.json 的 extra_trials。禁止先默认发布再补回执或补跑证据；仅跑默认不能宣称交付完整。未授权不发布、不额外试跑。

核对 `published.json` 的 `data_rows`、`source_sha256` 和 `releases`；多次收盘修订对应一个开盘事件，`execution` 等于不同证券与交易日组合数。对照 `dataset/<id>/<version>` 的公开行、回放来源和消费财报的因子。只核验已有发布用 `verify_project.py` 的预检及 `--run`，保全业务输入与原仓账户。
