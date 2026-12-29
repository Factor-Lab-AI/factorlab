# FactorLab 独立工程契约 v1

本地框架的责任是运行和保存研究。每个业务仓自行声明生产、因子、模型、策略与配置，独占自己的发布物和模拟账户。首个版本以日频合成样本验收。现有业务仓不切换依赖，不读写真实行情、旧账户、私有研究结果或封闭数据。首版不提供实盘或独立样本外业绩认证。

## 交付与建仓

- Python 3.11 及以上的 macOS 和 Linux 本地文件系统，单机单写，依赖 POSIX 文件锁。开发使用 uv、Hatchling、Node 22.12+、pnpm 10.15.1 和两个工程锁。分发 factorlab-framework 的纯 Python wheel，导入名为 factorlab。基础包不加载训练库、Web 或股票池。研究和 Studio 按 extras 安装。生产静态文件随 wheel 交付，用户无需前端工具链。
- skills/factorlab-init 的命令为 python3 -I scripts/create.py TARGET [--name NAME] [--wheel WHEEL] [--offline]。适用于可用 Python 3.11+、uv、Git 的本地机器。安装本地带摘要的构建，业务仓声明确切框架版本。支持全新末级目录和现有空目录。拒绝符号链接、非空目标、已有 Git 仓及其工作树下的目录和并发占用。相同命令再次运行时也安全拒绝，不更新、不覆盖。原目录和隐藏文件保留。环境、Git 或合成首验失败要回滚自己的新建内容，进程硬终止可留下隔离临时目录，后续拒绝覆盖。零提交，无远程。不向索引写入任何文件。
- 新项目包含 factorlab.toml、pyproject.toml、依赖锁、README.md、AGENTS.md、可执行的 start.sh、.gitignore、production/、factors/、models/、strategies/、configs/ 和 tests/。artifacts/、缓存、私有账户、数据库、权重、切片和凭据默认不跟踪。框架源码、前端源码、真实数据和机器路径不进入模板。项目升级由使用者明确替换锁定版本，历史产物不覆盖。
- factorlab 与 python -m factorlab 等价。--help、--version，init TARGET、check、run、verify、studio、logs。项目按 --project DIR 指定，默认只取工作目录，不向上搜索。check 校验本地插件和参数，run 运行完整研究并回放，verify 校验精确版本及依赖，studio 仅在指定项目已有成功运行时启动回环服务。logs 只读分析项目应用日志，筛选方式见 `factorlab logs --help`。CLI 成功输出 JSON（帮助、版本与长期运行的服务除外），失败输出脱敏错误码到 stderr，运行失败退出 1，参数语法错误退出 2。验证旧运行用 verify --run ID。根以外的文件不作为自动回退。

新项目的根目录脚本 `./start.sh [--port N]` 使用项目自身环境，从任意目录启动同源 Web 与 API。默认仅监听 127.0.0.1:8131。脚本不安装依赖、不创建运行、不改环境开关。仅 CLI 初始化的骨架须先安装依赖并完成首次运行。

## 内置演示

主工程中的 `demo/` 是可直接检查的合成业务源码。它使用独立的项目身份，沿用四只虚构证券、60 个交易日的样例。源码包包含样例，wheel 仍只交付框架、Studio 和建仓模板。普通 `init` 与建仓 Skill 继续拒绝在 Git 工作树内创建新仓。

### 每次更新的验证

