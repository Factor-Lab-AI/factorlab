# 项目采集脚本（collector 协议 v1）

与[网页及刷新](collect.md)并行。内容寻址存 production/collectors/<source_id>/collect.py；无需 csv_daily、[source]、DailyData；不注册研究插件或参与 factorlab run。

## 何时生成

仅用户明确要求新建来源并采集时返回 collector；来源、意图或输出不明先问。允许任意获准来源及计算，按用户参数，模板不覆盖选择。仅精确 yfinance 日线适用单一美国证券、1–365 天，越界先问。“近十天”是纽约今日前十个完整自然日，“最近十个交易日”取最近十个有效交易日。

单证券每日恰一行且明确要求最近 N 个不同有效交易日时，`expected_rows` 必须为 N。脚本按用户定义过滤并校验有效行、按规则处理重复（无规则拒绝冲突键）、按日期排序取足 N，不足失败、不伪造补值；指定完整日期集时核对集合。多证券、多笔、修订、聚合或自然日不硬套 N；仅行数确实不定才 `null`，并校验业务覆盖。不靠平台读描述；未声明行数时不强制 N，保持既有公开约束。

平台无预设来源或名单。允许多对象、混合输入和非行情来源。绑定并预览指定来源、对象/证券、文件、频率、范围、过滤和单位。按值过滤：混合输入仅筛授权目标，复查输出不越界且足量。范围、数量合规即可输出；授权多目标可同出，自定义标识亦适用。非行情按自身的站点、订单等标识执行同一规则。仅明确授权才在允许范围动态选择。拒绝环境变量、唯一输入、默认文件或默认值替换固定对象，也拒绝样例标的或供应商默认值。匹配不足或冲突即失败；错标即使足量也报错并保留旧结果。不猜测、不补齐。凭据只读获准环境变量，不用于选目标。

单 `day` 可作 time_column；无时间列用 `"time_column": null`，输出单表。dependencies 按实际来源声明，仅纯标准库样例为空。

INTEGER（量、计数、ID 等）从原始字符串直接转 int；十进制先精确解析，须有限且数学上整数，再转 int 并验 int64。必填值缺失即拒；小数及越界拒绝，不经二进制浮点、不截断、不舍入。需保留前导零的标识符用 TEXT。

生成时逐函数核对非内建名的可见绑定。局部 import 不供同级函数使用；共用 Decimal 等名时各自导入或传参。交付前用一条合法合成输入静态走读至输出，发现错绑先修正草稿。不执行、不联网、不猜行情；静态检查不保证运行成功。

### INTEGER 无损示例

合成 quantities.csv：id 为 TEXT 键；quantity 必填、adjustment 可空，均为 INTEGER；无时间列。

```python
def parse_integer(raw):
    from decimal import Decimal
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("missing INTEGER")
    value = Decimal(raw)
    if not value.is_finite() or value != value.to_integral_value() or not -(2**63) <= value < 2**63:
        raise ValueError("invalid INTEGER")
    return int(value)

def collect():
    from csv import DictReader
    with open("quantities.csv", newline="", encoding="utf-8") as handle:
        return [{"id": row["id"], "quantity": parse_integer(row["quantity"]),
                 "adjustment": parse_integer(row["adjustment"]) if row["adjustment"] else None}
                for row in DictReader(handle)]
```

## 协议 v1

仅解码新建外部采集。严格 JSON `{"kind":"collector","spec":{...},"code":"..."}`，拒额外键、重复键、非有限数、布尔冒充数字。spec 仅下表字段，规范化 ≤16,384 字节。

| 字段 | 约束 |
| --- | --- |
| `version` | 整数 `1` |
| `title`、`provider`、`description` | 去首尾空白后 1–120、1–80、1–1,000 字符 |
| `dependencies` | 至多 16 个发行包名，可空，可用 `==` 定版；PEP 503 规范化后不得重复。每项 1–100 ASCII 字符，匹配 `[A-Za-z0-9][A-Za-z0-9._-]*(?:==[A-Za-z0-9][A-Za-z0-9._+-]*)?`，拒 URL、路径、选项与 shell 字符 |
| `table`、`columns` | 表名及 1–64 个有序列声明，如 `{"name":"day","type":"TEXT"}`；类型仅 `INTEGER`、`REAL`、`TEXT`；名称匹配 `[A-Za-z_][A-Za-z0-9_]{0,62}`，拒 `sqlite_` 前缀与忽略大小写重名 |
| `keys`、`time_column` | 主键为 1 至列数个互异列名，须属已声明列；`time_column` 为已声明的 `TEXT` 列名或 `null` |
| `expected_rows` | 1–100,000 的整数，或 `null` |

`code`：非空 UTF-8，≤65,536 B；拒 BOM、NUL/C0，CRLF/CR → LF，末尾仅一换行。Python 3.11+ 顶层只允常量、字面量赋值和函数，无副作用；唯一入口 `def collect():` 同步、无参、无装饰器。校验与保存不导入或执行；拒模糊内容、控制字符、疑似密钥字段与脚本，不回显。

### 无时间列的单表最小样例

本地合成 quotes.csv 每行标签、数值；空 dependencies，time_column 为 null，collect() 按输入返回与 columns 匹配的 list。

```json
{"kind":"collector","spec":{"version":1,"title":"本地报价文件","provider":"本地文件","description":"逐行读取当前目录的 quotes.csv 合成表","dependencies":[],"table":"quotes","columns":[{"name":"item","type":"TEXT"},{"name":"value","type":"REAL"}],"keys":["item"],"time_column":null,"expected_rows":null},"code":"def collect():\n    import csv\n    with open(\"quotes.csv\", newline=\"\", encoding=\"utf-8\") as handle:\n        return [{\"item\": row[0], \"value\": float(row[1])} for row in csv.reader(handle) if row]\n"}
```

