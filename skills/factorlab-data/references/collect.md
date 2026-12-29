# 从网页或定时批次更新日线

这两种入口都把获准的数据整理成 [CSV 日线快照](daily-csv.md)。交易日历与成分来自用户提供的独立文件。业务仓用 [csv_daily.py](../assets/csv_daily.py) 读取本地表，计算因子、训练和模拟时沿用同一份输入。

## 先选动作

- 用户给了静态 CSV，直接按字段映射接入。
- 用户提供合成 HTML 行情表，先在本机抓取并校验，再从落地文件发布。
- 用户要求收盘后再更新，按收盘时间和延迟设置触发点，传入一次当前时刻。每次命令执行后退出。
- 用户只要求核查时，在业务仓根直接使用 Skill 中的脚本，或在受控副本验证。已授权把工具交付到业务仓时，复制下表指定的两个文件到 `production/`。它们独立于计算插件，`[source]` 只注册读取 CSV 的模块。

| 任务 | 入口 | 同目录依赖 |
| --- | --- | --- |
| 收集网页 | [fetch_web.py](../assets/fetch_web.py) | [snapshot.py](../assets/snapshot.py) |
| 处理定时批次 | [refresh_once.py](../assets/refresh_once.py) | [snapshot.py](../assets/snapshot.py) |

直接执行 Skill 内资产时，以当前工作目录为业务根。复制到 `production/` 后，入口以自己的上级业务仓为根。配置、文件参数都相对业务根。使用该仓安装的 Python 3.11+ 环境。

## 在临时服务退出后独立复跑

以下两份完整测试面向已有 `production/csv_daily.py` 的业务仓。先设置 `ASSETS` 为本 Skill 的 `assets/` 目录。只复制本次功能的测试，已有同名文件时另选一个以 `test_` 开头的文件名。用户只要诊断时不要写入业务仓。

| 要新增的能力 | 在安装采集模块前选用的测试 |
| --- | --- |
| 从表格首次采集 | [网页回归](../assets/fetch_web_regression.py)　`cp "$ASSETS/fetch_web_regression.py" tests/test_web_snapshot.py` |
| 按计划更新和重试 | [时钟回归](../assets/refresh_once_regression.py)　`cp "$ASSETS/refresh_once_regression.py" tests/test_refresh_snapshot.py` |

1. 两份测试均会创建私有的日历、成分和一条原收盘，用已安装的 CSV 插件读取。此时执行 `acceptance.py red`，应能看到实际读到的收盘为 `[20.5]`，预期多出修订值 `21`。检查断言中的 `revised close`，只报缺少脚本、连接失败或导入错误不算有效 Red。首次网页采集前若用户仓尚无行情文件，原仓保持原状。
2. 再复制相应入口和 `snapshot.py`，用用户授权的真实配置在业务仓执行采集，保存回执。运行 `acceptance.py publish` 时传入业务插件读取的实际 CSV。需要核对用户行情的行数、成交口径或报告修订时，在已落地的快照上另加断言。
3. 网页单测会自建本机临时表，换价后复读，再确认坏页和重定向不能污染旧快照。单测结束自动关闭服务。时钟单测使用独立目录，多次命令共享该次测试的状态，验证坏批次修正和跨进程防重。不要把启动它们的临时端口、用户的 `web.json` 或上次的状态写入测试。
4. 保留真实采集记录，在新副本用业务解释器运行两次 `-I -B -m unittest discover -s tests`。比对快照与历史版本不变，确认离开原站点仍可回归。测试副本由 Skill 准备，原仓不能直接执行整套模板测试。

## 从表格抓取行情

将用户指定的地址和表格 ID 写入 `data/web.json`。下面的端口由本地测试服务实际分配，使用时换成获准的端口和路径。

```json
{"url":"http://127.0.0.1:8188/market/prices.html","table_id":"prices"}
```

用 `.venv/bin/python -I -B production/fetch_web.py --config data/web.json --output data/bars.csv` 发起一次 GET。成功返回行数 `rows` 和 `sha256`，按要求将原始标准输出保存到证据目录。若只做诊断，改用 Skill 目录下 `assets/fetch_web.py`，不向业务仓复制代码。遇到错误保留原始标准错误与退出码。

