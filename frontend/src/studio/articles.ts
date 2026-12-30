import type { GuideTopic } from './guide'

type Pair = [string, string]

const chatModelStep: Pair = [
  '点输入框下方的模型名，在顶部搜索所有智能体和模型，按 Esc 或点面板外关闭。左侧切换智能体只供浏览，点右侧型号才会选用，勾号标明当前选择，也可按 ↓ 进入结果、用方向键浏览、按 Enter 选用。若支持推理强度，点强度值可在面板底部选择档位，档位较多时可拖动滑块。',
  'Click the current model to search all agents and models, then browse agents on the left. Select a model on the right or press ↓ from search, use the arrow keys and press Enter to select. Press Esc or click outside to close, or adjust reasoning effort with the buttons or slider at the bottom when available.',
]

export interface Article {
  title: Pair
  keywords: string
  intro: Pair
  steps: Pair[]
  example: Pair
  fix: Pair
  related: GuideTopic[]
}

// Both languages share stable topic IDs. Text in examples never populates business inputs.
export const articles: Record<GuideTopic, Article> = {
  start: {
    title: ["快速上手","Getting started"],
    keywords: "入门 首页 指引 工作台 新手 quick overview first steps",
    intro: ["第一次使用，先用脚本跑一次研究。","For your first study, use scripts for every role."],
    steps: [
      ["使用 factorlab-init 建仓后，在项目根目录运行 ./start.sh 启动后台和 Web。端口被占用时可用 ./start.sh --port 8147，按 Ctrl+C 停止。", "After factorlab-init, run ./start.sh at the project root to start the API and Web UI together. Use ./start.sh --port 8147 for a different port. Press Ctrl+C to stop."],
      ["在工作台查看当前项目和回放区间，再进入「新建 RSI 研究」。","Check the project and replay interval on the workspace. Select New RSI research."],
      ["如需离线练习，选「已有插件」，填写任务名，选择层级和插件，确认五个角色都使用脚本。普通项目也可从假设生成新插件。","For offline practice, choose Existing plugins, name the study, pick a layer and plugin, and set all five roles to Script. An ordinary project can also generate a plugin from a hypothesis."],
      ["从一次试验开始，核对预算后启动研究。在任务详情查看候选和评分。","Start with a single trial. Check the budget, start the study and inspect candidates and scores in its details."],
    ],
    example: ["把最大代数、每代轮数、每轮候选和预算都设为 1，即可先评估一次。","Set generations, rounds, candidates and budget to 1 to evaluate one trial."],
    fix: ["找不到插件时，请检查当前项目的登记和运行版本。研究结果不会自动替换发布版本。","If a plugin is missing, check the registration and active run. A study never replaces a published version."],
    related: ["research","data"],
  },
  research: {
    title: ["新建 RSI 研究","Create RSI research"],
    keywords: "递归改进研究 因子 参数 实验 插件 lookback drift trend_score ridge leaders count L2 L3 L4 research parameter factor plugin AI 新建研究 AI 修改 对话",
    intro: ["RSI 表示递归改进研究。直接描述要检验的假设，或复用已有插件。","RSI refers to recursive self-improvement. Describe a hypothesis or reuse a plugin."],
    steps: [
      ["选择「从假设生成」和研究层级。L2 构建价格因子，L3 训练均值模型或岭回归，L4 测试排序选股。输入单行假设，最多 500 字，勿填敏感信息。任务名可自动生成。","Choose From hypothesis and a layer. L2 designs price factors, L3 fits mean or ridge models, and L4 tests ranked selections. Use a single line of up to 500 characters without sensitive details. The name can be generated."],
      ["选好模型，点击「生成插件」或按 Enter。每次设计或修订会单独调用模型一次，可能计费。可展开「查看范围」。预览不启动研究。","Choose a model and click Generate plugin or press Enter. Each design or revision uses one potentially billable call. Review the scope before sending. Previewing does not start the study."],
      ["核对计算规则、候选范围、评分指标和版本。修订时附上前一版设计，可在「本次预览历史」对照参数。系统只允许受支持的算子，不执行模型给出的代码。","Check the operation, candidates, metric and version. Revisions include the previous design. Compare parameters in Preview history. Only supported operators run. Model-supplied code cannot run."],
      ["可固定参数，或保留自动搜索。候选数变化时，系统会调整建议预算，保留手动填写的计划。","Fix a value or use auto search. The suggested budget follows the candidate count until you edit the plan."],
      ["核对团队分工和试验预算，点「启动研究」再点「确认启动」。此时才登记新插件并按计划评估。自动角色的模型上限另计，运行结果不会替换原插件。","Review roles and the trial budget. Click Start research and then Confirm start to register the plugin and evaluate candidates. Model roles have a separate limit. Existing plugins stay intact."],
      ["选「已有插件」可手工选择，任务名限 80 字，假设可留空。内置演示或调用被关闭时用这条路径。","Choose Existing plugins to select manually. Use a name of up to 80 characters. The hypothesis is optional. Use this path in the demo or when calls are disabled."],
      ["选择「AI 新建研究」可对话配置 L2 因子、L3 模型或 L4 策略，也可继续用手工表单。在详情点「AI 修改」可复制配置创建新任务，原任务保持不变。","Choose AI new research for L2 factors, L3 models or L4 strategies, or use the manual form. AI edit copies settings from the study details and leaves the original unchanged."],
    ],
    example: ["若项目为 lookback 提供 5、3、8 三个候选，固定为 5 后该参数只保留一个选择。","If lookback offers 5, 3 and 8, fixing it at 5 leaves one choice for that parameter."],
    fix: ["候选不足时，取消固定值或降低试验预算。","When candidates run short, unlock a parameter or reduce the trial budget."],
    related: ["budget","roles"],
  },
  budget: {
    title: ["搜索计划与试验预算","Search plan and trial budget"],
    keywords: "budget 组合 试验次数 超限 代数 轮数 候选 种子 patience candidates min_delta seed invalid_search_space",
    intro: ["预算决定最多评估几组候选。模型调用另有上限。","The trial budget caps candidate evaluations. Model calls have a separate limit."],
    steps: [
      ["计划次数等于最大代数 × 每代轮数 × 每轮候选。三项均为 1 到 10000 的整数。","Multiply generations, rounds and candidates. Each accepts integers from 1 to 10,000."],
      ["试验预算为 1 到 10000 的整数。自动搜索取计划次数和预算的较小值，不能超过可选组合数。","Set a budget of 1 to 10,000 trials. Auto search uses the smaller of the plan and the budget, bounded by the available combinations."],
      ["最小改善量是判定进步的阈值。固定随机种子方便对照。","Minimum improvement sets the progress threshold. Keep the seed fixed to compare runs."],
    ],
    example: ["1 代 × 1 轮 × 3 个候选，预算为 2 时，最多运行 2 次。","1 generation × 1 round × 3 candidates with budget 2 allows at most 2 trials."],
    fix: ["可用组合只有 1 种时，把预算调到 1，或回到研究设置选择自动搜索。","For a single combination, set the budget to 1 or return to Setup and select auto search."],
    related: ["research","roles"],
  },
  models: {
    title: ["创建模型版本","Create a model version"],
    keywords: "通道 强度 模型配置 推理 设置 model configuration reasoning effort provider demo large small channel_revision_stale",
    intro: ["把通道、模型和推理强度保存为可复用的版本。","Save a channel, model and reasoning effort as a reusable version."],
    steps: [
      ["在模型中心展开通道、模型和推理强度字段并选择一项；窄屏下点字段展开选项，选后收起，也可点空白处或按 Escape 关闭。强度可留空，由通道决定。","In the model center, open the channel, model and effort fields and choose an option. On narrow screens, tap a field to expand choices; the list closes after selection or when you tap outside or press Escape. Leave effort blank for the channel default."],
      ["输入配置名称并创建版本。保存仅记录设置，静态检查只核对配置，不会连接服务。","Name and save a version. Saving records settings only. A static check validates configuration without connecting to a service."],
      ["到「研究角色默认」选用版本并保存分工。已有任务继续使用启动时的版本。","Assign the version to a default role and save. Existing studies keep their original versions."],
    ],
    example: ["换模型后，先前模型独有的强度会被清空。请按新模型可用的选项重选。","Switching models clears an unsupported effort. Choose one supported by the new model."],
    fix: ["遇到 CHANNEL_REVISION_STALE，先刷新登记，再选择有效模型和版本。结果未知时请先查回执。","For CHANNEL_REVISION_STALE, refresh the catalog and select a valid version. Check receipts before retrying an uncertain outcome."],
    related: ["agents","roles"],
  },
  agents: {
    title: ["智能体与通道","Agents and channels"],
    keywords: "智能体 通道 配置 检测 试调 连接 agent test connection CLI probe model_calls_disabled",
    intro: ["检测到可执行入口后，还需核对启用状态、调用授权和通道能力。","After discovery, check whether the agent is enabled, authorized and bound to a usable channel."],
    steps: [
      ["在「智能体」按名称或命令搜索。安装环境变化后点「重新检测」。","Search Agents by name or command. Detect again after installing or removing an agent."],
      ["展开智能体设置偏好的模型和推理强度。偏好可带入新配置，已有版本保持不变。","Expand an agent and save its preferred model and effort. Preferences apply to new selections and leave saved versions unchanged."],
      ["普通项目默认允许模型调用，内置演示始终关闭。连接测试会探测通道，确认试调会发送合成请求，可能计费。", "Ordinary projects allow model calls by default. The built-in demo always disables calls. A connection test probes the channel. A confirmed trial sends a synthetic request and may incur charges."],
    ],
    example: ["停用某个智能体会停止新的调用，历史记录和已有分工保留。重新启用不会重发已转人工的请求。","Disabling an agent blocks new calls while preserving history and roles. Re-enabling it does not resend manual handoffs."],
    fix: ["MODEL_CALLS_DISABLED 表示宿主已禁用调用或处于内置演示。可改用脚本或人工交接。在普通项目中，启动前设置 FACTORLAB_ENABLE_MODEL_CALLS=0 可关闭调用。保存配置不会发起模型请求。", "MODEL_CALLS_DISABLED indicates a host restriction or the built-in demo. Choose Script or Manual. To disable calls in an ordinary project, set FACTORLAB_ENABLE_MODEL_CALLS=0 before launching. Saving settings never calls a model."],
    related: ["models","roles","history"],
  },
  history: {
    title: ["项目偏好与历史版本","Project preference history"],
    keywords: "偏好 历史 跨运行 版本 默认 恢复 保存 history preferences restore restart migration",
    intro: ["进入「模型与角色」的「历史版本」，可查看项目保存的分工、智能体及对话选择。","Open History in Models & roles to review project assignments, agents and chat selections."],
    steps: [
      ["模型版本、默认分工和团队及研究模板按项目保存。服务重启或切换运行后可继续使用。","Saved models, role defaults and team and study templates stay with the project after a restart or run change."],
      ["每层会记住明确选择的模型和推理强度。搜索和浏览不保存选择。连续选择后切页，系统会按原层级完成保存。恢复旧版后会核对可用性，已停用或失效时请重新选择。","Each layer remembers your chosen model and effort. Browsing makes no change. Queued choices finish saving to their original layer when you leave the page. Saved channel versions are checked before use. Choose again if disabled or stale."],
      ["在历史列表核对默认智能体、启停或模型偏好后点「恢复此版本」。读取失败可点「重新读取偏好」。调用授权、试调、任务、模拟账户和账本不会随配置迁移。","Review the default agent, availability or model preference and choose Restore version. If loading fails, choose Reload preferences. Permissions, trials, jobs, accounts and ledgers do not transfer with settings."],
    ],
    example: ["L2 选择的推理强度不会覆盖 L3，返回 L2 可沿用上次选择。","Your L2 effort does not change L3. Returning to L2 restores its last choice."],
    fix: ["偏好无法读取或版本冲突时先刷新，核对后再选择。升级检测到多个旧配置时，请核对历史再恢复。","Refresh if preferences are unavailable or changed elsewhere. Review the history before restoring conflicting older settings."],
    related: ["models","agents","templates"],
  },
  roles: {
    title: ["团队角色与调用上限","Roles and model call limits"],
    keywords: "角色 额度 上限 分工 团队 调用次数 试调 researcher shared limits lead reviewer manual model calls team",
    intro: ["脚本自动推进，人工等待回复。自动模型需要宿主授权和本次启动确认，可能收费。","Scripts advance automatically. Manual roles wait for a reply. Automated roles require host permission and your confirmation for this run. Charges may apply."],
    steps: [
      ["负责人、研究员、算法、审查依次处理。复盘从第二个候选开始。窄屏角色矩阵中，模型与强度字段同样可展开点选。","Lead, researcher, engineer and reviewer act in order. The analyst joins from the second trial. In the narrow role matrix, model and effort fields also expand for tap selection."],
      ["在研究团队设置 0 到 10000 次共享额度。角色上限留空时跟随共享额度，填 0 会转人工。","Set 0–10,000 shared calls in Team. Blank role limits inherit this cap. Zero routes to a manual handoff."],
      ["角色和共享上限同时生效。失败和重试也消耗额度。","Shared and per-role limits both apply. Failures and retries also use the allowance."],
    ],
    example: ["共享 12 次、研究员 2 次时，研究员最多调用 2 次，全队合计不超过 12 次。","With 12 shared calls and 2 for the researcher, the researcher can use at most 2 of the team’s 12 calls."],
    fix: ["默认分工只影响新研究。在当前草稿中选择「恢复团队默认」会重载分工并清空本次角色上限。","Defaults apply to new studies. Restoring the team defaults reloads assignments and clears per-role limits in this draft."],
    related: ["models","handoff"],
  },
  templates: {
    title: ["模板与复用","Reuse templates"],
    keywords: "套用 复制 克隆 模板 template reuse copy clone save draft",
    intro: ["研究模板保存试验配置，团队模板保存角色选择和上限。","Study templates store trial settings. Team templates store role assignments and limits."],
    steps: [
      ["用「已有插件」配置研究后，保存一份命名模板。新设计的插件需先确认启动并登记，之后可在该运行的已有插件中选择。","Use Existing plugins to configure a study and save a named template. Start a new design first to register it in this run."],
      ["到研究列表选择模板，核对参数、团队和上限。","Choose a template in Research. Check parameters, roles and limits."],
      ["要复用分工，在「模型与角色」进入角色分工，存为团队模板。","To reuse roles, open Roles under Models & roles and save a team template."],
    ],
    example: ["复制一份 drift 研究，修改预算，比较不同试验设置。","Duplicate a drift study and adjust the budget to compare plans."],
    fix: ["从模板创建新研究后，先核对假设与版本。模板不保存模型调用授权。","Check the hypothesis and pinned versions when creating a study from a template. Templates never store permission to call models."],
    related: ["research","roles","compose"],
  },
  books: {
    title: ["新建模拟盘与日期","Create a simulation and set dates"],
    keywords: "模拟盘 时间 起止 结束 日期 标的 本金 初始资金 交易日 账户 date replay UTC daily benchmark symbols account paper trading AI 新建模拟盘 AI 修改 对话",
    intro: ["用已冻结的策略方案创建独立模拟账户。历史回放按事件推进，逐日模拟按交易日推进。","Create a separate account from a frozen strategy. Replay advances by event, daily simulation by session."],
    steps: [
      ["填写账户名称和初始资金。首次加载策略方案时会保留你已输入的金额、日期、标的和成本。主动切换方案后，请重新核对区间、标的和成本。","Enter the account name and starting cash. When the first plan loads, it preserves any cash, dates, symbols and costs you entered. Changing plans resets the dates, symbols and costs."],
      ["按 UTC 选择方案范围内的日期，包含开始日，不含结束日。","Choose dates within the plan in UTC. Include the start and exclude the end."],
      ["在方案允许范围内填写标的，使用逗号或空格分隔。核对成本和固定基准后启动。","Separate eligible symbols with commas or spaces. Check costs and the fixed benchmark before starting."],
      ["点「AI 新建模拟盘」进入对话页。在已有账户详情点「AI 修改」只复制起始配置，不复制持仓或账本，旧账户保持不变。","Select AI new simulation or open an account and select AI edit. Only the starting settings are copied, not positions or the ledger. The old account stays unchanged."],
    ],
    example: ["想包含 3 月 21 日的交易，结束日应填 3 月 22 日。","To include trading on March 21, enter March 22 as the end date."],
    fix: ["若没有共同交易日，调整日期后再比较。模拟不接入券商。","If there are no shared sessions, adjust the dates. This simulation has no broker connection."],
    related: ["costs","data"],
  },
  costs: {
    title: ["费率、滑点与成本","Fees and slippage"],
    keywords: "费用 成交 交易成本 手续费 滑点 基点 费率 bp bps fee slippage trading cost commission",
    intro: ["1 bp 是万分之一，即 0.01%。两个输入都以基点为单位。","One basis point is 0.01%. Both fields use basis points."],
    steps: [
      ["按成交金额计算手续费。10 bp 表示 0.10%。","Fees use the traded amount. 10 bp means 0.10%."],
      ["滑点会提高买入价格，降低卖出价格。","Slippage raises the buy price and lowers the sell price."],
      ["比较不同成本时，可复制模拟盘，只调整费率和滑点，再选择共同区间对比。","Duplicate an account, change only costs, then compare returns over the shared interval."],
    ],
    example: ["费率 3 bp，滑点 2 bp。每 10,000 名义成交额的单边成本约为 5。","At 3 bp fees and 2 bp slippage, one trade of 10,000 costs roughly 5."],
    fix: ["请填写非负数字。要模拟 0.10% 费率，请填 10。","Use nonnegative values. Enter 10 for a 0.10% fee."],
    related: ["books","records"],
  },
  data: {
    title: ["数据版本与血缘","Data versions and lineage"],
    keywords: "血缘 行情 版本 数据 上游 D F M S B 依赖 数据中心 新建 AI 修改 L1 bars 对话 生产 lineage data center releases bars fills production chat 采集脚本 collector collect.py 转存 旧 pin 采样",
    intro: ["沿着当前项目的发布记录，确认一次回放使用了哪些输入。","Follow published inputs to understand which data a replay used."],
    steps: [
      ["在数据中心点选数据、因子、模型、策略或回放层卡片；选中层会高亮，样例版本和预览表会一起更新。","In Data center, tap a data, factor, model, strategy or replay card. The active layer highlights and the sample version and table preview update together."],
      ["点直接依赖可查看上游版本和数据表。由已有行情修改或复制的版本会标出原版，从零新建的行情没有父版本。","Choose a direct input to inspect its version and table. Edits and copies point to the original release. Prices created from scratch have no parent."],
      ["选择数据表，逐页查看记录。筛选只作用于当前页，列名和数据原样显示。","Choose a table and browse records page by page. Filtering applies to the current page. Column names and data are unchanged."],
      ["点「＋」从零新建。查看其他层或仅含财报的版本时，点页首「新建数据源」。只有「AI 修改」需要先选带 bars 的 L1 行情。","Use + to start from scratch. On another layer or a reports-only release, choose New source at the top. Only AI edit requires an L1 release with bars."],
      [
        "数据中心「采集脚本」列出项目采集脚本的标题、来源、脚本路径与摘要、状态和已采集标志、最近尝试及上次有效版本（表、行数、范围、文件、发布摘要）与可直接复制的本地命令；点击可打开详情查看完整脚本原文、表结构和分页样本。超出 JavaScript 安全整数范围（±9,007,199,254,740,991）的整数以完整十进制文本显示。刷新、重试和翻页只发送读取请求，不会自动执行、联网或转存。若详情或样本提示系统正忙，稍后点击该提示旁的「重试」。",
        "Collection scripts in Data center lists each project collection script with its title, provider, script path and digest, status and collected flag, last attempt, last valid snapshot (table, rows, range, files and release digest) and a copyable local command. Open details to review the full script text, table schema and paged samples. Integers outside JavaScript’s safe range (±9,007,199,254,740,991) are displayed as exact decimal text. Refresh, retry and paging only send read requests and never execute, fetch data or transfer automatically. If details or samples report that the system is busy, wait and select Retry beside the message.",
      ],
      [
        "在「已保存的数据源」中，未转存的旧 yfinance 来源会显示转存入口：先取得并审阅转换后的完整脚本预览，确认后才写入项目采集脚本；刷新或读取不会自动转存，旧 pin 与旧脚本摘要保持可见，转存成功后显示新的采集状态、命令和读回信息。运行采集命令后可折叠再展开旧来源，读取最新结果。若确认转存时提示系统正忙，预览会保留，稍后可再次确认。若转存结果未知，请先点「核对来源记录」，再决定是否手动重试。",
        "Under Saved data sources, a legacy yfinance source that has not been transferred shows a transfer entry: first preview and review the full converted script, then confirm to save the project collection script. Reading or refreshing never transfers automatically; the legacy pin and script digest stay visible, and after transfer the mapped collector status, command and readback are shown. After collecting locally, collapse and reopen the legacy source to read the latest result. If transfer confirmation reports that the system is busy, the preview stays open so you can confirm again later. If the transfer outcome is unknown, choose Check source record before retrying manually.",
      ],
    ],
    example: ["从 B 回放检查 S 策略，再查看 M 模型、F 因子和 D 数据。","Trace B replay to S strategy, M model, F factor and D data."],
    fix: ["找不到行时，请清除筛选并检查层级。从零新建无需先选行情。查看外部采集定义时，请打开「已保存的数据源」。","Clear the filter and check the layer if rows are missing. Start a new source without selecting a price release. Find external collection plans under Saved data sources."],
    related: ["produce","research","books","compose"],
  },
  produce: {
    title: ["用对话制作 L1 行情","Author market data with chat"],
    keywords: "L1 行情 对话 新建 修改 AI 文字 生成 数据源 附件 CSV 模型 推理强度 离线 内置规则 确认 预览 脚本 产物 校验 保存 新版本 原版本 取消 停止 回执 produce production chat attach model effort preview save 采集脚本 采集方案 collector collect.py collect 依赖 沙箱 联网 转存 source_id current.json",
    intro: ["在数据中心点 ＋ 或「新建数据源」从空白开始，选中带 bars 的行情后可用 AI 修改。","Use + or New source in Data center to start from scratch. Select a release with bars for AI edit."],
    steps: [
      ["默认「从零新建」，可以直接输入“创建 3 只虚构证券、10 个交易日的合成日线”。独立来源可以保存，之后点「AI 修改」继续调整。研究窗口不匹配会另行提示。", "From scratch is the default for new sources. Try “Create synthetic daily bars for 3 symbols and 10 trading days”. Save the independent source and use AI edit to change it later. A warning indicates when the current study needs a different time window."],
      ["输入“用 yfinance 获取 QQQ 最近 10 个交易日的日线”，预览后点「保存数据源」。写“近 10 天”会按自然日计算。保存定义不会联网。「未采集」表示 Studio 里只有定义。可从「已保存的数据源」下载脚本，获准后在独立目录运行并传 --collect。", "Try “Use yfinance for QQQ over the last 10 trading sessions”. For a range measured in calendar days, say “last 10 days”. Review the plan and choose Save data source. Not collected means Studio has only the definition. Download the script under Saved data sources. Run it with --collect in a separate folder only after you have permission to retrieve data."],
      ["也可以选当前行情、合成行情、示例 CSV，或用回形针添加本地 CSV 和一份不超过 4 KiB 的 TXT/MD 字段映射。", "Alternatively choose current prices, synthetic data or the example CSV, or attach local CSV files and one optional TXT/MD field mapping of up to 4 KiB."],
      ["点示例建议会把文案填入输入框而不会发送；Enter 发送，Shift + Enter 换行，输入法组字时不发送。本地 CSV 每次最多 5 份附件，单份 CSV 不超过 768 KiB。更换数据源或附件会清除上次草稿的保存状态并按新的上下文继续；修改输入框文字后也不能直接保存旧草稿。","Example suggestions fill the input without sending. Enter sends, Shift + Enter adds a line, and IME composition does not send. Local CSV accepts up to 5 files in total and 768 KiB per CSV. Changing the source or attachments clears the previous draft’s save state and starts a new context; editing the input text also prevents saving the old draft directly."],
      chatModelStep,
      ["内置离线规则不调用外部模型。使用外部模型时，输入框下方显示接收通道，点「查看范围」核对本轮文本、模型、强度、字段和计数。使用当前行情时，规划提示说明本地核验的可用操作，具体版本标识留在本地。点击发送或按 Enter 仅授权本轮，可能计费，附件原文、行情原始行和脚本不会隐式发送。", "Built-in offline rules make no external model call. View scope shows the channel, message, model, effort, field names and counts. For current data the planner receives locally verified operations. Version identifiers stay local. Click Send or press Enter to authorize this turn only. Charges may apply. Attachment contents, raw rows and original scripts stay local."],
      ["只查数据时会得到说明或追问。复制时先选行情，追加交易日需要可复现的合成序列。导入 CSV 会在本地校验原表。新建本地采集脚本时若未给文件名，请核对预览约定的项目相对文件名，运行前自行放好文件。", "Data questions return information or a clarification. Select a snapshot before copying. Appending sessions requires reproducible synthetic data. CSV inputs are checked locally. If you omit a local collector filename, review the proposed project-relative filename and supply that file before running."],
      ["导入 CSV 或修改当前行情时，若明确要求调整收盘可知时间但未指定分钟数，请在预览里核对建议值，确认后才保存。", "When importing CSV or editing current data, if you request a close availability change without specifying minutes, review the proposed delay and confirm to save."],
      ["CHANNEL_OUTPUT_PARSE_FAILED 表示回复不是单个有效 JSON，CHANNEL_OUTPUT_SCHEMA_INVALID 表示字段或取值不符合要求。复制、导入、延迟或追加与本轮明确要求不符时不会生成预览。输入会保留，可改写后手动重新发送，系统不会自动重试或提高强度。", "CHANNEL_OUTPUT_PARSE_FAILED means the reply could not be parsed as one JSON object. CHANNEL_OUTPUT_SCHEMA_INVALID means the fields or values are invalid. A copy, import, delay or extension that does not match the requested change produces no preview. Edit the preserved message and send again. There is no automatic retry or effort increase."],
      ["发送后显示真实状态，可停止生成并保留输入；停止会放弃该次结果并忽略迟到响应，不自动保存。","After sending, watch the real status. You can stop generation to keep the input; stopping discards that result, ignores late replies and never saves automatically."],
      ["在行情草稿中预览样本、行数、脚本差异和产物。原项目脚本只显示重建示意。保存前会核对日频结构、事件与可知时间、清单及脚本。第五项是普通版本的研究窗口校验或独立来源校验。若出现 NO_CLOSE_AT_SIGNAL，收盘信号时点没有可用的当日收盘价，L1 数据仍可保存，依赖该价格的研究可能无法训练。", "Review sample rows, counts, script changes and artifacts. The original project script is shown as a reconstruction. Saving checks daily structure, event timing, the manifest and the script. The fifth check is the research window for ordinary releases or the independent source check for standalone data. NO_CLOSE_AT_SIGNAL means the close is unavailable at the close signal. L1 data can still be saved, but a study that needs this price may fail to train."],
      ["核对基准版本，点「保存为新版本」并确认。保存后会打开新版本。普通版本成为默认行情，独立来源保留原默认选择。原行情、既有研究、回放和模拟账户不变。回执未知时先查操作记录，版本冲突时重新生成。","Check the baseline and choose Save as new version, then confirm. The saved version opens in Data center. An ordinary release becomes the default. Saving an independent source keeps the default selection unchanged. The original release, studies, replays and accounts stay intact. Check the activity log if the outcome is unknown. Generate again if versions conflict."],
      [
        "新建来源并明确要求采集时，对话可生成任意来源的采集方案（collector）。先审阅完整脚本、来源、依赖和访问需求；保存前不会自动保存、运行或联网，Studio 不会执行采集脚本。",
        "When a new source explicitly asks for collection, chat can generate a collector plan for any source. Review the full script, source, dependencies and access needs first; nothing is saved, run or fetched automatically before you confirm, and Studio never executes the collector script.",
      ],
      [
        "新脚本若直接使用仅在同级函数内部导入的名称，预览和保存会被拒绝。请让用到该名称的函数各自导入或传参，再审阅新草稿。仍可查看旧脚本及最近失败记录。静态检查不能保证运行成功。",
        "Preview and save reject new scripts that directly use a name imported only inside a sibling function. Import it in each function or pass it as an argument, then review the new draft. You can still view existing scripts and their latest failure. Static checks cannot guarantee a successful run.",
      ],
      [
        "确认保存时只提交服务端草稿标识（draft_id、revision、pin），不发送脚本正文。服务端按来源 ID 将脚本保存到项目 production/collectors/<source_id>/collect.py；同内容幂等，遇到来源冲突时会保留预览，可在核对后手动确认重试。若提示系统正忙，预览会保留，稍后可再次确认保存。版本或草稿过期时需重新生成。保存不会自动重试。保存不改插件注册或原生产脚本。",
        "Confirming sends only the server-validated draft identity (draft_id, revision, pin), never the script text. The server saves the script under the project at production/collectors/<source_id>/collect.py; identical content is idempotent while a source conflict keeps the preview available for a manual retry after review. If the system is busy, the preview stays open so you can confirm the save again later. Generate a new draft if the revision or draft has expired. Saving never retries automatically. Saving does not change plugin registration or existing production scripts.",
      ],
      [
        "请在项目根目录的本地终端由你自己执行 .venv/bin/python -I -m factorlab collect <source_id> [--project DIR]。依赖需由你确认并自行安装，框架不会隐式安装；脚本以你的用户权限运行，可联网或访问本地资源，不是沙箱，请先审阅完整脚本并决定是否运行。",
        "Run .venv/bin/python -I -m factorlab collect <source_id> [--project DIR] yourself in a local terminal at the project root. Review and install dependencies yourself because the framework never installs them; the script runs with your user permissions, can access the network or local resources and is not sandboxed, so review the full script before deciding to run it.",
      ],
      [
        "运行成功后框架自动校验并登记 SQLite 快照与 manifest，可在数据中心「采集脚本」读回最新有效版本、表、行数、范围、文件、摘要和分页样本。运行失败保留上次有效版本并记录脱敏错误码；完整性错误拒读且不显示为已采集。采集 ≠ 研究发布，不改变 current.json 或 L1 发布，用于研究前仍须 L1 校验与发布。",
        "After a successful local run the framework validates and registers the SQLite snapshot and manifest; read back the last valid snapshot, table, rows, range, files, digest and paged samples under Collection scripts in Data center. A failure keeps the last valid snapshot and records a safe error code; integrity errors refuse reading and are never shown as collected. Collection is not a research release: it does not change current.json or L1 releases, and research use still requires L1 validation and publication.",
      ],
      [
        "「已保存的数据源」中未转存的旧 yfinance 来源可显式转存到项目采集脚本：先点击生成转换预览并审阅完整 collect() 脚本，再确认后写入项目的 production/collectors 目录。转存不改变旧 pin 或旧脚本，也不会执行脚本或联网；读取或刷新页面不会自动预览或转存。",
        "A legacy yfinance source that has not been transferred can be explicitly transferred from Saved data sources: first generate a conversion preview and review the full collect() script, then confirm to write it under production/collectors in the project. Transfer does not change the legacy pin or script, never executes the script or accesses the network, and reading or refreshing the page never triggers a preview or transfer.",
      ],
    ],
    example: ["在内置合成行情上先发送「追加 5 个交易日」，再发送「收盘后 3 分钟才可知」，即可比较每次草稿的差异。","On built-in sample data, send Append 5 sessions, then make close bars available 3 minutes after close, and compare each draft."],
    fix: ["内置规则无法理解时请调整需求或改用示例 CSV；附件超过名称、大小或编码限制时会直接拒绝，不会读取本机路径。保存或发送失去回执时不要重复提交，先核对操作记录与版本列表。保存或转存遇到来源冲突时，请核对预览后手动确认。遇到修订过期或草稿失效时，请重新生成预览。采集失败保留上次有效版本。","If built-in rules cannot understand a request, adjust it or use example CSV. Attachments beyond name, size or encoding limits are rejected without reading local paths. After a lost receipt, check the activity log and version list instead of resubmitting. If saving or transferring encounters a source conflict, review the preview and confirm manually. If the revision or draft has expired, generate a new preview. A failed collection keeps the last valid snapshot."],
    related: ["data","models","records","compose"],
  },
  handoff: {
    title: ["处理人工交接","Review a handoff"],
    keywords: "人工 审查 交接 接管 等待 重试 handoff waiting manual approval test_interrupted",
    intro: ["选择人工交接或用尽调用额度后，任务会等待你回复。","Manual roles and exhausted limits can leave a job waiting for review."],
    steps: [
      ["在角色分工中选择人工。单一交接模式可先在「交接配置」填写名称，选人工回复并保存。","Set a role to Manual. For a single handoff, name a manual profile under Handoff and save it."],
      ["从工作台进入等待交接的任务，核对版本、候选和角色。","Open a waiting task from the workspace. Review its version, candidate and role."],
      ["审查角色选择是否通过。研究员和算法从可选参数中提议，负责人和复盘填写方向说明。","Reviewers approve or decline. Researchers and engineers propose allowed parameters. Leads and analysts provide direction."],
    ],
    example: ["审查角色可以在 L3 候选提交后确认方案。","A reviewer can confirm an L3 proposal after submission."],
    fix: ["真实操作结果未知时先核对回执。不要直接重复发送请求。","For an uncertain operation, check the receipt before sending anything again."],
    related: ["records","roles"],
  },
  records: {
    title: ["操作记录与恢复","Activity and recovery"],
    keywords: "操作记录 回执 未知 失败 重试 恢复 诊断 日志 错误码 追踪 ID log receipts trace_id diagnostics retry operation failed error interrupted AI 对话 启动 未知",
    intro: ["最近 200 条回执按当前项目和运行隔离。","Inspect the latest 200 receipts for the active project and run."],
    steps: [
      ["在操作记录中按业务类型筛选。","Filter the activity log by workspace."],
      ["在诊断面板按组件、错误码、级别或时间筛选。点「查看错误」或输入追踪 ID 核对页面、接口和模型事件。同一错误码涉及至少三条独立追踪才标为频繁。","Filter diagnostics by component, code, level or time. Click Trace error or enter a trace ID to connect browser, API and model events. A frequent error affects at least three distinct traces."],
      ["核对模型结果、格式、耗时和已知费用。未提供的计量标为未知。诊断只保留脱敏摘要，不保存原始对话。","Check the model result, format, elapsed time and known cost. Unreported usage is unknown. Diagnostics keep safe summaries and omit raw conversations."],
      ["项目在 artifacts/logs/ 保存受管日志，总量 100 MB，最多 7 天。清理不影响业务回执。在项目根用 .venv/bin/factorlab logs --trace-id 加完整 ID 可只读排查。","Project logs in artifacts/logs/ share a 100 MB cap and expire after 7 days. Receipts are kept separately. In the project root use .venv/bin/factorlab logs --trace-id followed by the full ID."],
      ["输入对象 ID 或命令 ID 过滤记录，展开请求摘要。","Filter by object or command ID and expand the request digest."],
      ["选择可跳转的对象编号，查看对应研究、模拟盘或设置。","Open a linked object ID to view the study, account or settings."],
      ["对话生成或启动超时等未知结果，先核对操作记录与列表，不要重复提交。","For an unknown result such as a chat generation or start timeout, check the activity log and list first and do not submit again."],
    ],
    example: ["启动研究未收到回执时，先核对启动记录与任务列表。","If a start receipt is missing, check the log and task list first."],
    fix: ["结果未知时先核对回执。同一页面会话内以原参数重试可沿用未决命令 ID。刷新页面后不会保留该 ID。","Check receipts for uncertain outcomes. Retrying unchanged inputs in the same page session reuses a pending command ID. Reloading loses that ID."],
    related: ["handoff","models"],
  },
  compose: {
    title: ["用对话新建研究与模拟盘", "Create studies and simulations with chat"],
    keywords: "AI 新建研究 AI 修改 AI 新建模拟盘 L2 L3 L4 L5 对话 差异 预览 确认启动 离线 模型 Skill 恢复原配置 命名为 切换 计划 预算 试验上限 chat diff preview confirm start offline model skill restore rename lookback seed trials mode replay daily symbols initial_cash fee_bps slippage_bps benchmark ASSISTANT_INVALID_DRAFT 操作记录",
    intro: [
      "先说想改什么，再看参数差异。确认启动前，草稿只供预览。",
      "Describe a change and inspect the settings. Nothing starts until you confirm the draft.",
    ],
    steps: [
      [
        "点「AI 新建研究」选择 L2 因子、L3 模型或 L4 策略，或点「AI 新建模拟盘」进入 L5，也可用手工表单。在详情点「AI 修改」会锁定原层级与原目标，确认后只复制配置创建新任务或新模拟账户，旧对象与历史不变。L5 修改只复制起始配置，不复制持仓或账本。",
        "Select AI new research for L2 factor, L3 model and L4 strategy or AI new simulation for L5. Manual forms remain available. Select AI edit in the details to lock the original layer and target and copy the settings to a new study or account (L5 starts without positions or the ledger), so old objects and history stay unchanged.",
      ],
      [
        "可多轮修订。点示例建议只填入输入框、不会发送。Enter 发送，Shift+Enter 换行，输入法组字时不发送。",
        "Revise over multiple rounds. An example suggestion only fills the input without sending. Enter sends, Shift+Enter adds a line, and IME composition does not send.",
      ],
      chatModelStep,
      [
        "内置离线规则不调用外部模型。试试「使用当前配置」「恢复原配置」「命名为 对照组」或 lookback=auto。L2–L4 只做脚本评估，不继承自动角色、人工交接或模型调用权限。",
        "Built-in offline rules do not call an external model. Try Use current settings, Restore original settings, name=Control or lookback=auto. L2–L4 use script evaluation only, without inheriting automated roles, manual handoffs or model permissions.",
      ],
      [
        "研究预算只限制试验次数，不会增加候选数。「搜索 2 组」会解除全部固定，从已登记的参数中比较两组。L5 的初始资金至少为 1，费率和滑点各为 0 至小于 10000 个基点，标的和日期须在冻结计划内，含起始日、不含结束日。",
        "Increasing the budget alone adds no candidates. Use Search 2 trials to unlock all fixed parameters and compare two combinations. L5 requires initial_cash of at least 1, fees and slippage below 10000 bp and at least zero, and plan symbols and dates with an inclusive start date and exclusive end (end_excl).",
      ],
      [
        "选择真实模型后，点「查看范围」可核对本轮文本、模型通道、推理强度、层级和 Skill，查看不会调用模型。点击发送或按 Enter 仅授权本轮，修改后须主动再次发送。模型只能建议参数或提问，不执行代码，失败不会自动换用其他模型或离线规则。",
        "View scope shows the message, channel, model, effort, layer and Skill and makes no call. Click Send or press Enter to authorize this turn only. Models can only suggest settings or ask a question, with no automatic fallback on failure.",
      ],
      [
        "范围详情显示上轮草稿或起始配置。研究发送插件、版本、可选值、固定参数、代数、轮数、候选数、预算、耐心代数、最小改善量和种子。模拟发送当前资金、费用、滑点、标的、区间、模式、固定基准及计划允许的标的和日期。",
        "Scope details show the last draft or initial settings. Research sends the plugin, version, choices, fixed values, generations, rounds, candidates, budget, patience, minimum improvement and seed. Simulations send cash, fees, slippage, symbols, dates, mode, benchmark and the plan’s allowed dates and symbols.",
      ],
      [
        "本轮主动输入的名称会随文本发送。已有名称、项目标识、策略路径和摘要、账本、原始行情、源码、历史消息和角色设置不会自动发送。请勿输入凭据。",
        "A name you type in this message is sent with the text. Existing names, project IDs, strategy paths and digests, ledgers, raw quotes, code, previous messages and role settings stay local. Keep credentials out of the message.",
      ],
      [
        "在「原值 → 草稿」核对差异、预算和实际试验上限，或模拟资金、区间与成本。展开可看完整摘要。点「启动新任务」或「启动新模拟账户」，核对名称（1–80 字）再点「确认启动」，随后进入新详情页。",
        "Check changes, the budget and trial cap, or simulation cash, dates and costs. Expand the details for full digests. Select Start new study or Start new simulation, review the name (1–80 characters) and choose Confirm start to open the new details.",
      ],
      [
        "停止会弃用本次结果，已发出的调用可能计费。切换层级或方案时若有未发送的输入，请先确认。重置、离开或刷新会清空对话和草稿，打开帮助或切换语言会保留输入。",
        "Stopping discards the result, though a sent call may still be billed. Confirm before changing a layer or plan with unsent input. Resetting, leaving or reloading clears the conversation and draft, while help and language changes keep your input.",
      ],
    ],
    example: [
      "在合成项目中，L2 先发 lookback=3，再发 seed=42。L3 试试 ridge=0.1 和「命名为 正则化对照」。L4 先发 count=1，再发「搜索 2 组」。L5 先发 initial_cash=1000，再发 fee_bps=10, slippage_bps=0。",
      "On the sample project, try lookback=3 then seed=42 for L2. Use ridge=0.1 then name=Control for L3, count=1 then Search 2 trials for L4, and initial_cash=1000 then fee_bps=10, slippage_bps=0 for L5.",
    ],
    fix: [
      "没有可用插件或方案时，先检查当前项目。草稿失效（ASSISTANT_INVALID_DRAFT）需重新生成。结果未知时先查操作记录与列表，避免重复提交。确认启动记录的对象编号可用于查找实际启动回执。",
      "Check the project if no plugin or plan is available. Regenerate an expired draft (ASSISTANT_INVALID_DRAFT). If the outcome is unknown, look up the confirmation’s object ID in the activity log and check the list before resubmitting.",
    ],
    related: ["research","books","models","produce","records"],
  },
}
