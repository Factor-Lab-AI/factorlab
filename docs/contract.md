# FactorLab 独立工程契约 v1

本地框架的责任是运行和保存研究。每个业务仓自行声明生产、因子、模型、策略与配置，独占自己的发布物和模拟账户。首个版本以日频合成样本验收。现有业务仓不切换依赖，不读写真实行情、旧账户、私有研究结果或封闭数据。首版不提供实盘或独立样本外业绩认证。

## 交付与建仓

- Python 3.11 及以上的 macOS 和 Linux 本地文件系统，单机单写，依赖 POSIX 文件锁。开发使用 uv、Hatchling、Node 22.12+、pnpm 10.15.1 和两个工程锁。分发 factorlab-framework 的纯 Python wheel，导入名为 factorlab。基础包不加载训练库、Web 或股票池。研究和 Studio 按 extras 安装。生产静态文件随 wheel 交付，用户无需前端工具链。
- skills/factorlab-init 的命令为 python3 -I scripts/create.py TARGET [--name NAME] [--wheel WHEEL] [--offline]。适用于可用 Python 3.11+、uv、Git 的本地机器。安装本地带摘要的构建，业务仓声明确切框架版本。支持全新末级目录和现有空目录。拒绝符号链接、非空目标、已有 Git 仓及其工作树下的目录和并发占用。相同命令再次运行时也安全拒绝，不更新、不覆盖。原目录和隐藏文件保留。环境、Git 或合成首验失败要回滚自己的新建内容，进程硬终止可留下隔离临时目录，后续拒绝覆盖。零提交，无远程。不向索引写入任何文件。
- 新项目包含 factorlab.toml、pyproject.toml、依赖锁、README.md、AGENTS.md、可执行的 start.sh 与 update-framework.sh、.gitignore、production/、factors/、models/、strategies/、configs/ 和 tests/。artifacts/、缓存、私有账户、数据库、权重、切片和凭据默认不跟踪。框架源码、前端源码、真实数据和机器路径不进入模板。项目升级由使用者明确替换锁定版本，历史产物不覆盖。
- factorlab 与 python -m factorlab 等价。--help、--version，init TARGET、check、run、verify、studio、logs、`collect <source_id>`。项目按 --project DIR 指定，默认只取工作目录，不向上搜索。check 校验本地插件和参数，run 运行完整研究并回放，verify 校验精确版本及依赖，studio 仅在指定项目已有成功运行时启动回环服务。logs 只读分析项目应用日志，筛选方式见 `factorlab logs --help`。CLI 成功输出 JSON（帮助、版本与长期运行的服务除外），失败输出脱敏错误码到 stderr，运行失败退出 1，参数语法错误退出 2。验证旧运行用 verify --run ID。根以外的文件不作为自动回退。

新项目的根目录脚本 `./start.sh [--port N]` 与 `./update-framework.sh --wheel PATH [--offline]` 均为 POSIX `/bin/sh`、权限 0755、未被忽略且可被 Git 跟踪；生成仓不改 Git 索引、不提交、无远程。`./start.sh [--port N]` 使用项目自身环境，从任意目录启动同源 Web 与 API。默认仅监听 127.0.0.1:8131。脚本不安装依赖、不创建运行、不改环境开关。仅 CLI 初始化的骨架须先安装依赖并完成首次运行。

`./update-framework.sh` 是升级薄入口，`./update-framework.sh --help` 不依赖项目文件、`.venv` 或 Python，直接向 stdout 打印中文用法并退出 0。参数严格仅接受 `--wheel PATH`、`--offline` 与 `--help`；`--wheel=PATH`、`--project`、重复参数、位置参数、`--`、`-h` 以及 `--help` 附带其它参数均按用法错误拒绝，以中文写 stderr 并退出 2。操作失败以中文脱敏消息写 stderr 并退出 1；成功信息写 stdout，成功退出 0。脚本按自身路径定位项目根并解析符号链接，支持任意 cwd、绝对或相对脚本路径及含空格或中文的路径；相对 `--wheel` 按调用者当前 cwd 转为绝对路径后再传给 Python；不改变子进程 cwd，不设置、改写、删除或读取任何 `FACTORLAB_*` 环境变量，环境原样透传。转发前做零写入前置检查（不调用全局 Python、uv 或 git）：缺少 `factorlab.toml`、`.venv/bin/python` 不存在或不可执行、无法导入 `factorlab`、`fastapi`、`uvicorn` 时给出中文错误并指引按 README.md 的“新环境恢复”重建，退出 1；无法导入 `factorlab.update_framework` 时提示当前项目环境中的框架版本不支持自动升级并指引按 README.md 手动升级，退出 1，旧版不自举。检查通过后以 `-I -B` 使用项目解释器执行 `factorlab.update_framework --project <项目根> --wheel <绝对路径> [--offline]` 替换当前进程。升级行为由该模块实现：升级前必须停服；只接受本地 wheel 与同目录 `<wheel>.sha256` 摘要文件并核对两者一致（摘要是完整性校验，不是签名，不联网获取 wheel）；拒绝与当前相同版本或降级，只允许严格升版；升级前自动备份到项目内 `.factorlab/backups/`，失败回滚，修复后再次运行可恢复；不修改模型调用开关，也不自动执行 `factorlab run`；升级后先由使用者运行 `.venv/bin/factorlab check`，再自行 `.venv/bin/factorlab run`，之后可用 `./start.sh` 启动。历史运行与旧来源见证须使用备份中的旧环境和旧 wheel 核对。

## 内置演示

主工程中的 `demo/` 是可直接检查的合成业务源码。它使用独立的项目身份，沿用四只虚构证券、60 个交易日的样例。源码包包含样例，wheel 仍只交付框架、Studio 和建仓模板。普通 `init` 与建仓 Skill 继续拒绝在 Git 工作树内创建新仓。

### 标准构建与演示验收

