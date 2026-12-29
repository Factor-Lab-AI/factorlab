# 应用日志与诊断

## 在 Studio 里排查一次失败

1. 在报错页面点击 **查看错误**。也可以打开 **操作记录**，在 **应用日志与诊断** 输入 32 位追踪 ID，或者先按错误码筛选。直接打开 `#/records?trace_id=<追踪 ID>` 会定位到相同面板。
2. 选择时间、级别、组件、层级或状态，应用筛选。各项取交集。点常见错误码可继续缩小范围。按追踪 ID 查看关联事件时，清除不需要的筛选，避免把相关的正常环节过滤掉。列表按新到旧排序，追踪时间线按旧到新排序。浏览器在收到响应后才上报，记录时间有可能晚于服务端事件。
3. 先看接口错误码，再看 `model.start`、`model.result` 和 `api.command`。例如 `HYPOTHESIS_REPLY_INVALID` 表示回复无法解码为单个设计或问题，`HYPOTHESIS_SPEC_INVALID` 表示收到了设计但算子、参数或候选范围未通过校验。成功设计后启动失败，需另外核对启动命令和研究任务。
4. **刷新诊断** 会重查当前运行。操作回执保留独立的检索和跳转。收到未知回执时，先查回执和任务详情，不要重发请求或重新付费。日志缺失、只有开始记录或连接中断都不足以证明模型没有执行。

## 在项目根目录分析

即使 Studio 未启动，仍可在业务项目的本地环境中执行下列只读命令。

```sh
.venv/bin/factorlab logs --help
.venv/bin/factorlab logs --since 24h --level ERROR
.venv/bin/factorlab logs --component model --layer L3 --since 7d
.venv/bin/factorlab logs --code CHANNEL_TIMEOUT --limit 20 --offset 0
.venv/bin/factorlab logs --trace-id 0123456789abcdef0123456789abcdef
```

将最后一行替换为实际 ID。默认查询当前目录所属项目的全部可读运行。可用 `--project DIR` 明确指定根，用 `--run-id` 加 64 位小写十六进制编号限定运行。`--since` 支持 `1h`、`24h`、`7d` 或 UTC 时间如 `2026-12-20T09:00:00Z`。可组合 `--level`、`--component`、`--code`、`--layer`、`--status`、`--trace-id`。单页 `--limit` 为 1–200，默认 50，`--offset` 为 0–10000，默认 0。查询不加载业务插件、不联网、不连接模型，不创建或修复日志。支持 Skill 的本地 Agent 可使用仓内 [factorlab-logs](../skills/factorlab-logs/SKILL.md) 执行同一流程。启动外部 Agent 本身可能计费，请只提供允许披露的脱敏结果。

成功时退出码为 0，标准输出为 JSON，空集也是成功。非法筛选、路径或读取失败时退出码为 1，标准错误中的 `error` 包含机器码。命令行语法错误按帮助提示修正。`result.items` 返回事件，`result.has_more` 表示还有可见结果。`summary` 汇总本次扫描的匹配数、组件、级别和坏行，`models` 汇总模型结果和计量。统计先于翻页，不能把各页合计再次相加。`errors.top` 的 `count` 为警告或错误事件条数，同一追踪存在多条时另给 `trace_count`。同一错误码至少涉及 3 个不同追踪才标为频繁，单次失败的多条记录只计一次。`trace` 最多保留最近 200 个匹配事件，超出时标记 `truncated`。

## 事件规范

业务项目下的 `artifacts/logs/` 保存 UTF-8 JSONL。每个文件首行为受管段标记，之后每行一条事件。单条含换行最多 16,384 字节。所有事件采用以下字段。

| 字段 | 含义 |
| --- | --- |
| `v`、`ts` | 版本 1，UTC 毫秒时间，结尾为 Z |
| `trace_id`、`run_id` | 一次请求或后台执行的 32 位小写十六进制追踪 ID，以及当前运行的 64 位摘要。无运行绑定时后者为空 |
| `component`、`event` | 组件和受控事件名。页面为 `browser.page/action/error/network/stream`，API 为 `api.request/command/stream`，服务为 `server.start/stop`，后台为 `worker.tick/error/recover`，模型为 `model.start/result`。格式也支持本地命令 `cli.start/finish` |
| `level`、`code` | `INFO`、`WARN` 或 `ERROR` 及稳定的机器码。没有错误码时为空字符串 |
| 可选业务字段 | 耗时 `duration_ms`、HTTP 方法与状态、路由模板、页面、层级、资源、动作、状态、后台阶段、条数。`command_ref` 与 `object_ref` 以摘要关联命令或对象 |

模型结果按一次受控交换记录。`operation`、`layer`、`skill`、`role` 和通过校验的通道、型号、强度用于定位请求。型号和强度代表客户端请求的选择，不保证提供方逐次回显。`result_kind` 区分成功、失败、拒答、取消或未知。`result_type` 区分澄清、配方、数据源、变更、插件设计、研究提议、试调及异常结果。收到答复时可带 `reply_format`、`reply_bytes`、`reply_sha256` 和允许的字段名列表。取消前已经发出的请求仍可能有返回和费用，接口的取消状态与上游结果分别记录。

`models.starts` 是开始数，`models.total` 是结果数。费用 `cost_usd`、输入和输出 token 各自单独统计 `known_total`、`known_count` 和 `unknown_count`。只累计提供方明确报告的有效数值，未知量不计为零。日志不会写出提示词、回复正文、自由异常内容、调用密钥、会话令牌、本机路径、原始 URL 参数、附件或原始行情行。白名单外的字段不保存。浏览器只上报枚举值和追踪信息，断网、关闭标签页或限流都可能丢失页面事件。

## 存储和不完整结果

- 文件名为 `app-<UTC时间>-<16位随机标识>.jsonl`，以段创建时间计龄。跨 UTC 小时或单段将超过 5,000,000 字节时新建段。启动、写入前以及服务运行期间每小时执行维护，服务停止期间由下次启动补查。
- 全项目各运行和组件共享 **100,000,000 字节**。先删除超过 **7 天** 的受管段，再按最旧优先清除整段直至总量符合上限。恰好 7 天或 100 MB 时仍可保留。只管理同目录、身份标记匹配、无链接的受管普通文件，锁和健康标记、其他文件、研究产物、偏好、业务回执和账户账本不参与清理或合计。不要把其他文件放进此目录。
- 查询从新段开始，扫描预算为 2.5 秒。概览每次最多扫描 24,000,000 字节，指定追踪 ID 可检索保留范围内最多 100,000,000 字节，优先跳过明确属于其他追踪的记录。追踪查询的坏行数仅针对实际解析的内容。`partial` 或 `partial_reason`（`TIME_LIMIT`、`SCAN_LIMIT`）表示只核对了部分范围。`summary.corrupt_lines`、`summary.skipped_segments`、忽略文件数及 `health` 分别提示坏行、漏扫段、非受管文件和落盘故障。部分数据只能说明已看到的情况。已轮转的段不能通过翻页恢复。
- `LOG_FILTER_INVALID` 请修正筛选值。`LOG_PATH_UNSAFE` 请核对项目与日志目录是否含链接。`LOG_UNAVAILABLE`、`LOG_WRITE_FAILED` 或 `LOG_CLEANUP_FAILED` 请检查磁盘空间、权限和受管目录。故障期间可能有记录缺口，日志写入故障不会触发业务重试。
