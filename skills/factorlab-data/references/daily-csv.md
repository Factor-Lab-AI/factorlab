# 从本地文件生成 DailyData

以下各块是独立的 UTF-8 CSV，允许 BOM，列名须唯一完整，列顺序可调。表中各一行用于说明格式。运行研究需要覆盖整段窗口。插件从自己所在的业务仓读取文件，`DOMAIN` 与 `CURRENCY` 默认是假设 UTC 工作日、美元的虚构市场，按来源替换。所有时刻使用带时区的 ISO 8601，证券 ID 保持文本，包括前导零。

### data/sessions.csv

```csv
open_at,bar_end,available_at
2025-01-06T09:00:00Z,2025-01-06T16:00:00Z,2025-01-01T00:00:00Z
```

每个交易日一行，键为 `bar_end`。日历公布时刻 ≤ 开盘 < 收盘。当天没有任何报价也要保留交易日。市场有节假日、半日市或夏令时时应使用获准的交易日历及当地时区。

### data/membership.csv

```csv
sid,start,end_excl,available_at
001,2025-01-06T00:00:00Z,,2025-01-05T00:00:00Z
```

键为 `(sid, start, available_at)`。有效区间左闭右开，空结束时刻表示持续有效。按成分变更及其披露建立历史，避免拿今天的成分反推过去。

### data/bars.csv

```csv
sid,bar_end,available_at,open_at,open_available_at,open,close,volume,execution_open,split_ratio
001,2025-01-06T16:00:00Z,2025-01-06T16:03:00Z,2025-01-06T09:00:00Z,2025-01-06T09:00:00Z,40,41.2,1650,40,1
```

- 键为 `(sid, bar_end, available_at)`。开收时刻与日历对应，`open_available_at = open_at`，`available_at >= bar_end`。上例收盘后 3 分钟才可知，在收盘时点计算的因子不能提前使用。
- `open/close` 用一致的初始股本口径。成交用原始每股开盘价 `execution_open`。假设此前无拆股，每 1 股拆成 2 股时 `split_ratio=2`。当日原始开盘 20 对应研究开盘 40，下一交易日若无新拆股则比例为 1，研究价继续沿用调整后的口径。
- 价格和拆股比例须为有限正数，`volume` 为非负整数。缺收盘价可留空。缺开盘报价时省略该证券当日行情行，保留日历。更正收盘或成交量时追加新的可知时刻，保留先前记录，修订共享相同的开盘价、拆股比例及原始开盘成交价。

### data/reports.csv（可选）

```csv
sid,period_end,available_at,net_profit
001,2024-12-31T00:00:00Z,2025-02-03T11:30:00Z,-4500.0
```

键为 `(sid, period_end, available_at)`。实际披露时刻须不早于期末，净利润可负，口径和单位跨期一致。没有财报时省略文件。仅含表头的文件会使发布失败。财报单独发布为 `dataset/<id>_reports/<version>`，声明依赖的因子按可知时刻使用。

## 适配供应商表头

先把源字段映射到上述结构，再让框架校验。若只有列名不同，在 `_read` 校验表头前按表重命名。例如已确认行情的 `ticker` 是稳定证券 ID，`shares` 是成交股数时，可加入以下代码。

```python
if table == "bars":
    mapping = {"ticker": "sid", "shares": "volume"}
    fields = [mapping.get(key, key) for key in fields]
```

单表只有日期和行情时，用日期与权威日历关联得到 `open_at/bar_end`。成分、可知时点、复权和原始成交价需要来源定义。若语义缺失，向数据拥有者确认。保留原文件，在本地业务代码完成转换。

## 在原始 CSV 中定位首个坏字段

出现 `SOURCE_FAILED` 时，先核对文件名、编码、列数、列名和符号链接。下面的命令适用于业务仓已注册的 `production/csv_daily.py`。它只调用读取函数，在本地解析插件给出的表名、物理行号和数值列名，表头算第 1 行。仅将这三项输出到业务仓 `var/acceptance/location.json`。若文件已存在，改用此次验收的独立证据目录并保留原件。

```sh
mkdir -p var/acceptance
.venv/bin/python -I -B - > var/acceptance/location.json <<'PY'
import json
import re
import runpy

def locate():
    try:
        runpy.run_path("production/csv_daily.py")["build"]()
    except ValueError as error:
        match = re.fullmatch(
            r"(bars|reports):([1-9][0-9]*): INVALID_(open|close|volume|execution_open|split_ratio|net_profit)",
            str(error),
        )
        if match:
            table, line, field = match.groups()
            return {"file": f"data/{table}.csv", "line": int(line), "field": field}
    except Exception:
        pass
    raise SystemExit("LOCATION_UNAVAILABLE")

print(json.dumps(locate()))
PY
```

只诊断时，保持输入、业务源码和当前发布不动。适配供应商表头时，报告原始文件中的列名。若命令返回 `LOCATION_UNAVAILABLE`，将本次定位标为未完成；检查表头、列宽或业务插件的错误协议。命令不输出原始数据行或字段值。

## 其他拒绝场景

- `INVALID_DAILY_DATA` 时，按上面列出的键检查重复，统一到 UTC 后再比较时间和修订。检查空表、数值范围、开盘一致性与成分区间。
- `MISSING_REQUIRED_INPUT`、`INSUFFICIENT_SESSIONS`、`INVALID_BENCHMARK` 时，分别核对因子依赖、交易日数量、基准开盘报价。
- 合成回归中保留一次成功发布，分别注入非法成交量、重复键和改写开盘的修订。确认 `run` 拒绝，`artifacts/current.json` 和旧运行保持可核验。恢复合法输入后重新发布。