1. 在仓根执行 `python3 -I scripts/build.py`，有完整缓存时可加 `--offline`。构建持有本工作区独占锁，另一构建返回 `DEMO_BUSY`。候选页面和 wheel 先生成在临时目录。构建检查业务依赖锁，复制演示声明、插件、配置和回归，用候选 wheel 在隔离虚拟环境非 editable 安装。原演示源码和历史业务状态保持不动。
2. 每次标准构建都验证项目配置、完整研究与模拟、发布回执、Studio 静态资源和同源 API，并执行演示项目的 unittest。初次验收基准为五类发布、240 条日行情、28 笔模拟成交。准备、校验或回归失败时构建以非零状态退出，不选择新版本。
3. 已验副本按完整摘要保存在 `var/demo/releases/<release>/`。相同输入仍执行干净验证，通过后复核、复用原副本并保留该版本的本地记录。变更使用独立副本。运行标识由框架的业务与环境绑定决定，演示版本同时绑定框架与前端输入、演示源码及实际 wheel。版本变动不会把旧配置、编辑或任务转到新副本。
4. 成功才替换 `frontend/dist/`、`dist/` 中的候选 wheel 及同名摘要。最后原子更新 `var/demo/current.json`，它与版本目录的 `receipt.json` 一致，包含 `release, project, project_id, run_id, wheel, wheel_sha256, source_sha256, demo_sha256, fills, studio`。替换中途异常会回滚。进程硬退出时，下次构建或启动在持锁后先恢复未完成的替换。当前指针提交后仅回收临时替换文件。工作区锁是本地构建与演示入口的协作锁，其他分发工具仍须核对 wheel 与其摘要。
5. 验收时执行 `python3 -I scripts/demo.py --check`，校验当前源码、已发布 wheel、已安装包、演示副本和精确的运行回执。用 `uv run pytest tests/delivery/test_demo_browser.py` 在临时端口验证安装版页面与模型管理，并复验受影响入口。若同一候选的测试已覆盖该用例且证据有效，可直接引用。
6. 演示源码 `demo/` 与 `var/demo/releases/<release>/` 的已验副本同步包含可执行的 `start.sh`、`update-framework.sh`（与 `factorlab/starter/` 模板逐字一致，权限 0755，并进入 `demo_sha256`、`source_sha256` 及安装副本）。缺失、符号链接、非普通文件或不可执行的入口脚本按 `DEMO_INVALID_SOURCE` 拒绝；复制到安装副本时保留 0755 权限。禁止原地修改冻结发布；试验框架升级时须另复制或重建可写副本，`var/demo/releases/`、`var/demo/current.json` 与既有发布链保持不动。

### 本机运行与回退

`python3 -I scripts/demo.py` 默认只监听 `127.0.0.1:8131`。可以用 `--port` 指定其他端口。启动前重新核验已选版本，源码有变更时要求重新构建。端口已占用会退出，不终止已有服务。运行中的启动器只跟随标准构建成功选择并复验的新版本，不监视源码或自动构建。切换时连接会短暂中断，浏览器刷新后使用新版。若要复看旧记录，另用 `python3 -I scripts/demo.py --release <完整演示版本摘要> --port 8147` 指定历史版本。它核对该副本及安装包，保持固定，不修改当前选择。

本机 Studio 收到退出信号后在本实例的下一次事件读取前结束长连接，普通请求按原有流程完成。空闲或正常读取的事件订阅应在启动器首个 5 秒退出窗口内结束，不要求浏览器先关页。相同运行可以用 Last-Event-ID 继续补读；新运行使用自己的事件序列。切换版本时浏览器可能短暂显示重连，刷新页面会加载新资源。

