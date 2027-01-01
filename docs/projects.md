# 从合成样例到业务项目

[框架首页](../README.md) · [协议约束](contract.md) · [业务端口](../factorlab/api.py) · [建仓技能](../skills/factorlab-init/SKILL.md)

## 项目入口

使用 factorlab-init 建仓后，在根目录执行 `./start.sh` 就可启动同源后台和 Web，默认地址为 `http://127.0.0.1:8131/studio/`。脚本总是从自身目录读取项目和 `.venv`，无需先激活环境。从其他目录启动可以用 `"/path/to/my lab/start.sh" --port 8147`。按 Ctrl+C 停止。端口占用时更换端口即可，脚本不会终止已有进程。仅用 `factorlab init` 创建的骨架同样包含脚本，需要先按新仓 README 安装依赖并完成首次运行。

根目录同时提供可执行的 `./update-framework.sh` 用于框架升级：停服后运行 `./update-framework.sh --wheel PATH [--offline]`，只接受本地 wheel 与同目录 `<wheel>.sha256` 摘要（摘要是完整性核对，不是签名），拒绝同版本或降级，自动备份到 `.factorlab/backups/` 并在失败时回滚。`./update-framework.sh --help` 可直接查看中文用法（不依赖项目文件、`.venv` 或 Python）。脚本按自身目录定位项目根，可从任意 cwd 用绝对或相对路径调用，相对 `--wheel` 按调用者当前 cwd 解析为绝对路径。升级后先运行 `.venv/bin/factorlab check`，确认后再自行运行 `.venv/bin/factorlab run`，然后可继续用 `./start.sh` 启动 Studio；脚本不改模型开关，也不自动运行。历史运行需使用备份中的旧环境和旧 wheel 核对。详见[产物、恢复与升级](#产物恢复与升级)。

普通项目默认允许模型调用。查看模型和保存配置不触发调用。外部模型对话中可先「查看范围」，点击发送或按 Enter 只授权本轮。试调和启动自动研究仍需另外确认。禁止调用时可设 `FACTORLAB_ENABLE_MODEL_CALLS=0` 启动项目。内置 demo 不开放真实模型。

每个项目有独立的 `factorlab.toml`。`project_id` 是建仓时生成的标识，保留它才能继续核对已有的运行和账本。新研究项目用 Skill 新建，随后只复制需要复用的业务源码和配置。不要在两个运行中的项目之间共享可写目录。

```toml
[[factors]]
id = "drift"
version = "1.0"
module = "drift"
search = { lookback = [5, 3, 8] }
```

这段声明加载 `factors/drift.py` 的 `build()`。同层 ID 唯一，`module` 为单个文件名，省略扩展名。插件的 `name` 和 `version` 必须与声明一致。项目不会从全局注册表补齐漏填的业务插件。改动算法时同步更新插件与声明的版本。

| 声明 | 模块所在目录 | `build()` 返回类型 |
| --- | --- | --- |
| `[source]` | `production/` | `DailyData` |
| `[[factors]]` | `factors/` | `FactorPlugin` |
| `[[models]]` | `models/` | `ModelPlugin` |
| `[[strategies]]` | `strategies/` | `Rule` |

只运行你信任的项目。`check` 会加载模块和构造插件，`run` 还会执行生产者。插件是本机 Python 代码，事件时间过滤和路径检查无法隔离恶意代码。业务模块应保持自包含。额外工具库应作为带版本和摘要的依赖安装并更新锁。不要依赖当前目录、系统时钟或未登记的本机脚本。框架指纹覆盖声明的配置、锁和直接注册的文件，无法推断运行时任意打开的文件。

## 生产行情和财报

[样例生产者](../factorlab/starter/production/prices.py.in) 提供完整字段。`DailyData` 接收业务层已经校准好的行。`domain` 包含 `market`、`id_space`、`universe`、`calendar`、`timezone`，币种用三个大写字母。日历示例为 `WEEKDAYS`，有节假日的市场应提供真实交易日序列和匹配的交易所日历。所有时刻使用带时区的 ISO 格式，框架保存为 UTC。

| 集合 | 字段和约定 |
| --- | --- |
| `sessions` | 每个交易日一行。`available_at ≤ open_at < bar_end`，保留缺价日 |
| `membership` | `sid`、`start`、`end_excl`、`available_at`。结束为空表示开放区间 |
| `bars` | `sid`、`bar_end`、`available_at`、`open_at`、`open_available_at`、`open`、`close`、`volume`、`execution_open`、`split_ratio` |
| `reports` | 可省略或为 `None`。提供时含 `sid`、`period_end`、`available_at`、`net_profit`，发布为单独的库 |

`open` 和 `close` 使用统一初始股本口径，单位为每股本币。`close` 允许为空。`volume` 是非负整数。执行使用原始开盘价 `execution_open`，开盘可知时刻等于开盘时刻。`split_ratio` 为新旧股数比，没有拆股时填 1。修订不能改写已经发生的开盘事件。框架从校验后的行情生成独立的 `execution` 表，同一交易日每只证券只保留一笔开盘报价。表中 `bar_end` 标识所属交易日，`available_at` 使用开盘可知时刻。成交和研究行情分别切片，收盘迟到不会抹去已经可用的成交价。保留修订行并据实填写可知时刻。缺少报价时保留交易日，不编造成交价。

## 计算接口

从 `factorlab.api` 导入下列对象。业务算法只消费调用传入的投影。每折、每个用途的临时 Parquet 由框架维护。

- [因子](../factorlab/starter/factors/drift.py.in) 声明 `requires`。可选输入有 `bars`、`membership`、`sessions` 和 `reports`。`compute(data, signals, params)` 每次只接收一个信号时点和当时可见的行副本。业务因子声明 `bars` 后，可使用日行情的开收价和来源提供的成交量。每个结果含 `name, sid, signal_at, available_at, value, reason`，缺值保留原因。示例声明 `sessions`，用连续六个交易日的可见收盘价计算五期收益。即使某天没有任何成员或报价，也要保留该日的位置。窗口不完整时返回 `INCOMPLETE_WINDOW`。内置 `MOM_20` 在有日历时也按交易日计数，缺价返回 `MISSING_INPUT`。默认使用和显式注册该内置算子时，发布定义都会记录此次日历依赖。同名业务实现按自己的 `requires` 取数。缺价行只为当时已经知道的有效成员补齐，未来新增或更正的成员资格不影响过去的因子。只需要行情时无需建立空财报库。
- [模型](../factorlab/starter/models/regression.py.in) 的 `fit(samples, features, params, context)` 接收折内标签已成熟的样本，返回 `FrozenModel` 或仅含有限 JSON 值的对象。自有状态通过 `state_format` 指定版本。使用 `FrozenModel` 时保留 `features` 的原始顺序，返回的特征名及顺序必须与输入完全一致。`predict(state, rows)` 每次只处理同一信号的截面，不含答案。返回 `sid, signal_at, score, reason`。`entity_kind` 为 `security` 或 `market`。选股策略使用前者，输出名称可自定义。
- [策略](../factorlab/starter/strategies/leaders.py.in) 的 `decide(visible, params)` 读取可见的证券和分数，返回 `{sid: weight}`。只做多，权重和不超过 1。样例按分数选前两只并等权分配。框架按事件推进，在决策后才允许成交。

要验证自定义模型的重载，可用项目自己的 `build()` 构造插件，把已校验模型发布中某一折的 `model_state.state_json` 交给 `model_from_json(text, registry={plugin.name: plugin})`，再用相同顺序的特征调用 `plugin.predict(state, rows)`。每条预测带有对应的 `state_sha256`。不要把 pickle 或秘密放入模型状态。

## 窗口与成本

`configs/research.toml` 使用从 0 开始的交易日序号。区间右端不含。样例以 `[5, 28)` 提供初次拟合候选样本，`[28, 40)` 比较，决策折重新拟合后在 `[41, 55)` 输出，后面留结算时段。标签从信号后的下一个交易日开盘开始，持有 `horizon` 个交易日。L2、L3 以冻结日历中的 `open_at` 排定入场和退出。缺入场价记 `MISSING_ENTRY`，缺退出价记 `MISSING_EXIT`，都保留原定开盘时刻。持有期中间的空白交易日照常计数。未到退出日、未成熟或缺价的标签不进入训练样本。`features` 可选 `factor:因子ID`、`d1:open`、`d1:close`、`d1:volume`。`signal` 为 `model:模型ID`。

`configs/replay.toml` 指定 `initial_cash`、`fee_bps`、`slippage_bps`、`benchmark`。基准须有对应价格，1 bp 为万分之一。买入滑点上调执行价，卖出下调，手续费按成交金额计收。举例，初始现金 1,000，目标权重 0.5，价格 100，费用 10 bp，无滑点且每手一股。买入 5 股后现金 499.50，下一决策清仓并以 110 卖出，现金 1,048.95。

## Studio 与回放

完整运行成功后执行 `.venv/bin/factorlab studio`。入口默认为 `http://127.0.0.1:8131/studio/`。界面上的 RSI 指研究任务的递归改进流程。建仓样例的因子是价格收益率。

可选的团队研究从「模型与角色」复制默认分工，也可套用团队模板。在研究表单中更改只影响本次任务。详见[配置通道、模型、强度与调用上限](models.md)。

1. 在数据中心核对版本和来源。工作台的回放曲线来自当前运行的模拟归档。
2. 在研究页选择层级，用[从假设生成](hypotheses.md)设计新插件，或点「已有插件」选择已登记的实现。`search` 只公开声明的离散候选，值类型与插件默认值一致，且必须包含默认值。固定某项后其余项可继续搜索。自动任务的实际试验次数取预算和计划次数的较小值，不能超过可用组合数。默认用固定种子枚举，手动交接仅接受已声明参数及可选备注。
3. 每个研究任务锁定当前上游版本，只在搜索窗口评估。结果不会自动替换当前运行。采用候选后修改业务代码或配置，再显式执行 `run`。
4. 在模拟盘页创建账户。历史回放按事件推进，逐日模式按本地交易日推进已冻结的事件，不连接券商。不同账户使用独立账本，可暂停、恢复和停止。停止后可复制为新账户。

浏览器只通过同源 API 与事件流操作。命令携带会话、CSRF 令牌、幂等键和对应修订号。结果未知时先查操作记录，保持原参数和同一幂等键重试。更换项目、激活新运行或修改已绑定代码后，重启服务以加载新快照。

## 产物、恢复与升级

```text
artifacts/
  current.json                 当前运行和历史回执摘要
  preferences/studio.sqlite    项目配置、偏好和历史版本
  logs/                        受管的滚动诊断日志
  runs/<run_id>/
    receipt.json               项目、配置、输入、文件清单和版本
    published/                 独立 SQLite 与 manifest.json
      dataset/                 行情、成员、交易日及可选财报
      factor/                  因子值、定义、评价和选择
      model/                   特征顺序、状态、逐折预测和评价
      strategy/                决策及指向回放的引用
      simulation/              成交、净值、请求与报告
    slices/                    按层和用途隔离的工作集
    private/                   运行内部状态
  state/<run_id>/              研究队列、搜索结果和模拟账户
```

同一项目的相同输入只复用核验通过的版本。重新执行生产者用于确认输入摘要。发布中断后可用原配置再次 `run`，只接受有发布记录且摘要匹配的完成目录。无法确认的目录保留原状。备份时先停止 Studio 与写入，保留项目源码、锁、可信 wheel 及摘要、`current.json`、`preferences/` 和所需的完整运行与状态目录。[诊断日志](diagnostics.md)按 100 MB 或 7 天滚动清除，不用于重建偏好、账户或授权。单个 `artifact.sqlite` 和 `manifest.json` 可单独读取，但全链核验和续跑需要相应祖先。

使用 `factorlab-init` 的项目由 `pyproject.toml`、`requirements.lock` 和 `framework-wheel.sha256` 锁定，wheel 保存在本地忽略的 `.factorlab/`。新环境按业务仓 README 重建。不要在已有仓重跑初始化命令。

升级框架时先停止 Studio 和所有写入进程，在项目根运行 `./update-framework.sh --wheel PATH [--offline]`。脚本只接受本地 wheel 与同目录的 `<wheel>.sha256` 摘要文件并核对两者一致（摘要是完整性校验，不是签名），拒绝同版本或降级，只允许严格升版；升级前自动备份到 `.factorlab/backups/`（含旧环境与旧 wheel），失败会回滚，修复问题后可再次运行。成功后先按业务仓 README 运行 `.venv/bin/factorlab check`，再由使用者自行执行 `.venv/bin/factorlab run` 生成新的运行，之后可用 `./start.sh` 启动 Studio；脚本不修改模型调用开关，也不自动运行。当前项目环境中的框架版本过旧、不支持自动升级（无法导入 `factorlab.update_framework`）时，按业务仓 README 的“新环境恢复”手动换装已核对的新 wheel；该手动步骤与脚本等价，同样先停服、保留旧环境和快照、核对新版本、wheel、依赖锁与插件协议。跨框架版本的历史校验必须使用备份中的旧环境和旧 wheel，不要用升级后的环境验证旧运行。

| 错误码 | 处理 |
| --- | --- |
| `TARGET_NOT_EMPTY`、`TARGET_BUSY` | 核对目标与已有进程，保留用户文件 |
| `WHEEL_UNVERIFIED`、`WHEEL_MISMATCH`、`FRAMEWORK_MISMATCH` | 核对可信摘要、安装版本、项目声明与本地 wheel |
| `INVALID_LOCK`、`DEPENDENCY_MISSING`、`DEPENDENCY_MISMATCH` | 使用确切版本且带 SHA-256 的依赖锁。核对回执中 `environment` 记录的 Python 完整版本与各依赖版本，按原锁和原构建恢复环境 |
| `PLUGIN_MISMATCH`、`INVALID_PLUGIN`、`INVALID_SEARCH_SPACE` | 检查注册 ID、版本、签名、可用输入与参数 |
| `MISSING_REQUIRED_INPUT`、`INVALID_DAILY_DATA` | 检查生产数据与插件依赖 |
| `RUN_CORRUPT`、`UNINDEXED_RUN` | 保留现场，从已确认的完整备份核对，禁止手改指针或补签 |
| `PROJECT_CONFLICT`、`PROJECT_CHANGED` | 停止旧服务，在正确的项目目录确认修改并重跑 |
| `STUDIO_BUSY` | 同一运行已有 Studio 占用单写锁。先关闭旧服务，换端口无法启动第二个写入者 |
| `PORT_UNAVAILABLE` | 用 `--port` 选择空闲回环端口 |

### 停服恢复一条旧来源定义

适用于[旧来源定义恢复契约](contract.md#旧来源定义恢复)指定的旧 wheel。以下命令在普通业务项目根运行，也可用 `--project DIR` 指明同一实际根。使用该项目自己的解释器和可信框架源码。先关闭 Studio 与所有写者，备份完整项目、原环境、wheel 和锁。不要移动、克隆或重建项目根，不要改动旧运行或旧状态库。

1. **换包前**用原环境核验并生成见证。将第二条命令中的路径替换成已审阅的新框架源码路径。将输出独立保存在项目外可信位置，按来源 ID 和 unit 选择一条，保留其 `preview` 命令。没有见证时请停止，不能事后从旧库补发。

   ```sh
   .venv/bin/python -I -m factorlab verify
   .venv/bin/python -I /path/to/framework/factorlab/production/restore_source.py --prepare
   ```

2. 在同一项目停服后用 `./update-framework.sh --wheel PATH [--offline]` 换装已核对的新 wheel：脚本只接受本地 wheel 与同目录 `<wheel>.sha256` 摘要，拒绝同版本或降级，升级前自动备份旧环境与旧 wheel 到 `.factorlab/backups/`，失败会回滚，修复后可再次运行。若当前环境过旧、不支持自动升级，则按业务仓 README 的“新环境恢复”手动换装（与脚本等价：同步更新 `.factorlab/` 内的包、`framework-wheel.sha256`、版本声明和适用的依赖锁），并保留旧环境备份。确认业务代码和输入可信，再运行以下命令。新运行独立保存；历史运行和旧来源见证必须使用备份中的旧环境和旧 wheel 核对，旧运行继续按原框架验证，不要用升级后的环境验证旧运行。打开 Studio 初始化新状态库，随后按 Ctrl+C 关闭。

   ```sh
   .venv/bin/python -I -m factorlab check
   .venv/bin/python -I -m factorlab run
   .venv/bin/python -I -m factorlab verify
   ./start.sh
   ```

3. 执行留存的 `preview` 命令。核对新旧运行 ID、来源、脚本摘要和天数单位，`calendar` 表示自然日，`sessions` 表示交易日。取消时到此停止。确认恢复时只执行预览返回的完整 `confirm_command`，包含 `--confirm --target`。命令格式如下，占位参数均使用输出原值。

   ```sh
   .venv/bin/python -I -m factorlab.production.restore_source --from-run OLD --source-id ID --proof PROOF
   .venv/bin/python -I -m factorlab.production.restore_source --from-run OLD --source-id ID --proof PROOF --confirm --target TARGET
   ```

4. 回执丢失可重试原确认命令。遇到 `RESTORE_INIT_REQUIRED`，先启动当前 Studio 一次并关闭。遇到 `RESTORE_REJECTED`，检查是否停服、版本与见证是否一致、是否有写者或副文件、目标是否变化。勿删除副文件或编辑回执。目标变化后重新预览，无法证明旧状态连续时停止。恢复后重新打开数据中心核对未采集定义和原下载内容。如需项目脚本，另行预览完整代码、来源、依赖与联网要求并显式确认转存。恢复与转存都不执行采集。

参数来源与 `--help` 一致。预览的 `--from-run`、`--source-id`、`--proof` 分别来自升级前同一条 `--prepare` 输出的 `from_run`、`source_id`、`proof`。确认的 `--target` 只取自当前预览输出的 `confirm_command`。同一目标的并发请求可能因锁忙被拒绝，停写后重试原命令可取回已提交的回执。

**硬中断后发现副文件时先停止恢复。** 关闭 Studio 和写入进程，保留数据库与同目录的 `-journal`、`-wal`、`-shm` 等全部副文件，整组备份并保持文件名和相对位置。不要删除、拆分或手工拼接，也不要用空库覆盖。若涉及当前目标库，先由维护者在隔离备份副本上用匹配版本的 SQLite 正常打开，验证自动日志恢复和完整性。确认备份可用后，才在授权下对原目标库执行同样的正常恢复并关闭。确认完整性检查仅返回一条 `ok`、无残留副文件，再核对当前运行、来源及回执。已提交则无需再导入，未提交则重新预览。若涉及旧库、见证不匹配、恢复失败或副文件仍在，保留现场并停止，交由维护者核查，不得修改旧库来绕过见证。