独立 Agent 接受 spec 字典及 code 字符串；示例 JSON 不执行。

## 身份计算

`canonical(value)` 即 `json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")`；`script_sha256 = sha256(canonical_script_bytes).hexdigest()`；`source_id = sha256(canonical({"spec": normalized_spec, "script_sha256": script_sha256})).hexdigest()`。

来源 pin source_id 和 script_sha256 为 64 位小写 hex（规范化取值，列表保序、无尾换行）。spec/code 改则换 ID；仅改变标题不改脚本摘要。同内容幂等，同 ID 异字节冲突。归属由登记库核验，脚本不得声明。

## 两条保存路径

**Studio AI 对话入口。** 模型仅返严格对象，不执行代码或工具。浏览器不得直传 spec/code。服务端验草稿、绑定项目/运行/对话/摘要，展示源码、来源、联网需求、依赖、确认标识。确认只交 draft_id、revision、摘要；仅确认草稿，非来源 pin 或 script_sha256。存草稿原件至 production/collectors/<source_id>/collect.py，拒注入正文、换摘要、跨运行重放。

**独立 Agent 本地保存。** Skill/Agent 在本地进程调用：

```python
from factorlab.production import save_collector

source_id = save_collector(project, spec, code)  # project: 业务根 Path，绑定当前已验证运行
```

返回 64 位 hex source_id，无需 Studio、下载或手工登记。两路径均不改注册或覆盖生产脚本，逐级拒符号链接、路径穿越、非普通文件；同 ID 异字节报 SOURCE_CONFLICT。

**旧 yfinance 来源转存。** 精确参数旧来源保留 ID、模板摘要、下载能力。读或刷新不写脚本；审阅并确认预览后才绑定原定义和脚本摘要。

获准模型请求按本轮确认送往所选通道。采集不在生成、保存、查看或刷新时自动联网，不访问数据商或市场数据；Web 不执行脚本，GET 只读。采集合规后仍须另行发布研究。

## 本地运行

```sh
.venv/bin/python -I -m factorlab collect <source_id>
.venv/bin/python -I -m factorlab collect <source_id> --project DIR
```

运行限已登记 source_id。先审源码、显式装依赖、确认网络或本地资源；框架只核对已装包及版本。以当前用户权限联网、读本地文件，静态校验无沙箱。复核项目根、运行、来源、依赖、摘要；只运行已验字节，不重读路径。限时，退出清理进程组。

## 输出协议

`collect()` 返回 1–100,000 个字典组成的内置 `list` 或 `tuple`，拒生成器和迭代器。键集同 columns，主键非空唯一。INTEGER 为有符号 64 位；REAL 接受有限浮点或可精确表示的双精度整数，拒舍入；均拒布尔。TEXT 无 NUL，每值 ≤4,096 UTF-8 字节。仅非主键且非 time_column 可 null。规范 JSON ≤32 MiB，expected_rows 非空时行数须相等。time_column 用合法 YYYY-MM-DD 或带 Z 的 UTC RFC 3339，报告实际最小/最大值；按来源声明验覆盖，不猜供应商日历，不把休市当缺失。SQLite 读回验值和类型，数据库加清单 ≤100 MiB，沿用项目时限及资源限制。

## 错误码

| 错误码 | 含义 |
| --- | --- |
| `INVALID_SPEC` | `spec` 字段、类型或限值不合 |
| `INVALID_SCRIPT` | `code` 不合语法、结构、长度或安全约束 |
| `SOURCE_CONFLICT` | 同 `source_id` 下字节与已存脚本不同 |
| `SOURCE_NOT_FOUND` | `source_id` 未在当前项目/运行登记 |
| `SOURCE_INTEGRITY` | 已登记脚本或元数据损坏 |
| `COLLECTION_BUSY` | 同来源有写者正在采集 |
| `COLLECTION_FAILED` | 脚本异常、超时或进程中断 |
| `INVALID_OUTPUT` | 返回行不合类型/主键/列/大小限 |
| `INCOMPLETE_OUTPUT` | 行数与 `expected_rows` 不符 |
| `ARTIFACT_INTEGRITY` | 落盘快照或清单校验失败 |

沿用同义错误码须先在业务文档记映射，不得静默改义。网页采集与定时刷新保留独立 `WEB_FETCH_FAILED`、`REFRESH_FAILED`、`INVALID_ARGUMENTS`（见[故障排查与交接](collect.md#故障排查与交接)），两套不互替。

## 结果与恢复

按来源/内容版本在 artifacts/state/<run>/production/ 存 SQLite 快照及 manifest；暂存验真后原子落盘、登记。同来源单写，崩溃解锁可重试；未登记或半成品不可见，旧快照可读。同结果复用，异结果留历史。脚本失败、缺依赖、字段/标识、空/部分结果、行数/覆盖、非有限值、超限或快照/清单损坏均失败，保全旧版。只记时间、脱敏码和提示，不回显异常、凭据或路径。

## 可见性

列表、详情按项目/运行/来源/脚本/内容验登记、文件；损坏即拒，目录或状态位不足。展示最近尝试和有效版本的时间、表、文件、行数、覆盖、摘要、样本、完整性与失败信息。样本从第 1 页起，每页 1–100 行，越界为空；仅读验真内容，字段数和总行数须匹配声明与实物。写入不修改 `artifacts/current.json`、历史产物或既有 `/api/artifacts` 范围，进入研究仍须正常 L1 校验与发布。