- 此模板适用本地合成服务，只接受 `http://127.0.0.1:显式端口/普通路径`。传输仅支持未压缩的 UTF-8 HTML，要求 `Content-Type: text/html; charset=utf-8`，总抓取限时 5 秒，最大 2 MiB。拒绝重定向、查询串和外部主机。处理已获准的其他来源时，先明确允许访问的地址和字段，再用同结构的本地页面做回归。
- 解析唯一匹配 ID 的表格。表头放在 `thead` 的单行 `th` 中，数据放在 `tbody` 的 `td` 中，要求标签完整且列数一致。按列名读取，列序可调，解码 HTML 实体并去掉单元格边缘空白。保留证券 ID 的前导零。表格需使用 [bars 列名](daily-csv.md)，单元格为普通文本。
- 正例用不同的无关表作干扰，观察目标表实际请求和行数。反例包括表缺失、重复列、坏成交量、重定向及响应中断。比较失败前后目标文件的字节和修改时间，核对 `artifacts/current.json` 保持原样。
- 同一证券的收盘修订按不同 `available_at` 分行。单个开盘只产生一个 `execution`，例如三只证券各两个交易日且有一次修订时，预期 7 行行情、6 个开盘。

## 按交易时钟刷新

核实计划时只调用公开接口。可在业务解释器中执行下面的检查，无需读取框架源码。

~~~python
from datetime import datetime, timezone
from factorlab.production import parse_refresh

close = datetime(2025, 4, 7, 16, 0, tzinfo=timezone.utc)
due = parse_refresh("session_close+15m").scheduled_at(close)
assert due == datetime(2025, 4, 7, 16, 15, tzinfo=timezone.utc)
~~~

把计划写入 `configs/refresh.json`，把确认过的完整新行情放在 `data/incoming.csv`。一份配置描述一个交易日。交易所当地收盘时间须依据业务日历按日传入，包含 UTC 偏移。

```json
{
  "enabled": true,
  "refresh": "session_close+15m",
  "session_close": "2025-04-07T16:00:00Z",
  "input": "data/incoming.csv",
  "output": "data/bars.csv"
}
```

```sh
.venv/bin/python -I -B production/refresh_once.py --config configs/refresh.json --now 2025-04-07T16:15:00Z
```

`factorlab.production.parse_refresh` 支持收盘加正整数分钟、小时或日，单位为 `m`、`h`、`d`。按 UTC 比较同一时刻，示例中的到期时间也可写为 `2025-04-08T00:15:00+08:00`。使用受控时钟验证单次触发。此工具只执行当前一次检查，无后台进程。

| 测试动作 | 标准输出的 status | 目标文件 |
| --- | --- | --- |
| `enabled=false` | `disabled` | 保留 |
| 传入比到期早一秒的时间 | `pending` | 保留 |
| 到期或稍后传入有效批次 | `updated` | 原子替换，返回行数和摘要 |
| 新进程重试同一已完成收盘或更早收盘 | `duplicate` | 保留，不重复写入 |

每个输出文件在 `var/refresh/` 下独立记录已完成收盘。写入前校验交易日历、可知时间、主键、历史覆盖、开盘与拆股口径。一次只有一个写入者。进程中断留下的待确认回执由下一次命令对照实际输出摘要恢复。失败批次保留旧文件和同刻重试机会。若用户另交修正文件，保留原始输入，在新配置中指向修正副本，按相同到期时刻复验。

## 故障排查与交接

- `INVALID_VOLUME` 表示成交量必须是 1 至 19 位 ASCII 十进制数字，数值在 0 到 2⁶³−1。定位到字段即可，勿回显私有值。
- `WEB_FETCH_FAILED` 时核对本机 URL、响应格式、表格结构和字段映射。`REFRESH_FAILED` 时检查启用开关类型、时区、收盘、日历、输入及既有历史。`INVALID_ARGUMENTS` 时检查选项及参数数量。
- 两个入口只写快照和必要的刷新状态。正式研究要按本 Skill 的验收顺序另行完成。给 Studio 检查工具传入实际由 `csv_daily` 读取的 `data/sessions.csv`、`data/membership.csv`、`data/bars.csv` 与可选财报。中间文件和抓取配置留在采集环节。