服务使用独立的临时 HOME 和 CODEX_HOME。互动预览接收由启动器构造的专用查找目录清单，可另行指定[经过筛选的模型目录](agents.md#同步模型目录)。查找已知命令时只读取文件元数据及执行权限，不继承执行 PATH、个人登录、可执行映射或模型授权。仅演示配置，真实模型调用始终关闭。脚本与人工交接可用。标准构建使用全新隔离副本。

## 插件和计算

项目协议 factorlab.project/1。主配置使用 [source]、[[factors]]、[[models]]、[[strategies]]，各声明 id、version、module。各层只能加载本层目录中与 module 同名的显式 Python 文件，调用 build()。同层 id 不重复，实例身份和声明一致，禁用目录穿越、链接和任意形式的 Web 模块导入。仅运行已确认信任的本地源码，可信 Python 插件运行于本机进程，不能作为隔离恶意代码的安全沙箱。算法接口传递当时可见值与显式参数，禁止跨层读库、路径、任意 SQL、网络和系统时钟。L1 生产者负责读取自己的来源。

| 层 | 输入及职责 | 冻结输出 |
|---|---|---|
| L1 | DailyData 声明市场、日历、时区、证券身份、币种、交易日、成员区间、行情和可选财报。价格为每股本币金额，交易价独立使用原始开盘价，研究开收按一致股本口径。时刻带时区，权威顺序为 UTC，修订按可知时间过滤。来源可在返回前校准，发布由框架按表、类型、键与覆盖声明再校验。其他频率可用独立的 production.produce 配方端口。 | D 包含 bars、membership、sessions、按开盘时刻可知的 execution 和质量信息；提供财报时单独发布 reports 库。 |
| L2 | FactorPlugin 声明 requires、参数及 compute。按声明投影，逐时点因果值不含未来标签。缺价占位行仅面向当时已知且有效的成员。只有行情时允许不提供财报库。 | F 包含定义、逐键原值与原因、指标、选择与来源。 |
| L3 | ModelPlugin 声明拟合、预测和可重载的有版本状态。FrozenModel 的 feature_names 必须与发布的输入特征顺序完全一致，重排或缺项视为候选失败。每折拟合只用该折已退出且标签成熟样本，预测不见评价答案。 | M 包含冻结预处理、模型状态、特征顺序、逐折预测、评价和 D/F 引用。 |
| L4 | Rule 只把可见信号转换为标的目标权重。配置显式选信号、候选、费用和观察窗口。搜索与后续回放分开，结果标记研究用途。 | S 包含版本、决策、理由、时点、候选和回放请求与报告摘要。 |
| L5 | 统一事件核推进，目标权重总和不超过 1，决策后才可成交，缺报价不补价成交，按事件价格、基点滑点与费用计账。基准显式指定。 | B 含成交、净值、回放请求及完整报告。运行账户使用单独的私有 SQLite。成分退出、无预测或缺分导致清仓时，追溯核对剔除原因、原持仓、拆股、卖单及开盘成交。 |

窗口按交易日序号和左闭右开约定。声明 `sessions` 的数据集按折与用途冻结日历。L2 与 L3 采用截止时刻已知且已收盘的交易日序列，信号后第一个交易日开盘入场，再过 `horizon` 个交易日开盘退出。无报价且无成员的交易日也计数。缺少入场或退出价格时保留计划开盘、标签为空并记录 `MISSING_ENTRY` 或 `MISSING_EXIT`。结算序列不足时为 `UNMATURED`。这些标签均不参与拟合。只有未声明日历的旧数据集沿用行情推断时钟。日频开盘与收盘以 bar_end 标识同一交易日，成交在 open_at 按独立的开盘可知时刻核对。结算切片排他上界支持截止时刻后一微秒，可知时间仍不得晚于截止时刻。配置声明预热、训练、候选比较、决策和结算范围。各层只读冻结的公开投影，各自抽取 Parquet 工作集，按用途/折隔离。发布为 artifact.sqlite 和 manifest.json，按 release_sha256 绑定，校验物理文件、逻辑行、直接输入、共同根和回放对应关系。状态恢复依赖同一输入和算法绑定，缺证据不得自动选最新版本。

## 项目运行和 Studio

- 完整运行标识绑定框架版本与安装包内容摘要、Python 实现与完整版本、依赖锁在当前环境生效的发行包版本、插件和配置内容、业务输入。缺失依赖报 DEPENDENCY_MISSING，版本漂移报 DEPENDENCY_MISMATCH。历史 verify 使用原运行回执中的环境绑定，不加载当前业务插件或业务依赖锁。每次先在项目临时目录运行，通过后切换 artifacts/current.json。artifacts/runs/<id>/ 内保存 receipt.json、published/、slices/ 和内部工作状态。相同绑定只验证复用，变动生成新版本，不覆盖原版。损坏、错版本、错绑定、缺输入和插件异常均不切换已有成功引用。错误只保留稳定码，不回显插件原文。
- Studio 提供同源 /studio/、/api/session、/api/artifacts、/api/trace 和 /api/studio 下的 options、plans、jobs、books、templates、profiles、channels、team、teams、models/retry、records、events、preferences、hypotheses、diagnostics、production。只为当前项目、当前运行开放已核对的发布目录。队列、授权和账户按项目及运行隔离，可复用配置和偏好按项目保存，禁止自由 SQL、自由脚本上传、脚本导入与执行、SQL 文件路径、外部数据挂载和真实交易。来源、Host、会话、CSRF、JSON 类型和 1 MiB 写入上限必须校验。
- 任务按 L2/L3/L4 独立执行，可选择登记的插件或按受控假设生成并确认登记新插件，只能使用已声明的参数，结果固定上游版本，参数非法先拒绝。Studio 在打开或恢复私有状态前先取得当前运行的单写锁，保持到服务与后台任务退出。账户支持启动、暂停、恢复、停止，写入幂等键限定资源和请求摘要，控制带预期修订号。事件流支持按序恢复。进程重启不重复已完成事件或候选。模型对接只经受控结构化交接，不默认外发。
- 完整框架验收使用两份互不依赖的业务仓、单库与多库合成用例，逐笔对照回放与账户。局部变更验证受影响的路径，沿用相同判据。离散值、键、掩码与顺序相同，浮点绝对容差 1e-12。合成首验规模为数十个日频事件和数只证券。本机预算为单次计算 120 秒、峰值常驻内存 1 GiB、单次业务产物 100 MiB、本地首屏只读请求 5 秒，依赖安装、构建和覆盖率插桩另计。不外推真实市场规模。

### Studio 交互与帮助

Studio 使用与 API 同源的 Vue 静态资源，保留工作台、数据中心、RSI 研究、模拟盘、模型与角色、操作记录的原始路径和查询参数。`/studio/#/help` 可独立打开，`?topic=budget` 等主题参数定位到对应文章，未知主题回到快速上手。帮助文档和检索词随 wheel 安装。搜索只在本地匹配中英文页面名与文档内容，不运行命令。快捷键为 `⌘ K` 或 `Ctrl K`，在非编辑区域按 `?` 查看当前指南。

界面默认使用简体中文，支持英文。浏览器本地只保存语言偏好 `factorlab.studio.locale`，取值 `zh-CN` 或 `en`。模型和分工等业务偏好保存在项目目录。存储不可用时仍可在当前页面切换。插件、模型标识、用户命名、输入、原始表字段、业务数据和错误码保持原值。页内帮助、全文帮助、检索和切语言保留原组件、表单和待确认状态，不新增业务写入或模型授权。关闭帮助返回原焦点，主动定位字段时切到对应分区。主动切换业务路由、重载或更换项目运行不保存草稿。

工作台只按当前运行的 simulation 发布摘要读取归档净值和回放请求中的基准。按时间排序，最近 10 或 20 点指归档观测点。每条序列按所选区间首点归一化。区间收益为末点与首点之比减一，图上最大回撤为各点相对截至该点最高净值的最小变动率，带负号。基准必须同一发布且按完整时间戳对齐。基准信息不完整时保留可用策略净值并标明缺失。没有有效净值时不绘制曲线。

研究看板按状态分组，优先展示等待交接的任务。运行组包括排队和运行中。状态筛选与研究层级取交集，按运行 ID 保留仍可见的选择。待停止的任务或修订改变时需重新确认。分步编辑和查看全部使用同一份表单，保存、启动、模型试调和重试仍走原有受控命令。模拟账户比较只用共同区间，费率与滑点的预览为按 10,000 名义成交额估算的单边成本。操作记录中的回执检索范围为近 200 条公开回执，同页的日志分析独立按时段和追踪 ID 查询。数据中心的行筛选只匹配当前页。

### 诊断和接口错误

正式 Studio 的 HTTP 响应含 `X-Trace-Id`，由服务生成的 32 位小写十六进制值。失败响应以 `X-Error-Code` 给出机器码，错误 JSON 含 `code` 与 `message`。连接或试调返回 HTTP 200 且 `ready=false` 时，原 `reason` 与错误头同样可用于检索。未识别的内部失败返回 `INTERNAL_ERROR`，不向客户端披露原始异常。日志规范、筛选条件、保留和分析口径见[应用日志与诊断](diagnostics.md)。

- `GET /api/studio/diagnostics` 由服务绑定项目根与当前运行，只允许 `trace_id, code, level, component, layer, status, since, limit, offset`。返回 `v, generated_at, filters, result, summary, errors, models, trace, health, partial, partial_reason`。重复键和未知参数拒绝。日志读取错误分别为 `LOG_FILTER_INVALID`、`LOG_PATH_UNSAFE` 或 `LOG_UNAVAILABLE`。
- `PUT /api/studio/diagnostics/events` 使用原同源会话、CSRF 和 JSON 校验，仅收 `events` 数组。每批 1–20 项，总长不超过 16,384 字节，每实例每分钟最多 180 项。每项必含枚举 `event, page`，只允许附加规定的 `code, trace_id, duration_ms`，级别由服务决定。不接受正文、网址、外部路径、命令或模型参数。成功返回 `ok, accepted`，格式错误 `LOG_EVENT_INVALID`、过大 `TOO_LARGE`、过频 `LOG_RATE_LIMITED`。两条诊断接口不记录自己的查询或上报。
- 通过 `#/records?trace_id=<32位小写hex>` 打开当前运行的关联追踪。常规应用事件共享项目级 100 MB、7 天滚动保留。日志失效不触发重放，不改业务回执的保留周期。

### 项目偏好接口

`GET /api/studio/preferences` 只读返回 `schema=1, project_id, revision, agents, roles, profiles, teams, templates, chat, history, migrations`。`PUT /api/studio/preferences` 使用相同会话、CSRF 和 `{action, command_id, payload}` 封装。详见[历史版本与升级](models.md#项目偏好和历史)。

| 动作 | payload 和结果 |
| --- | --- |
| `chat` | `layer` 为 L1–L5，`selection` 含 `mode, provider, model, effort, revision, local`，`expected_revision` 为上次该层选择的 ID，首次为空。返回 `ok, layer, id, selection` |
| `restore` | `kind` 为 `agents`、`roles` 或 `chat`，`id` 指所选历史版本，`expected_revision` 取当前分类或当前层版本。仅 `chat` 还须传 `key` 指定层级。返回 `ok, kind, id, value`，对话恢复附带 `key` |

设置版本按规范内容寻址，重复选择不重复添加。旧版本冲突拒绝并返回 `STALE_PREFERENCE`，不存在的历史版本报 `PREFERENCE_VERSION_NOT_FOUND`。恢复分工或智能体设置同时通知相关页面。保留 `agents, profiles, team, teams, templates` 原有保存动作。只有设置类命令按项目检查重复键，旧运行的操作回执、任务及授权不移植。

### Studio L1 行情生产

数据中心的 `#/data/produce?mode=new|edit&release=<完整摘要>` 使用[日频行情生产契约](l1-production.md)。L1 生产独立于原有 L2–L4 作业，不改变历史运行、插件或账户。当前运行固定的行情发布与该运行内确认登记的增量版本共同构成可选集合。后者只在行情生产接口及数据中心提供，原有 `/api/artifacts` 和追溯查询仍使用原运行摘要。

| 公开入口 | 返回或命令约束 |
| --- | --- |
| `GET /api/studio/production` | 当前 run_id、原始行情 base、已选 current、共享 revision、登记版本、独立采集定义 sources、内置规则、宿主调用开关、Skill 身份和摘要。 |
| `GET /api/studio/production/<sha>` | 核对后的样本、字段和计数、受控生产模块、产物大小和摘要、检查与提示。原有业务脚本只展示重建示意。 |
| `GET /api/studio/production/sources/<source_id>` | 只读核对当前运行的来源定义、脚本摘要与采集结果，提供预览及适用的项目命令。 |
| `GET /api/studio/production/table` | 指定 release_sha256、table，分页 page、page_size，沿用可见表限制。 |
| `POST /api/studio/production` | 相同来源、会话、CSRF、JSON、1 MiB 和命令键规则。generate 绑定 run_id、revision、mode、release、source、message、files、model、confirm_calls 和 prior。cancel 绑定 run_id 与原命令 target。save 绑定 run_id、revision、draft_id、digest 和显式 confirm。 |

新建可省略路由 release。以 `mode=new` 和 `source=auto` 发送独立来源时允许空 release，不接受附件。独立合成行情返回 ready，发布带 independent=true 标识。修改或基于该快照复制的版本保留独立属性，保存只增加版本，不改原选择。研究窗口不满足时保留 RESEARCH_WINDOW_UNMET 警告，独立来源以 independent 替代研究窗口检查。旧版 `spec` 仅接受已明确请求且参数精确匹配的 yfinance 日线定义，返回 source_ready 和包含 draft_id、digest、source_id、spec、script、script_sha256、collected=false 的 preview。显式 save_source 复用 save 的确认字段，按会话、运行、修订、Skill 及草稿摘要复核，新采集方案按下述项目协议保存。该操作不联网、不执行脚本、不发布行情。幂等重放不重复登记。

受控来源回包应只含外层 `source`，内层为 `provider`、`symbol`、`days`、`unit`、`interval`；仅在服务端已绑定受控请求且严格解析后的裸五字段与已绑定值逐项原样相等（`days` 为整数，其他四项为字符串）时，才等价包装并沿用原校验，由本地模板生成待确认草稿。

Studio 按本轮操作选择规划指令。只读咨询、主动要求先询问或市场时区不明时只接受单一 question。明确操作按来源请求配方、受控定义或采集方案。已选行情的精确版本在本地绑定，规划提示仅按本地核验的可用操作引导复制、追加或修改，不附加身份、路径或数据行。CSV 的字段映射与原始内容在本地处理。澄清文本中明确的并列业务术语及本轮声明的公开字段组合可转为顿号分隔，仍通过全部隐私校验。问题不构成预览或保存授权。问题在任何转写前拒绝控制字符、格式控制符、行段分隔符及危险混排。已绑定的原样复制、导入只接受 rebuild=true；CSV 允许所需字段映射。本轮明确的追加和延迟须精确匹配操作与数量，可附等义的 rebuild=true，不接受额外修改或仅重建。仅在当前行情或 CSV 明确要求调整收盘可知时间且未指定分钟数时，模型可单独提议 delay_minutes（整数 0–1440），不附带其他配方字段，仍需另行确认保存。错参在生成预览前以 CHANNEL_OUTPUT_SCHEMA_INVALID 拒绝。

模型请求逐轮确认，绑定当前通道和强度版本。除下述采集方案外，仅允许结构化配方、受控来源定义或澄清问题，禁止返回代码。授权被拒时零调用。单层完整 JSON 围栏可省略语言标签，内容按原协议严格校验。解析和字段失败分别返回 CHANNEL_OUTPUT_PARSE_FAILED 和 CHANNEL_OUTPUT_SCHEMA_INVALID，传输层无效输出仍可返回 CHANNEL_OUTPUT_INVALID，不留原文，不自动重试。发送至模型的请求包含本轮输入和页面标示的元数据，附件内容、原始数据、密钥和个人路径不得发送。重复命令以资源、命令键、请求摘要及会话校验，调用前持久登记，未知调用不自动重放。草稿按会话隔离，保留在本进程最近 16 份内。服务重启、来源失效或其他操作抢先保存需要重新生成。行情发布草稿与清单核验通过后先以原子重命名放入不可变目录，版本登记、L1 选择与保存回执在同一事务生效。没有登记的目录不可见。

### 普通业务项目的采集脚本

**生成。** 仅在普通项目新建来源且用户明确要求采集时，模型可返回版本化 `collector` 方案。来源、意图或输出约束不清时先澄清。允许用户授权的任意来源和业务计算，不按供应商名单筛选，不换源、不猜参数，兼容模板不得覆盖明确选择。yfinance 日线仍精确匹配参数，限 1 至 365 天，越界澄清，此限制不扩展至其他来源。“近十天”按纽约今天之前十个完整自然日计算，“最近十个交易日”须取最近十个有有效数据的不同交易日。

**协议 v1。** 仅在上述新建外部采集语境解码，成功对象仅为 `{"kind":"collector","spec":{…},"code":"…"}`。严格 JSON 拒绝额外键、重复键、非有限数和布尔冒充数值。`spec` 必须且只能包含下表字段，规范化后至多 16,384 字节。未规定处沿用已有更严格限制。

| 字段 | 约束 |
| --- | --- |
| `version` | 整数 1 |
| `title`、`provider`、`description` | 去除首尾空白后分别为 1–120、1–80、1–1,000 个字符 |
| `dependencies` | 至多 16 个发行包名，可用 `==` 固定版本。包名按 PEP 503 规范化后不得重复，即使指定的版本不同。每项 1–100 个 ASCII 字符，完整匹配 `[A-Za-z0-9][A-Za-z0-9._-]*(?:==[A-Za-z0-9][A-Za-z0-9._+-]*)?`，拒绝 URL、路径、选项及 shell 字符 |
| `table`、`columns` | 表名及 1–64 个有序列声明，如 `{"name":"day","type":"TEXT"}`。类型限 `INTEGER`、`REAL`、`TEXT`。表名和列名匹配 `[A-Za-z_][A-Za-z0-9_]{0,62}`，拒绝 `sqlite_` 前缀及忽略大小写后重名 |
| `keys`、`time_column` | 主键由 1 至列数个互异列名组成。时间列为 TEXT 列名或 `null`。列引用大小写须精确一致 |
| `expected_rows` | 1–100,000 的整数或 `null` |

`code` 为无 BOM 的 UTF-8，拒绝 NUL，CRLF 和 CR 转 LF，末尾 LF 归一为一个，保留语义空格。规范化后非空且至多 65,536 字节。校验 Python 3.11+ 语法与结构，入口为同步 `def collect():`，顶层不得有执行副作用，保存不导入。拒绝歧义字段、非法控制字符与内嵌密钥。标题和声明只作数据，命令仅插入十六进制来源 ID。新预览、保存和事务登记时，若模块级函数在运行期直接读取仅在同级函数内局部导入且没有可见全局绑定的名称，拒绝为 INVALID_SCRIPT，Studio 生成端沿用 CHANNEL_OUTPUT_SCHEMA_INVALID。检查不解析动态绑定，不保证脚本可运行。旧登记按原规范验真，保留脚本及失败记录。

**身份。** `canonical(x) = json.dumps(x, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")`，列表保序，无尾换行。`script_sha256 = sha256(规范化脚本字节).hexdigest()`，`source_id = sha256(canonical({"spec": 规范化spec, "script_sha256": script_sha256})).hexdigest()`。版本变化生成新 ID。项目与原运行归属由登记库校验，脚本不得自报。

**保存。** Studio 展示完整源码、来源、联网需求和依赖，确认后由服务端按 ID 派生 `production/collectors/<source_id>/collect.py`。独立 Agent 调用 `factorlab.production.save_collector(project, spec, code) -> str` 取得 ID，无需 Studio、下载或手工注册。`project` 为业务根 Path，绑定项目已验证的当前运行。Studio 复用该接口并核对绑定。两入口均不改插件注册或覆盖原生产脚本。逐级拒绝链接、路径穿越和异常文件类型，目标须为普通文件。同内容幂等复用，异内容冲突拒绝。旧 yfinance 定义保留原 ID、模板摘要与下载能力，读取不写入，显式转存才登记项目脚本摘要与原定义的绑定。Web 仅按绑定草稿确认保存或按旧定义转存，不接受自选路径、自由脚本或命令，不导入执行、不装依赖、不访问市场、不发布采集结果或切换研究输入。

**Studio 跨存储提交。** 框架内部从 `factorlab.production.collectors` 导入事务端口。在 `with collector_database(project, run_id, registry._db) as db:` 内先执行 `db.execute("BEGIN IMMEDIATE")`，再调用 `stage_collector(project, spec, code, run_id=run_id, tx=db)`。仅接受当前上下文中的原连接。上下文在打开前后、暂存时及交还工厂提交活动事务前核对运行绑定和 `artifacts/state/<run_id>/studio.sqlite` 的设备号及 inode，开启事务前仅对本连接禁用缓存溢写。核心在原事务内写入自有表 `collector_visibility`，由工厂退出时提交或回滚，调用方不得提前提交。锁冲突返回 `COLLECTION_BUSY`。调用方在同一事务提交映射、修订和命令回执。返回已验真的详情及仅供补偿的 `stage_id`；已发布同源复用时该值为 `None`。摘要响应和命令回执不包含脚本原文或补偿令牌。独立读连接确认该来源的绑定标记已提交后，列表、详情、本地采集和分页才可见。直接保存的来源不要求 Studio 库。

事务失败时，调用方先回滚并关闭连接，再用本次返回值调用 `discard_staged_collector(project, pin, *, run_id, stage_id)`。仅在确认未提交且归属和文件身份仍匹配时清理本次暂存并返回 `True`。已提交、无令牌、锁冲突、文件替换或状态不明时保留不能确认归属的材料并返回 `False`。标记插入失败时端口按文件归属补偿，保留原有脚本和登记。崩溃遗留的未提交暂存不可见；缺失脚本仅在持有写锁、原回执验真、无历史及发布标记时按同一来源原字节恢复。原样重试会重新验真并换发令牌；独立保存遇到活动写事务返回 `COLLECTION_BUSY`，事务结束后可重试。

**本地运行。** Studio 和 CLI 帮助给出项目根命令 `.venv/bin/python -I -m factorlab collect <source_id>`，项目选择沿用 `--project DIR`。只接受合法来源 ID。用户须先审阅源码、显式安装项目依赖并授权所需访问。框架在运行前核对当前解释器中已安装的发行包及显式固定的版本，不自动安装依赖。脚本作为受信任的本地代码以用户权限运行，可联网和访问本地资源，框架不提供安全沙箱。执行前复核实际项目根、运行、来源 ID、声明清单及摘要，仅执行已核对的字节，不再按路径重读执行。脚本的 `__file__` 指向已绑定的项目脚本绝对路径。脚本须在声明的时间上限内运行，框架在退出时清理本次采集的进程组。

**输出。** `collect()` 返回含 1–100,000 条字典记录的 Python 内置 `list` 或 `tuple`，不接受生成器或流式迭代器。列集合与声明完全一致，主键非空且唯一。INTEGER 为有符号 64 位整数（int64）。REAL 仅接受有限浮点数和可用二进制双精度精确表示的整数。整数转换有精度损失时必须拒绝，不得静默舍入。例如，`2^53` 可接受，`2^53+1` 必须拒绝。两种类型均拒绝布尔值。TEXT 不含 NUL，每值至多 4,096 个 UTF-8 字节。仅非键且非时间列可为 `null`。原始记录序列的规范 JSON 至多 32 MiB。SQLite 读回时按声明验证值和类型，不按转换后的 JSON 长度重新计限。数据库与清单合计至多 100 MiB。`expected_rows` 非空时行数须完全相等。指定时间列时全列统一使用合法的 `YYYY-MM-DD` 或 UTC RFC 3339 的 Z 格式，报告实际最小值与最大值。按来源声明核对覆盖，不猜测供应商日历，不把休市日视作缺失。时限与资源沿用项目限制。

**结果与恢复。** 框架按来源和内容版本在 `artifacts/state/<run>/production/` 下隔离保存 SQLite 快照和 manifest。暂存验真后原子落盘、事务登记。同源仅一个写者，并发者收到冲突，崩溃释放锁。相同结果幂等复用，不同结果保留历史。半成品和未登记目录不可见，可安全重试。采集中仍可读取此前完整快照。脚本失败、依赖缺失、格式或标识符非法、空或部分结果、数量、区间或键不符、非有限值、超限及损坏均不得记为成功。失败保留上次完好版本，记录时间、脱敏错误码和处理提示，不回显异常原文、凭据或路径。

本地错误分类为 `INVALID_SPEC`、`INVALID_SCRIPT`、`SOURCE_CONFLICT`、`SOURCE_NOT_FOUND`、`SOURCE_INTEGRITY`、`COLLECTION_BUSY`、`COLLECTION_FAILED`、`INVALID_OUTPUT`、`INCOMPLETE_OUTPUT`、`ARTIFACT_INTEGRITY`。沿用已有同义码须事先记录映射。

**可见性。** 列表和详情按项目、运行、来源、脚本及内容核验登记与实物，损坏拒读，不能仅凭目录或状态位判为已采集。刷新或重启后可查最新尝试和上次有效版本、时间、表与文件、行数、实际覆盖、摘要、有限分页或样本、完整性及失败信息。分页只读已验真的公开表，从第 1 页起，每页 1–100 行，超页返回空结果。字段数和总行数须与声明及已核验内容一致。采集结果须另经 L1 静态校验与发布才能用于研究。采集不修改 `artifacts/current.json`、历史研究产物或 `/api/artifacts` 的可见范围。

### Studio L2–L4 假设与插件

`#/research?new=1` 可从假设生成或选择已有插件。`options.hypothesis_generation` 表示宿主允许设计调用，仍须存在可用通道。`GET /api/studio/hypotheses?layer=L2` 返回 `run_id, layer, calls_enabled, skill, plugins`，同样适用于 L3/L4。`POST /api/studio/hypotheses` 采用相同的受控命令封装，按会话、命令键和请求摘要核对重放。各动作的 payload 如下。

| 动作 | 字段及行为 |
| --- | --- |
| `generate` | `run_id, layer, hypothesis, model, confirm_calls, max_calls, prior`。`hypothesis` 为非空单行，最多 500 字。`model` 含 `mode, provider, model, effort, revision`。显式授权 `confirm_calls=true` 并且 `max_calls=1`。首轮 `prior` 为空串，修订传上一草稿 ID。响应 `ready` 附 `preview`、`clarify` 附 `answer` 或 `cancelled` |
| `cancel` | `run_id, target`。目标为同一会话的生成命令键。已发出的请求仍可能计费 |
| `start` | `run_id, draft_id, digest, confirm, config`。`confirm=true`，`config` 为本次任务设置，自动角色另需 `config.confirm_calls=true`。服务检查有效草稿、层级与插件、输入和 Skill 绑定、团队与实际试验上限，成功返回 `ok, run_id`，此时 run_id 是新任务编号 |

只接受单个严格 JSON 对象，外层仅 `question` 或 `spec`，也可由一个无其他文本的 JSON 代码块包裹。`spec` 仅含 `version=1, operator, params, choices, metric`，L3 另含 `features`。回复中的浮点参数接受可精确表示的范围内整数写法，如 `0` 按 `0.0` 处理。整数参数不接受小数写法。布尔值与数字不可混用。归一化后每参数最多 16 个不同值，合计最多 256 组，所有组合均须合法。校验通过的预览只在本会话有效。草稿和问题各缓存最近 32 份，修订成功使旧稿不可启动。确认后以任务回执和精确插件绑定完成登记，后台领取前核对，恢复不重复调用。设计调用与团队额度分账。`HYPOTHESIS_INPUT_INVALID`、`HYPOTHESIS_REPLY_INVALID`、`HYPOTHESIS_SPEC_INVALID` 分别对应输入、回复结构和定义校验错误。`HYPOTHESIS_INVALID_DRAFT` 要求重新生成，`HYPOTHESIS_UNKNOWN` 应先核对操作记录。支持范围和版本规则见[从研究假设生成插件](hypotheses.md)。

### Studio L2–L5 研究和模拟对话

调整已登记研究插件的对话入口为 `#/research/compose?layer=L2|L3|L4`，模拟入口为 `#/books/compose?layer=L5`。可选 `source` 指当前运行内已有任务或账户编号，`target` 指登记的插件 ID 或精确策略方案键。编辑已有配置时锁定原层级和目标，创建独立对象。对话不修改业务源码、既有运行、发布指针和账本。交互、可用表达及发送范围见[配置研究与模拟盘](layer-chat.md)。

| 公开入口 | 契约 |
| --- | --- |
| `GET /api/studio/assistant?layer=…&source=…&target=…` | 层级必填，其他项可省略。仅投影该层目录或方案、起始设置、来源身份、运行编号、Skill 名称与摘要、调用开关和本地规则。binding 绑定运行、层、来源配置、目标版本及 Skill。 |
| `POST /api/studio/assistant` 的 `generate` | 传 run_id、layer、source、target、binding、message、model、confirm_calls、prior。新建的 source 和首次 prior 传空字符串。model 包含 mode、provider、model、effort、revision。每轮最多 2400 字，真实通道须宿主允许，点击发送或按 Enter 即明确授权该轮。返回 ready、clarify 或 cancelled。只有 ready 含 preview，内含 draft_id、digest、config 和 trials。研究 trials 是实际试验上限，模拟为 null。 |
| 同入口的 `cancel` | 传 run_id 与 target，后者是本次实际生成命令键。可先于生成到达，已发出的请求不保证终止上游计费。 |
| 同入口的 `start` | 传 run_id、draft_id、digest、name、confirm。confirm 必须为 true。按会话、当前绑定和草稿摘要复核后，使用原有 jobs/start 或 books/start，返回新 run_id 或 account_id。禁止客户端附加配置或权限。 |

写入沿用同源、会话、CSRF、JSON、1 MiB、action、command_id 和 payload 约束。重复键仅同一会话同参数可查原回执。准备阶段先按脚本评估和日频模拟规则验证起始配置。研究种子和初始资金的绝对值上限为 2^53−1。日频对话只接收 UTC 零点边界，复制账户必须使用计划时区。模型请求发出前先登记命令，调用记录只保留摘要、已校验模型选择、状态和可用费用。未知调用不自动重放。确认记录的 object_id 关联实际启动命令键，受原任务与账户的恢复协议保护。草稿和澄清原文只在进程内各保留最近 32 份。修订后旧稿不可启动，澄清后仍可用上一稿作为 prior。停止、过期或服务重启后需重新生成。层或来源无效返回 ASSISTANT_SCOPE，输入或离线表达异常分别返回 ASSISTANT_INPUT_INVALID 或 ASSISTANT_UNSUPPORTED。Skill 缺失或字节不一致返回 ASSISTANT_SKILL_UNAVAILABLE。失效草稿返回 ASSISTANT_INVALID_DRAFT，未决调用或启动返回 ASSISTANT_UNKNOWN。明确拒绝的启动在同键重试时仍返回原错误码。STATE_LOCKED 可在解除占用后另行确认。

四层分别使用 wheel 中的 factorlab-factors、factorlab-models、factorlab-strategies、factorlab-replay 指令作为受限领域参考。模型只可返回一个 JSON 对象，包含 question 或 patch 两者之一。通用变更为 name、restore，保持当前配置用单独的 keep。研究只允许固定已登记参数、解除固定和设置搜索计划，模拟只允许修改冻结方案内的初始资金、区间、标的、费率、滑点和模式。服务端合并后再次校验。对话授权不继承到研究团队，研究仅脚本评估。手工任务、模板与模拟盘控制仍使用原入口。

### Studio 模型与角色

[智能体目录和执行](agents.md)覆盖 Orca 1.4.322 的 47 个内置身份。启停和默认偏好见[智能体接口](models.md#智能体接口)。`supported` 表示支持配置，真实调用还要求可用的 `adapter` 及授权。保留值 `@agent-default` 表示使用智能体自身默认设置，实际模型未知。进入设置页或手动刷新会通过 channels 重新识别已安装项。智能体偏好按项目存储，操作流水按运行记录，现有配置版本和任务保持原引用。停用对随后执行的试调、自动角色、重试和重启恢复有效。不通过浏览器注册可执行程序或获得调用授权。

沿用 Studio 2.1 的通道、模型、推理强度三级选择和版本化配置。受同源、会话及 CSRF 保护，项目内复用版本，研究授权与调用流水按运行隔离。具体字段、命令样例、费用和恢复语义见[模型配置与运行授权](models.md)。

- 读取 `/api/studio/channels`、`profiles`、`team` 和 `teams`。保存命令分别为 `profiles/save`、`team/save`、`teams/save`。通道由宿主发现，浏览器只能保存别名、模型、强度和通道版本。命令、可执行文件路径、服务地址及密钥不能通过 API 注册。兼容服务使用宿主环境，自定义命令仅从宿主指定的授权文件加载。
- `team/check` 只做静态检查。显式 `team/probe` 及用户确认的合成试调 `team/test` 在普通项目中默认可用。环境变量未设置或为 `1` 时允许调用，`FACTORLAB_ENABLE_MODEL_CALLS=0`、空串或意外值会禁用并返回 `MODEL_CALLS_DISABLED`。内置演示始终禁用。数据、研究与模拟对话都在输入框下提供可展开的本轮发送范围，点击发送或按 Enter 仅授权当轮生成，离线为 false，不代替试调、保存或启动的独立确认。保存配置和模板不会触发推理。幂等试调写入回执后至多发出一次请求。
- `jobs/start` 继续支持原脚本搜索与单一人工配置。团队研究用 `design` 版本 2、模式 `explore`，显式传入五个角色的脚本、人工或配置 ID，调用总上限和可选角色上限。只要存在自动角色，启动还需宿主开关与本次顶层 `confirm_calls: true`。模板与默认分工不继承授权。服务关闭调用时不能通过旧配置、恢复或重试绕行。已确认的启动请求在重启后按命令、回执与实际配置摘要恢复。兼容服务固定端点，自动 CLI 任务还绑定原生程序或宿主适配的版本摘要。转交 Orca 必须明确指定本机专用工作区与已授权身份。每次交接仅发起一次启动，回复不确定时转人工。
- 负责人、研究员、算法、审查依次处理候选，复盘从第二个候选起在前。确认启动后，后续模型可接收筛选过的假设及当前候选的负责人、复盘方向，每项限 500 字。受控提议只允许当前插件声明的可选参数，固定参数不可改。评估始终由脚本执行。详情按任务返回角色、配置版本和脱敏调用账本。未知结果不自动重发。显式 `models/retry` 绑定任务修订、交接和上次调用，失败也计入上限。人工接管保留原记录。

### 旧来源定义恢复

普通项目从已核对的旧版 0.1.0 wheel（SHA-256 为 `7b120ff04441cf00809d8a8f9cd877f6a14fe86df5b88f035cf6cc228502543e`）升级时，可按[项目升级步骤](projects.md#停服恢复一条旧来源定义)显式恢复一条 yfinance 日线定义。此操作没有 Web 入口。源和目标须在同一实际项目根，分别停服。升级前使用旧安装解释器执行可信新源码的 `factorlab/production/restore_source.py --prepare [--project DIR]`，只为当时已验证的当前运行生成见证，操作者须独立留存在项目外。每项含旧运行、来源 ID、五字段定义、脚本摘要、见证和可复制的预览命令。见证按版本绑定根路径与设备及 inode、项目、旧运行回执、环境与 wheel pin、旧库身份和内容、来源行与受控模板。它能校验相对于可信留存值的连续性，不能认证留存前的历史或抵御控制本机及留存值的攻击者。

换装后必须正常建立并验证新的当前运行，初始化 Studio 后关闭。运行 `.venv/bin/python -I -m factorlab.production.restore_source --from-run OLD --source-id ID --proof PROOF [--project DIR]` 只读预览。确认时须追加预览给出的 `--confirm --target TARGET`，绑定当前运行、目标库和修订。旧侧只核验已登记的回执、不可变文件清单、状态绑定与旧来源表，不加载旧代码或查询旧行情。仅允许原样的 `provider=yfinance`、`interval=1d`、合法 symbol、整数 days（1–365）与 unit（calendar 或 sessions），用同版受控模板核对来源 ID 和原脚本摘要。确认只在当前库事务登记定义和回执，按生产共享修订号去重。重放同一确认返回已登记结果。未确认零业务写入。旧库、研究、脚本、账户和授权均不迁移。转存项目脚本仍需另行确认。

成功返回 JSON。语法错误退出 2，校验、冲突或锁失败退出 1。仅支持完整、静止且无 SQLite 副文件的普通库，旧库限 64 MiB、回滚日志格式。缺少升级前见证、根或旧库被替换、来源不符、预览过期均拒绝，不自动修正或切换运行。

升级前准备输出中的 `from_run`、`source_id`、`proof` 分别对应 `--from-run`、`--source-id`、`--proof`。确认的 `--target` 取自当前预览返回的完整确认命令。旧库在只读内存副本中执行 SQLite 全库完整性检查，仅接受唯一一条 `ok`。确认在同一事务中登记来源和回执，写完回执后、提交前复核旧来源见证、当前运行、目标状态绑定、库文件身份和锁，失配全部回滚。硬中断后若有副文件，保留原库及全部副文件，按[停服恢复步骤](projects.md#停服恢复一条旧来源定义)核查，禁止手工删除。
