# L6 本地管理端契约（`factorlab.web.six`）

`create_app(root, controller) -> FastAPI`

- `root`：发布物集合目录（P0 布局 `root/<kind>/<name>/<version>/{manifest.json,artifact.sqlite}`），只读；每次请求按清单校验并发现版本。
- `controller`：注入的本地模拟端口。`status() -> dict`，`command(action, payload, command_id) -> dict`；动作仅 `start/pause/resume/stop`。
- 本包只依赖标准库、FastAPI/Starlette 与共享 P0 `factorlab.io.artifacts`，不导入旧 `factorlab.web` 实现或其他业务层。

## 页面与 API 路由

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 中文本地操作页（六个工作区：数据/因子/模型/策略/模拟/任务与追溯） |
| GET | `/static/{file}` | 本地静态资源（`index.html`、`app.js`、`style.css`） |
| GET | `/api/session` | 建立/复用本地会话；返回 `csrf_token`、`csrf_header`、`operator=local`、`polling_ms` |
| GET | `/api/workspaces` | 六个工作区计数、名称、版本与诊断列表（不含绝对路径） |
| GET | `/api/artifacts` | 版本列表分页与过滤：`kind,name,version,release_sha256,page,page_size` |
| GET | `/api/artifacts/detail` | 公开清单详情：`release_sha256` 或 `kind+name+version`（不接受隐式最新版本） |
| GET | `/api/artifacts/table` | 公开表分页：版本选择器、`table,page,page_size,columns`（仅清单声明表/列） |
| GET | `/api/simulation/status` | 归一化后的模拟状态 |
| GET | `/api/simulation/commands` | 命令审计分页：`page,page_size`（新→旧） |
| POST | `/api/simulation/commands` | 受限命令：`{command_id, action, payload}`，幂等键重放返回原回执；同键异参 409 |
| GET | `/api/trace` | 版本血缘：接受 `release_sha256` 或 `kind+name+version` |
| GET | `/api/trace/fill` | 成交追溯：`fill_id` 或 `fill_index` 二选一 |

JSON 错误统一为 `{"code": "...", "message": "中文说明"}`（部分错误附加 `reason`）。主要状态码：401（会话）、403（来源/CSRF/Host）、404（版本/表/成交）、409（版本歧义/幂等键冲突）、413/415/422（请求/命令/查询校验）、502（控制器异常或回执无效）、503（发布物不可读）。

## 安全与幂等

- 仅允许本机 Host（`127.0.0.1`/`localhost`/`[::1]`，测试客户端 `testserver`），禁用 OpenAPI/文档与 CORS。
- 本地会话 Cookie：`fl6_session`，`HttpOnly; SameSite=strict; Path=/`；`/api/*` 非 `/api/session` 均须会话。
- 写请求必须同时满足：同源 `Origin`（缺失时校验 `Referer`）、`Sec-Fetch-Site` 非跨站、`X-CSRF-Token` 与当前会话一致、`Content-Type: application/json`（请求体上限 1 MiB）。
- 仅四个受限动作；`start` 必填 `strategy, initial_cash, symbols, start, end_excl, frequency, benchmark`，可选 `fee_bps, slippage_bps, currency, account, expected_revision`；`pause/resume/stop` 仅允许 `account, expected_revision`。
- `strategy` 必须是安全相对路径（禁止绝对路径、`..`、反斜杠、协议与空白控制字符）；`symbols` 为非空字符串数组且无业务数量上限；时间接受日期或带时区 ISO，要求 `start < end_excl`。
- 幂等：以 `command_id` + 请求内容摘要去重；成功/拒绝回执（`ok: true/false`）按原样重放且不重复调用控制器；同键异参 409；控制器异常/无效响应返回 502 且不缓存。
- 发布物扫描不跟随符号链接，拒绝 `artifact.sqlite` 符号链接或逃逸发布目录，只读打开校验后的快照。

## `controller.status()` 期望数据格式

```json
{
  "account_id": "acc-1",
  "state": "running",
  "revision": 3,
  "seq": 12,
  "last_event_at": "2026-01-08T21:00:00.000000Z",
  "initial_cash": 100000.0,
  "cash": 44998.0,
  "nav": 101234.5,
  "total_return": 0.012345,
  "positions": {"AAA": {"quantity": 100, "last_price": 101.0, "market_value": 10100.0}},
  "fills": [{"fill_id": "f-001", "at": "...", "sid": "AAA", "side": "buy", "quantity": 10, "price": 100.0, "fee": 1.0, "decision": "...", "target_id": "...", "row_trace": {"complete": true}}],
  "orders": [],
  "nav_history": [{"at": "...", "nav": 100000.0, "benchmark": 100.0}],
  "tasks": [{"task_id": "task-1", "state": "running", "updated_at": "..."}],
  "config": {"strategy": "strategy/top2/v1"}
}
```

- 无活动账户可返回 `{}` 或仅空字段；响应固定输出 `active` 布尔与上述字段（缺省为 `null`/`{}`/`[]`，`tasks` 缺省 `[]`），并剔除未知顶层字段；非有限数值归一为 `null`。
- 版本追溯字段：`strategy_sha`、`refs`、`decision`、`target_id` 在顶层归一化输出；`fills/orders/nav_history` 中的 `decision`、`target_id`、`row_trace` 等字段原样保留。
- 控制器命令成功回执示例：`{"ok": true, "command_id": "...", "action": "start", "state": "running", "revision": 4, "status": "accepted"}`；失败：`{"ok": false, "error": "STALE_REVISION"}`。API 包装为 `{"command_id", "action", "replayed", "receipt"}`（HTTP 200，重放时 `replayed=true`）。
- 非 `start` 按钮发送 `{"account": status.account_id, "expected_revision": status.revision}`（有值时）。

## 追溯数据格式

- `GET /api/trace`：`{root, nodes:[{release_sha256,kind,name,version,available,depth}], edges:[...], missing:[...], artifact:{...}}`；节点按 BFS 顺序，缺失上游以 `available=false` 占位并进入 `missing`。
- `GET /api/trace/fill`：`{fill_id, fill_index, fill, stages:{decision,prediction,factor,dataset:[{stage,source,release_sha256,kind,name,version,available}]}, lineage, lineage_complete, row_trace, unresolved, missing, complete}`。
  - `lineage_complete` 保持原血缘完整性语义（四层均非空、无未解析引用、无血缘缺失）。
  - 若成交带 `row_trace`，整体 `complete` 还要求 `row_trace.complete === true`；前端同时显示血缘与行级追溯结论及 `row_trace` 内容。

## 页面示例与操作

- 「模拟」页提供 `填入首条联调样例`：预填 `strategy/demo_strategy/v1`、初始资金 `100000`、`B,C,D`、`2025-04-25` 至 `2025-05-28`、`1d`、基准 `B`、`fee_bps=3`、`slippage_bps=2`，其他策略可直接编辑输入。
- 「预检」仅在浏览器校验并展示载荷；「开盘/暂停/恢复/停止」走同一命令端点，提交中禁用按钮，网络结果未确认时保留同一 `command_id` 供重试。
- 模拟页展示状态卡片、净值/基准 SVG 折线图、成交/持仓/订单表、`strategy_sha`/`refs`/`decision`/`target_id` 与配置；成交行可跳转「成交追溯」。工作区版本切换使用请求序号与 `AbortController` 清空/丢弃过期响应，表分页与空态/失败态/重试齐备。
