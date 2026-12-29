# 在真实 Studio 核验业务产物

## 隔离读取

已有版本排查的首次查询和补充取数都在隔离副本进行。查训练样本、成分退出、历史成本或参数范围时，直接使用[只读诊断命令](../docs/diagnostics.md)。`diagnose.py` 从实际发布的 `strategy_version.rule` 确认获选规则。常规完整复验用 `verify_project.py`。下列命令在业务根执行，`SKILLS` 指向整套技能的父目录。按任务选一条，外部输入逐份追加 `--input`。

```sh
.venv/bin/python -I -B "$SKILLS/factorlab-factors/scripts/read_factors.py" . --run "$RUN_ID" --factor "$ID"
.venv/bin/python -I -B "$SKILLS/factorlab-studio/scripts/diagnose.py" . costs --old "$OLD_ID" --run "$RUN_ID"
```

- 在副本中启动 Studio 才能避开原仓状态文件写入。读取公开表时，`Studio.table` 以每页 100 行和首个总数计算所需页数，核对版本、字段、页号和累计行数。整页结束时不再额外取空页。超出单表预算或出现不一致时整次读取失败。
- 历史推演数据来自已经验证的发布快照，查询仅在专属临时副本执行。不要直接连接原状态库，即使连接使用 `mode=ro`。不要为清理诊断产生的文件而删除原仓中的日志、共享内存或历史记录。

## 页面路径

在启动日志指定的地址使用业务仓的 `/studio/`。参数 `--seconds` 是账户事件间隔，单位是秒。服务会持续运行。只关闭自己启动的临时进程。

1. **数据中心**。核对来源 ID、版本以及 `sessions`、`membership`、`bars`、`execution` 的行数。对照一条合成输入，核实原始开盘与研究价。沿模拟发布向上检查输入摘要。存在财报时还要检查单独的财报库和实际消费它的因子。
2. **RSI 研究 → 新建 RSI 研究**。选择「研究层级」「研究插件」，核对插件名和版本。先固定一个可调参数，其他参数按需要固定，使用脚本角色，计划和预算各为 1。也可用 `/studio/#/research?new=1&legacy=1` 进入脚本或单一人工交接表单，保持自动搜索。点击「启动研究」。进入试验记录，展开指标，查看 `plugin`、`params`、`inputs` 和 `release_sha256`，核对得分、错误和发布。刷新后结果应可回查。
3. **模拟盘 → 新建模拟盘**。从 `/studio/#/books?new=1` 进入，选「历史回放」。核对策略摘要、区间、证券范围、资金、基准、费用与滑点，按原计划「创建并启动」。等待事件进度走到总数，核对净值，再打开「成交与追溯」展开具体成交。成交应能追溯到执行报价和对应决策。最后一个收盘信号可能没有后续开盘，检查未执行原因。
4. **结果采用**。研究任务以当前发布作为输入，在搜索窗口中生成独立候选。根据用户选择修改代码的默认参数以及注册版本，再次执行完整发布。检查 `strategy_version.rule` 和 `strategy_version.signal`。同名集合 `strategy/strategies/...` 可包含多个候选，实际回放采用获选规则。

## 保存与回看

预检和 `--run` 验证会启动临时 Studio。若用户希望在页面继续查看研究或账户，用业务仓本身的 Studio 创建它们，保存项目编号、发布运行编号、任务或账户 ID。按运行隔离的历史记录保存在 `artifacts/state/<运行编号>/`。换到新运行后，当前页面查询旧任务可能返回 `NOT_FOUND`。

回查历史发布先用 `.venv/bin/factorlab verify --run "$OLD_RUN_ID"`。要重看旧任务页面，用停写时保存的完整独立副本，核对原业务源码、配置、输入、框架及锁、发布和私有状态。在副本执行 `run`，确认它复用了指定旧版本及其摘要，再从该副本启动 Studio。保留主业务仓的当前版本和历史索引，禁止手改指针或跨运行搬运账户。

## 同源 HTTP 排查

