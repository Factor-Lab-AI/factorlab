# FactorLab

FactorLab 把数据发布、因子研究、模型训练、策略评估和本地模拟放在一个可安装的 Python 包里。一个业务 Git 仓只需维护自己的四类插件、配置和测试。每个仓独立保存数据快照、因子、模型、回放和账户。Studio 随框架安装。

## 先试内置演示

[demo/](demo/) 是主工程自带的 `factorlab-demo`。在框架仓根目录运行下面两条命令。构建需要 Python 3.11+、uv、Node 22.12+ 和 pnpm 10.15.1，缓存齐备时可在构建命令末尾加 `--offline`。

```sh
python3 -I scripts/build.py
python3 -I scripts/demo.py
```

打开 [演示工作台](http://127.0.0.1:8131/studio/) 或 [模型与角色](http://127.0.0.1:8131/studio/#/settings)。页面自动识别 [Orca 1.4.322 的全部 47 个智能体](docs/agents.md)对应的命令。展开已检测项可查找模型、保存推理强度和分工。未安装的项可预览候选。也可以选择 `DEMO` 通道。演示不启用真实调用。体验完整研究时，选用脚本或人工交接。端口冲突可用 `--port 8147`。

每次标准构建都会用候选 wheel 在干净副本上验证演示。已经通过本启动器打开的演示会跟随通过验证的新版本，刷新页面即可查看。相同版本保留本地记录，构建失败保留上一版。用 `python3 -I scripts/demo.py --check` 核对版本与运行编号。详见[演示说明](demo/README.md)和[验证契约](docs/contract.md#内置演示)。

## 在 Studio 中查找功能与帮助

右上角的 **EN / 中文** 可即时切换语言。点侧栏「帮助中心」或按 `⌘ K`（Windows 和 Linux 用 `Ctrl K`）查找页面与双语文档。表单里的操作指南会跟随当前步骤，按 `Esc` 关闭后继续填写。也可以直接打开[帮助中心](http://127.0.0.1:8131/studio/#/help)。

- 在工作台查看当前发布的策略回放。鼠标、触摸和方向键都能逐点读数。点「等待交接」进入任务看板，按层级筛选，打开选中任务的详情再处理交接。
- 新建研究可以在同一页填写全部参数，也可以点「研究设置」「团队分工」「搜索计划」逐步编辑。「模型与角色」可单独查看一个配置分区，点「显示全部」回到完整表单。
- **新建 RSI 研究** 支持[从假设生成插件](docs/hypotheses.md)。先选 L2、L3 或 L4，输入假设，选模型后生成并核对参数范围。每次生成或修订单独授权一次设计调用。确认启动后才登记插件并使用试验预算。原来的「已有插件」入口仍可离线使用。
- 在 **模型与角色 → 历史版本** 可核对和恢复项目偏好。模型配置、智能体启停和偏好、角色分工、模板及每层对话选择可在同一项目重启、切换运行后继续使用。[了解恢复范围](docs/models.md#项目偏好和历史)
- 遇到错误可点 **查看错误**，或到 **操作记录** 的[诊断面板](docs/diagnostics.md)按追踪 ID 查页面、接口和模型结果。项目内的 `artifacts/logs/` 按 100 MB 和 7 天滚动清理，不影响操作回执或研究产物。
- 需要核对提交结果时，到「操作记录」按对象或命令 ID 检索。在「数据中心」选择发布层级、版本和数据表，筛选只覆盖当前页。
- 在数据中心点 **＋** 或 **新建数据源**，直接描述需要的合成行情或 yfinance 日线来源。选择已有行情后也可点 **AI 修改**。发送前可展开 **查看范围**。保存外部来源只登记定义，下载的脚本须在获得数据访问许可后另行运行。详见[用对话制作 L1 行情](docs/l1-production.md)。
- 在「RSI 研究」点 **AI 新建研究** 选择 L2 因子、L3 模型或 L4 策略，在「模拟盘」点 **AI 新建模拟盘** 配置 L5。也可在详情点 **AI 修改**，从原配置开始多轮修订。核对差异并确认后才会创建独立任务或账户。原表单继续可用。示例与授权范围见[用对话配置研究与模拟盘](docs/layer-chat.md)。

语言偏好保存在本浏览器的当前站点。切语言和查看帮助会保留当前表单，离开业务页面或刷新前请先保存需要复用的配置。详细口径见 [Studio 交互与帮助](docs/contract.md#studio-交互与帮助)。

## 从零创建业务仓

在已构建的框架仓中运行下面的命令。样例需要 Python 3.11+、uv、Git 和一个本地目录。支持 macOS 与 Linux 的 POSIX 文件系统。若缓存已齐，可在建仓命令末尾加 `--offline`。

```sh
python3 -I skills/factorlab-init/scripts/create.py "$HOME/my-lab"
cd "$HOME/my-lab"
.venv/bin/factorlab verify
./start.sh
```

根目录的启动脚本使用本项目的环境同时提供 API 和 Web。也可以从其他目录运行 `"$HOME/my-lab/start.sh" --port 8147`。默认端口为 8131，按终端打印的地址打开 [本地 Studio](http://127.0.0.1:8131/studio/)，按 Ctrl+C 停止。新仓根目录还提供可执行的 `update-framework.sh`：停服后运行 `./update-framework.sh --wheel /path/to/factorlab_framework-0.2.0-py3-none-any.whl [--offline]` 即可用本地 wheel 升级框架。它只接受本地 wheel 与同目录 `<wheel>.sha256` 摘要（摘要用于完整性核对，不是签名），拒绝同版本或降级，升级前自动备份到 `.factorlab/backups/` 并在失败时回滚；脚本不修改模型调用开关，也不会自动运行。成功后先执行 `.venv/bin/factorlab check`，再自行执行 `.venv/bin/factorlab run`，之后可用 `./start.sh` 启动 Studio；历史运行需用备份中的旧环境和旧 wheel 核对。`./update-framework.sh --help` 可查看中文用法（不依赖项目文件或 Python）。使用支持 Skill 的助手时，可直接说「`$factorlab-init` 在 ~/my-lab 新建业务仓并跑完合成首验」。完整操作见 [factorlab-init](skills/factorlab-init/SKILL.md)。

- 目标可不存在或是空目录，父目录必须存在且位于已有 Git 工作树之外。工具拒绝已有内容、符号链接和并发占用，重跑不会覆盖用户文件。
- 工具核对本地 wheel 和摘要，创建零提交、无远端的 Git 仓及独立虚拟环境，锁定运行依赖。默认只从包索引获取带哈希的依赖。业务运行无需 Node 或框架源码。
- 首验使用四只虚构证券、60 个交易日、不含财报的行情，执行研究和模拟回放，核对发布物并临时启动 Studio 检查页面资源与 API。结果只供验证流程，不代表真实投资表现。

## 用 Agent 接入业务代码

把所需的完整 Skill 目录提供给 Agent，指定业务仓和要实现的规则。已有仓可以从任意一层开始。带上 `factorlab-studio` 后，Agent 可以直接用项目锁定的环境检验新代码和输入，执行 Studio 研究任务并对账。

| Skill | 业务交付 | Studio 验证 |
| --- | --- | --- |
| [factorlab-data](skills/factorlab-data/SKILL.md) | 交易日历、成分、行情及可选财报的 CSV 接入与字段映射，也可用 Agent 显式调用 `factorlab.production.save_collector` 直接保存任意业务授权来源的版本化采集脚本 | 数据行数、修订和回放来源 |
| [factorlab-factors](skills/factorlab-factors/SKILL.md) | 当日收益、滚动动量、自定义公式与搜索参数 | L2 候选的有效得分、缺值和时间窗口 |
| [factorlab-models](skills/factorlab-models/SKILL.md) | 单特征与多特征训练、模型重载及研究配置 | L3 训练结果和两折特征顺序 |
| [factorlab-strategies](skills/factorlab-strategies/SKILL.md) | 信号到目标权重的规则 | L4 策略研究与回放计划 |
| [factorlab-replay](skills/factorlab-replay/SKILL.md) | 推演资金、成本和基准配置 | 模拟账户实际成交与追溯 |
| [factorlab-studio](skills/factorlab-studio/SKILL.md) | 独立预检和已发布运行的验证脚本 | 运行版本、实际任务、获选策略、逐笔成交和逐事件净值 |
| [factorlab-logs](skills/factorlab-logs/SKILL.md) | 只读分析本项目的脱敏日志 | 错误码、追踪 ID、模型结果、计量和证据缺口 |

例如「用 `$factorlab-data` 接入我的合成日线 CSV，按交易日计算 20 日动量和日内收益，训练双特征模型，按预测分数选前两只等权使用 75% 资金，在 `$factorlab-studio` 里跑研究并核对历史模拟盘」。以业务文件提供字段定义、时区、可知时刻、复权口径、成员历史和基准。[CSV 输入格式](skills/factorlab-data/references/daily-csv.md)

### 验证 Agent 的交付

以下命令可直接在框架仓根核对上面创建的 `~/my-lab` 建仓样例。对自定义仓，替换规则名和候选，并为每份外部输入追加 `--input data/文件名`。单独分发时使用脚本绝对路径。

```sh
python3 -I skills/factorlab-studio/scripts/verify_project.py "$HOME/my-lab" \
  --strategy leaders --trial L2 drift '{"lookback":3}'
```

预检在临时副本里读取输入、执行完整研究、启动本地 Studio、验证所有注册插件的默认任务和指定候选，最后将模拟盘逐笔对照批量回放。返回 `scope=preflight`。验证脚本使用标准库和业务仓已有的 `.venv`，不需要安装浏览器工具。

业务仓发布后，给同一条命令加上 `--run` 和刚才 `factorlab run` 返回的完整编号。只有当前发布、代码、重新读取的输入与 Studio 结果都通过核对，才返回 `scope=published`。预检任务和模拟账户在临时副本退出时清理。正式采用某个研究候选，需要把所选值写入插件默认参数、同步版本与配置后重新发布。[验证方法和错误定位](skills/factorlab-studio/SKILL.md)

交付回归覆盖从示例建仓到真实界面执行任务和回放，以及 CSV、双特征和正在运行的 Studio。[浏览器回归](tests/delivery/test_layer_skills_browser.py) · [业务接入回归](tests/delivery/test_skill_handoff.py)

## 日常使用

| 从业务仓根执行 | 作用 |
| --- | --- |
| `.venv/bin/factorlab check` | 核对版本、项目声明、受信任插件与参数 |
| `.venv/bin/factorlab run` | 生产数据、计算因子、训练模型、评估策略、保存回放。输入相同会核验并复用 |
| `.venv/bin/factorlab verify --run ID` | 核对指定历史运行的文件、发布摘要和依赖关系。省略 `--run ID` 核对当前运行 |
| `./start.sh --port 8131` 或 `.venv/bin/factorlab studio --port 8131` | 仅在本机回环地址提供当前项目的研究、追溯和模拟账户 |
| `./update-framework.sh --wheel PATH [--offline]` | 停服后用本地 wheel 及其同目录 `<wheel>.sha256` 摘要严格升版；拒绝同版/降级，自动备份到 `.factorlab/backups/` 并在失败时回滚，不改模型开关也不自动运行 |
| `.venv/bin/factorlab logs --level ERROR --since 24h` | 只读汇总本项目最近一天的失效事件，可用 `--trace-id` 追溯请求 |
| `.venv/bin/python -I -m factorlab collect <source_id> [--project DIR]` | 在用户显式确认后，本地运行已登记的采集脚本（受信任本地代码、非沙箱），刷新该来源的行情快照。采集不发布研究输入，仅更新可查询的采集结果 |
| `.venv/bin/python -m unittest discover -s tests` | 运行生成项目的合成回归 |

以上框架命令也支持 `python -m factorlab`。在其他目录执行时，用业务仓的解释器并加 `--project /路径/到业务仓`。`factorlab init TARGET` 只生成业务仓骨架，适合已自行提供运行环境的用户。

在 Studio 的「模型与角色」中选择通道、模型与推理强度，保存默认分工或团队模板。普通业务项目默认允许使用已配置并可用的模型，启动和保存配置都不会发起推理。需要禁用时使用 `FACTORLAB_ENABLE_MODEL_CALLS=0 ./start.sh`。内置 demo 始终关闭真实调用。详见 [模型配置与运行授权](docs/models.md)。

下一步参阅 [业务项目与插件指南](docs/projects.md) 和 [接口契约](docs/contract.md)。当前版本提供日频研究和本地纸面交易。插件按受信任本地 Python 代码执行，禁止加载陌生项目。请保管好 `artifacts/`、私有原始数据和凭据。

## 构建框架

首次从源码构建需 uv、Python 3.11+、Node 22.12+、pnpm 10.15.1 或可调用该版本的 npx。以下命令从框架根运行。构建脚本校验 Python 与业务依赖锁，冻结安装前端依赖并运行 Vue 类型检查、Vite 和 wheel 构建。

```sh
uv sync --frozen --all-extras --no-install-project
.venv/bin/python scripts/build.py
uv sync --frozen --all-extras
```

本地交付为 `dist/factorlab_framework-0.1.0-py3-none-any.whl` 和同名 `.whl.sha256`。热缓存构建用 `python3 -I scripts/build.py --offline`。只发布给可信使用者，分发 Skill 时带上整个技能目录，另附这两个文件。Digest 用于复核完整性，来源信任由分发渠道保证。

### 验证

凡涉及 Skill 的需求，包括接入已有 Skill，都须通过实际入口调用真实 Agent 验收。仅修改 Skill 及其配套测试、说明时，按[受影响 Skill 的新旧用例清单](docs/qa/tdd.md#skill-变更的用例范围)验收，无需运行下方的全量测试。框架开发的完整验证命令如下。

```sh
uv lock --check
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q
frontend/node_modules/.bin/vitest run --root frontend --coverage
```

交付测试会在临时目录离线重建和安装 wheel，使用本机浏览器。首次可先运行一次常规构建以填充依赖缓存。已有兼容浏览器时可设置 `FL6_CHROMIUM_EXECUTABLE` 指向其可执行文件。开发依赖与工具链见 [pyproject.toml](pyproject.toml) 和 [frontend/package.json](frontend/package.json)。

每次更新都应执行标准构建和演示检查。[内置演示浏览器验收](tests/delivery/test_demo_browser.py)从本次安装启动 Studio，核对页面刷新、模型配置、外部调用关闭和脚本研究。只复验这条路径可运行 `.venv/bin/python -m pytest -q tests/delivery/test_demo_browser.py`。浏览器测试使用独立临时端口，不接触你正在使用的演示记录。

框架开发使用[测试证据工具](docs/qa/tdd.md)记录每次行为变更的失败断言、实现和回归。记录留在框架仓的 `var/qa/`，业务仓无需维护这套工具。

### 维护边界

| 框架仓 | 业务仓 |
| --- | --- |
| `factorlab/api.py`、`project.py`、`workflow.py`、`runs.py` | `factorlab.toml`、`configs/`、`tests/` |
| `production/`、`mining/`、`training/`、`strategy/` 下的计算和发布机制 | 业务 `production/`、`factors/`、`models/`、`strategies/` |
| `simulation/`、`six/`、`jobs/`、`web/`、`frontend/` | 本地忽略的 `artifacts/runs/`、`artifacts/state/` |
| `factorlab/starter/` 和 `skills/factorlab-init/` | 固定版本依赖、业务配置与项目说明 |

框架 Python 子目录均位于 `factorlab/` 下。合成验收不涉及既有业务仓切换、真实数据或实盘。