1. 在仓根执行 `python3 -I scripts/build.py`，有完整缓存时可加 `--offline`。构建持有本工作区独占锁，另一构建返回 `DEMO_BUSY`。候选页面和 wheel 先生成在临时目录。构建检查业务依赖锁，复制演示声明、插件、配置和回归，用候选 wheel 在隔离虚拟环境非 editable 安装。原演示源码和历史业务状态保持不动。
2. 每次都验证项目配置、完整研究与模拟、发布回执、Studio 静态资源和同源 API，并执行演示项目的 unittest。初次验收基准为五类发布、240 条日行情、28 笔模拟成交。准备、校验或回归失败时构建以非零状态退出，不选择新版本。
3. 已验副本按完整摘要保存在 `var/demo/releases/<release>/`。相同输入仍执行干净验证，通过后复核、复用原副本并保留该版本的本地记录。变更使用独立副本。运行标识由框架的业务与环境绑定决定，演示版本同时绑定框架与前端输入、演示源码及实际 wheel。版本变动不会把旧配置、编辑或任务转到新副本。
4. 成功才替换 `frontend/dist/`、`dist/` 中的候选 wheel 及同名摘要。最后原子更新 `var/demo/current.json`，它与版本目录的 `receipt.json` 一致，包含 `release, project, project_id, run_id, wheel, wheel_sha256, source_sha256, demo_sha256, fills, studio`。替换中途异常会回滚。进程硬退出时，下次构建或启动在持锁后先恢复未完成的替换。当前指针提交后仅回收临时替换文件。工作区锁是本地构建与演示入口的协作锁，其他分发工具仍须核对 wheel 与其摘要。
5. 执行 `python3 -I scripts/demo.py --check`，校验当前源码、已发布 wheel、已安装包、演示副本和精确的运行回执。默认 pytest 还通过 `tests/delivery/test_demo_browser.py` 在临时端口实际打开该构建的演示项目，覆盖页面与模型管理流程。改动其他功能时还要在 demo 复验受影响入口。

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
- Studio 提供同源 /studio/、/api/session、/api/artifacts、/api/trace 和 /api/studio 下的 options、plans、jobs、books、templates、profiles、channels、team、teams、models/retry、records、events、preferences、hypotheses、diagnostics。只为当前项目、当前运行开放已核对的发布目录。队列、授权和账户按项目及运行隔离，可复用配置和偏好按项目保存，禁止自由 SQL、脚本、SQL 文件路径、外部数据挂载和真实交易。来源、Host、会话、CSRF、JSON 类型和 1 MiB 写入上限必须校验。
- 任务按 L2/L3/L4 独立执行，可选择登记的插件或按受控假设生成并确认登记新插件，只能使用已声明的参数，结果固定上游版本，参数非法先拒绝。Studio 在打开或恢复私有状态前先取得当前运行的单写锁，保持到服务与后台任务退出。账户支持启动、暂停、恢复、停止，写入幂等键限定资源和请求摘要，控制带预期修订号。事件流支持按序恢复。进程重启不重复已完成事件或候选。模型对接只经受控结构化交接，不默认外发。
- 验收使用两份互不依赖的业务仓、单库与多库合成用例，逐笔对照回放与账户。离散值、键、掩码与顺序相同，浮点绝对容差 1e-12。合成首验规模为数十个日频事件和数只证券；本机预算为单次计算 120 秒、峰值常驻内存 1 GiB、单次业务产物 100 MiB、本地首屏只读请求 5 秒，依赖安装、构建和覆盖率插桩另计。不外推真实市场规模。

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
| `GET /api/studio/production/sources/<source_id>` | 从当前运行读取已保存的受控采集定义，按脚本摘要核对后提供预览。 |
| `GET /api/studio/production/table` | 指定 release_sha256、table，分页 page、page_size，沿用可见表限制。 |
| `POST /api/studio/production` | 相同来源、会话、CSRF、JSON、1 MiB 和命令键规则。generate 绑定 run_id、revision、mode、release、source、message、files、model、confirm_calls 和 prior。cancel 绑定 run_id 与原命令 target。save 绑定 run_id、revision、draft_id、digest 和显式 confirm。 |

新建可省略路由 release。以 `mode=new` 和 `source=auto` 发送独立来源时允许空 release，不接受附件。独立合成行情返回 ready，发布带 independent=true 标识。修改或基于该快照复制的版本保留独立属性，保存只增加版本，不改原选择。研究窗口不满足时保留 RESEARCH_WINDOW_UNMET 警告，独立来源以 independent 替代研究窗口检查。外部数据源仅接受已明确请求且参数精确匹配的 yfinance 日线定义，返回 source_ready 和包含 draft_id、digest、source_id、spec、script、script_sha256、collected=false 的 preview。显式 save_source 复用 save 的确认字段，按会话、运行、修订、Skill 及草稿摘要复核，只存受控参数和脚本摘要。该操作不联网、不执行脚本、不发布行情。幂等重放不重复登记。

模型请求使用当前通道和强度版本，仅允许结构化配方、受控来源定义或澄清问题。单层完整 JSON 围栏可省略语言标签，内容按原协议严格校验。解析和字段失败分别返回 CHANNEL_OUTPUT_PARSE_FAILED 和 CHANNEL_OUTPUT_SCHEMA_INVALID，传输层无效输出仍可返回 CHANNEL_OUTPUT_INVALID，不留原文，不自动重试。发送至模型的请求包含本轮输入和页面标示的元数据，附件内容和原始行情行留在本机。重复命令以资源、命令键、请求摘要及会话校验，调用前持久登记，未知调用不自动重放。草稿按会话隔离，保留在本进程最近 16 份内。服务重启、来源失效或其他操作抢先保存需要重新生成。草稿与清单核验通过后先以原子重命名放入不可变目录，版本登记、L1 选择与保存回执在同一事务生效。没有登记的目录不可见。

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