常规验证直接调用随附脚本。需要定位服务问题时用下列公开入口。所有请求限定本机实际服务地址，不输出会话、令牌或原始业务记录。

- 新客户端先 `GET /api/session`，将响应 Cookie 保存在内存。接下来带 Cookie 请求 `GET /api/studio/options`，比对 `project_id`、`run_id`、`releases` 和 `catalog`。根页面加载本身不会建立 API 会话。
- 写请求还须携带该响应指定的 `csrf_header: csrf_token`、与实际地址一致的 `Origin` 和 `Content-Type: application/json`。请求体包含 `action`、`command_id`、`payload`。每个不同命令使用独立的幂等键。响应丢失时先查记录，重试相同命令使用同键同参。
- 研究写入 `POST /api/studio/jobs`。下面这条合成任务适用于 starter。单次测试预算为 1。根据 `catalog` 替换层级、插件和参数。用回执中的任务 ID 读取 `GET /api/studio/jobs/<任务ID>`。该 ID 与业务仓发布运行编号分别使用。

  ```json
  {
    "command_id": "example-drift-3",
    "action": "start",
    "payload": {
      "name": "Drift 3", "layer": "L2", "dataset": "project",
      "generations": 1, "iterations": 1, "candidates": 1,
      "patience": 0, "min_delta": 0.0, "budget": 1, "seed": 7,
      "profile_id": "", "params": {"plugin": "drift", "lookback": 3}
    }
  }
  ```

- 从 `GET /api/studio/plans` 选与 S 发布摘要一致的计划。将该计划的字段连同 `name`、`mode="replay"`、`frequency="1d"` 作为 `payload` 向 `POST /api/studio/books` 提交 `start`。用回执查询 `GET /api/studio/books/<账户ID>`，直到账户自然停止并满足 `seq == event_count`。
- `/api/trace?release_sha256=<B摘要>` 提供发布血缘。`/api/artifacts/table?release_sha256=<摘要>&table=<表>&page=1&page_size=100` 提供公开数据，按 `total` 翻页。策略查 `strategy_version`，模拟查 `fill` 和 `nav`。核对每个 `fill_id` 的声明和实际成交，比较 `decision_id` 及 `row_trace.complete`。本地私有模型状态由业务仓执行重载测试。

## 常见问题

| 观察或错误码 | 下一步 |
| --- | --- |
| `SOURCE_FAILED`、`INVALID_DAILY_DATA` | 检查是否逐一传入所需输入。核对字段、数值、重复键、可知时点、开盘事件和修订。 |
| `INSUFFICIENT_SESSIONS`、`INVALID_BENCHMARK` | 用交易日数重算窗口尾部，核对基准证券的开盘报价。 |
| `MINING_FAILED`、`TRAINING_FAILED` | 按注册表逐个核对输入与输出。增加特征后，检查所有注册模型能否接受同一组特征。 |
| `NO_RUN`、`PROJECT_CHANGED`、`INPUT_CHANGED`、`RUN_MISMATCH` | 对照当前代码、锁、生产输入和 `run` 回执。重做预检，成功后发布新运行并重启对应实例。 |
| `INVALID_PLUGIN`、`INVALID_PARAMS`、`INVALID_SEARCH_SPACE` | 核对注册 ID、默认值和候选类型、参数名及组合数。对照当前 Studio 的 `catalog`。 |
| `EVALUATION_FAILED`、`NO_SCORE` | 缩小到对应插件和参数。查有效样本、横截面差异、历史长度、标签成熟及缺值原因。 |
| `WRONG_STRATEGY`、`PLAN_MISMATCH` | 对照实际获选规则与上游信号。核实采用的参数、成本与基准已写入完整发布。 |
| `SESSION_REQUIRED`、`CSRF_REJECTED` | 在同一来源和同一 Cookie 会话中重新取得会话信息。 |
| `STUDIO_BUSY`、`PORT_UNAVAILABLE` | 单个运行只有一个 Studio 写入者。确认占用者。其他服务占用端口时换端口。 |
