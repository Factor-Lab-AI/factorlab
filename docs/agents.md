# 智能体接入

打开 Studio 的「模型与角色」，在「智能体」中按名称、命令或 Orca ID 搜索。已安装项可以设为默认、带入快速创建并在五个研究角色中使用。未安装项可展开查看命令位置、候选和安装要求。新增或删除命令后点「重新检测」。默认智能体只预填未编辑的快速创建，不改写已有分工、模板或已创建任务。

默认智能体、启停、模型和强度偏好按项目保存。重启或更换运行后可继续使用，历史设置在[模型与角色 → 历史版本](models.md#项目偏好和历史)中恢复。

「已检测」仅说明本机找到了程序。「已启用」决定是否允许随后使用该智能体。目录可选不证明已登录或具备调用权限。普通项目默认允许模型调用，设置为 `FACTORLAB_ENABLE_MODEL_CALLS=0` 可关闭。自动研究仍需本次明确确认。演示环境只体验配置，真实调用始终关闭。

## 同步模型目录

浏览器显示候选总数。九项以内直接列全，十项及以上可展开全部，也可以输入模型 ID 搜索。搜索不会修改当前选择。不同模型可有不同的推理强度。

目录由运行 Studio 的宿主控制。无需 Orca 即可使用内置候选、宿主登记和普通项目的 Codex 本机缓存。若需要与当前 Orca 的已安装目录核对，可在装有 FactorLab 的可信宿主上显式执行以下命令。请先确认允许查询模型目录。Orca 可能临时启动已安装的客户端或联网查询提供方。请使用专门的输出文件，不要把账号、命令路径、工作区内容或密钥放进去。

```sh
orca agent models --environment local --json | python -I -m factorlab.jobs.orca_catalog --output "$PWD/agent-models.json"
```

仅同步一项时，在 `agent models` 后加 `--agent codex` 或相应的 Orca ID。命令输入为 [Orca CLI](https://orca.dev/docs/cli/reference) 的模型列表 JSON，输出仅保留智能体 ID、模型 ID 与该模型可用的推理强度。同一模型的常规强度和聊天强度按返回顺序合并并去重，具体入口的支持程度仍以提供方为准。示例使用虚构标识。

```json
{"version":1,"agents":{"codex":[{"id":"example-one","efforts":["low","high"]}],"cursor":[{"id":"auto","efforts":[]}]}}
```

- 普通项目在启动 Studio 前设置 `FACTORLAB_ORCA_CATALOG` 为导出文件的绝对路径。内置 demo 可将经核对的导出保存在主工程 `var/demo/agent-catalog/models.json`，后续重启及演示发布可继续使用。启动前如显式设置 `FACTORLAB_DEMO_CATALOG` 则优先使用它。专用目录存在但文件无效时暂停使用该目录的模型。演示不会继承普通项目的文件变量、调用授权或登录状态。仅使用适合公开展示的模型名称。
- 替换同一路径的文件后点「重新检测」。页面重读文件和本机安装状态，不执行目录查询命令。修改目录路径或注册信息后需重启服务。
- 同步整个列表会替换受管目录。已同步过、这次被摘除的身份保留空列表。单项同步只更新该项。校验和原子替换成功后才发布，出错时原文件保留。原始输入最多 4 MiB，脱敏清单最多 1 MiB，每个智能体最多 2048 个不同模型，每个模型最多 32 档强度。若某个提供方返回错误，先解决问题或分别同步成功的项。
- 已同步的智能体完全按同步文件中的模型和强度选择。显式空列表表示没有可用模型。指定文件缺失、无效或版本不支持时，返回 `CHANNEL_CATALOG_INVALID`，不会恢复失效的旧候选。未纳入同步清单的入口继续使用本机登记或内置候选。目录内容、宿主适配绑定及程序身份变化会使旧版本失效。旧任务保持原引用，不自动换模。
- 没有独立模型选择器时可选择「跟随智能体默认」。API 用保留标识 `@agent-default` 表达这个决定，强度必须为空。该选择会进入配置版本、任务快照和调用记录。界面不把它当成实际型号。清除偏好使用双空，语义与跟随默认不同。

## 执行方式

| 接入方式 | 宿主要求 | 运行约束 |
| --- | --- | --- |
| 原生 CLI | 已安装 Codex、CodeBuddy 或 Cursor | 使用临时工作目录、独立参数、标准输入、超时与响应上限。Codex 在只读模式下使用配置项传推理强度，CodeBuddy 禁用内置工具，Cursor 使用 Ask 和显式沙箱。 |
| 宿主 Orca | 已安装对应 Agent、指定本机 Orca 程序、专用工作区和绑定修订 | 只创建本次交接的新会话。核对工作区、会话、Agent、一次性请求标识及完整结构化回复。 |
| 受信任单次进程 | 已安装对应 Agent、绑定宿主维护的可执行程序及修订 | 用标准输入和输出接收、返回 JSON。适用于没有可读回执或需要更严格隔离的客户端。 |
| 待绑定 | 只有安装身份和配置选项 | 可以保存配置与分工。调用前须先绑定，否则返回 `CHANNEL_ADAPTER_REQUIRED`。 |

三条调用路径使用相同的[研究授权与上限](models.md#配置一次按任务使用)。禁用、未确认或零额度的交接不会因目录检测而发起推理。动态调用一旦已开始，即使失败也按一次尝试记录。没有明确费用时记为未知。一个组合智能体可能在内部多次使用模型，框架的交接次数不代表第三方计费次数。无可靠回复时由人工接管，不自动重发。

### 原生设置

- Codex 优先读取显式同步文件。无同步项时按本机缓存和宿主补充登记决定，没有这些信息才显示离线候选。使用 [Codex 配置项](https://developers.openai.com/codex/config-reference/) 传递模型的推理强度。
- Cursor 先验证版本，再在连接检查时核实登录状态。输入只传给本次临时工作目录中的问答进程。指定强度时按 Cursor 的模型变体规则传参。使用 `auto`、默认模式或已经包含强度的变体时不再叠加强度。宿主如果已用环境变量提供 Cursor 密钥，该变量只交给 Cursor 的状态检查或已授权调用。
- `FACTORLAB_AGENT_EXECUTABLES` 仍可覆盖普通项目的命令位置。命令路径不得从浏览器上传。程序和宿主本身须可信。应用层选项不能证明第三方程序完全隔离。

### 通过 Orca 转交

仅适用于明确允许外部调用的普通项目。宿主设置 `FACTORLAB_AGENT_BRIDGE` 为如下结构的 JSON。示例路径和修订需替换为本机登记值。没有列入 bindings 的身份不会自动转交。

```json
{"type":"orca","executable":"/opt/bin/orca","workspace":"/opt/agent-workspace","bindings":{"copilot":"copilot-v1","aider":"aider-v2"}}
```

使用专门为研究准备的本机 Orca 工作区，须已注册并能按绝对路径识别。不要使用个人主目录、业务项目目录或含敏感内容的工作区。运行前核对 Orca 程序、工作区实例、已启用 Agent 及宿主声明的修订。宿主必须在命令、默认模型、权限、工作区或账号配置改变时更新相应修订。未报告的第三方内部变化无法由程序入口的标识证明。更换适配后需重新保存对应版本。

确认后会调用本机 Orca 启动新会话，研究请求会出现在 Orca 的启动参数和该会话记录中。Orca 继承宿主权限，部分客户端可操作文件或联网。请在隔离环境中检查 [Orca 权限设置](https://orca.dev/docs/agents/supported)，不要授权可接触生产数据的客户端。仅接受同一工作区与本次会话中带匹配标识的完整 JSON 回答，出现工具调用、截断、超时或无法读取终端记录时，保留失败记录并转人工。等待超时不代表外部会话已结束，重试前应核对原会话。不会读取其他工作区的对话或关闭用户自己的会话。

### 通过受信任进程转交

对于需要自管版本、单次执行和返回协议的宿主，可将 `FACTORLAB_AGENT_BRIDGE` 换为以下结构。程序必须绑定真实目标并校验修订，不能使用浏览器输入拼接 shell。

```json
{"type":"bridge","executable":"/opt/bin/research-agent","bindings":{"aider":"local-v3","pi":"local-v7"}}
```

1. 框架以 `[executable, "describe"]` 查询实际版本。标准输入如 `{"agent":"aider","binding":"local-v3","model":null,"effort":""}`，返回如 `{"agent":"aider","binding":"local-v3","version":"1.2.3"}`。该动作不能推理。版本、身份或绑定不符则拒绝。
2. 通过核验后以 `[executable, "invoke"]` 调用。标准输入保留上述四项，增加 `input` 对象，内容见[受控提议协议](models.md#宿主登记)。跟随智能体默认时传 `model:null`，不要把保留标识当模型名转发。标准输出只能是提议 JSON，例如 `{"lookback":8}`。严格校验注册参数与候选范围。
3. 程序获得临时主目录和工作目录。宿主负责受信任程序的凭据、最小权限和运行边界。网页不能登记程序、参数或密钥。不要在修订、模型 ID 或命令行中放秘密。

## 内置身份表

对应 Orca 1.4.322 的内置选择器与[支持说明](https://orca.dev/docs/agents/supported)。下表按 FactorLab 的自动选择顺序排列。表中转交方式需要上文的显式绑定。所有身份还可以使用受信任的单次进程。按目录的入口只有获得合法选项后才传递型号。未提供型号列表时使用自身默认。Orca 不支持为某个启动入口传递型号时，不会偷偷替换用户的选择。

| 智能体 | Orca ID | 既有配置键 | 命令与依赖 | 默认接入方式 | Orca 启动选择 |
| --- | --- | --- | --- | --- | --- |
| Codex | `codex` | `CODEX` | `codex` | 原生或转交 | 按目录 |
| CodeBuddy | `codebuddy` | `CODEBUDDY` | `codebuddy`、`cbc` | 原生或转交 | 按目录 |
| Claude | `claude` | `CLAUDE` | `claude` | 转交聊天 | 按目录 |
| Claude Agent Teams | `claude-agent-teams` | `CLAUDE_AGENT_TEAMS` | `orca`、`orca-dev`、`orca-ide`，另需 `claude` | 转交终端 | 自身默认 |
| OpenClaude | `openclaude` | `OPENCLAUDE` | `openclaude` | 转交终端 | 自身默认 |
| Antigravity | `antigravity` | `ANTIGRAVITY` | `agy` | 转交聊天 | 按目录 |
| Grok | `grok` | `GROK` | `grok` | 转交聊天 | 按目录 |
| GitHub Copilot | `copilot` | `COPILOT` | `copilot` | 转交聊天 | 按目录 |
| OpenCode 2 | `opencode2` | `OPENCODE2` | `opencode2` | 转交聊天 | 自身默认 |
| OpenCode | `opencode` | `OPENCODE` | `opencode` | 转交聊天 | 按目录 |
| MiMo Code | `mimo-code` | `MIMO` | `mimo` | 转交聊天 | 自身默认 |
| MiniMax Code | `minimax-code` | `MINIMAX` | `mcode` | 转交终端 | 自身默认 |
| Ante | `ante` | `ANTE` | `ante` | 转交终端 | 自身默认 |
| Trae | `trae` | `TRAE` | `traecli` | 转交终端 | 自身默认 |
| Muse | `muse` | `MUSE` | `muse` | 转交聊天 | 按目录 |
| DeepSeek Harness | `dsh` | `DSH` | `dsh-tui`、`dst`，另需 `dsh` | 转交聊天 | 按目录 |
| Reasonix | `reasonix` | `REASONIX` | `reasonix` | 转交终端 | 自身默认 |
| Qoder CLI | `qoder` | `QODER` | `qodercli`、`qoder` | 转交终端 | 自身默认 |
| Qoder CLI China | `qoder-cn` | `QODER_CN` | `qoderclicn`、`qodercn` | 转交聊天 | 自身默认 |
| ZCode | `zcode` | `ZCODE` | `zcode` | 转交终端 | 自身默认 |
| Pi | `pi` | `PI` | `pi` | 转交聊天 | 按目录 |
| OMP | `omp` | `OMP` | `omp` | 转交聊天 | 按目录 |
| Prime Agent | `prime-agent` | `PRIME` | `prime-agent` | 转交终端 | 自身默认 |
| Gemini | `gemini` | `GEMINI` | `gemini` | 转交聊天 | 自身默认 |
| Aider | `aider` | `AIDER` | `aider` | 转交终端 | 自身默认 |
| Goose | `goose` | `GOOSE` | `goose` | 转交聊天 | 自身默认 |
| Amp | `amp` | `AMP` | `amp` | 转交终端 | 自身默认 |
| Kilocode | `kilo` | `KILO` | `kilo` | 转交聊天 | 自身默认 |
| Kiro | `kiro` | `KIRO` | `kiro-cli` | 转交聊天 | 自身默认 |
| Charm | `crush` | `CRUSH` | `crush` | 转交终端 | 自身默认 |
| Auggie | `aug` | `AUGGIE` | `auggie` | 转交聊天 | 自身默认 |
| Autohand Code | `autohand` | `AUTOHAND` | `autohand` | 转交终端 | 自身默认 |
| Cline | `cline` | `CLINE` | `cline` | 转交聊天 | 自身默认 |
| Codebuff | `codebuff` | `CODEBUFF` | `codebuff` | 转交终端 | 自身默认 |
| Freebuff | `freebuff` | `FREEBUFF` | `freebuff` | 转交终端 | 自身默认 |
| Command Code | `command-code` | `COMMAND_CODE` | `command-code` | 转交终端 | 自身默认 |
| Continue | `continue` | `CONTINUE` | `cn` | 转交终端 | 自身默认 |
| Cursor | `cursor` | `CURSOR` | `cursor-agent`、`agent` | 原生或转交 | 按目录 |
| Droid | `droid` | `DROID` | `droid` | 转交聊天 | 自身默认 |
| Kimi | `kimi` | `KIMI` | `kimi`、`kimi-code` | 转交聊天 | 自身默认 |
| Mistral Vibe | `mistral-vibe` | `MISTRAL` | `vibe`、`mistral-vibe` | 转交终端 | 自身默认 |
| Qwen Code | `qwen-code` | `QWEN` | `qwen` | 转交聊天 | 自身默认 |
| Rovo Dev | `rovo` | `ROVO` | `acli` | 转交终端 | 自身默认 |
| Hermes | `hermes` | `HERMES` | `hermes` | 转交聊天 | 自身默认 |
| Devin | `devin` | `DEVIN` | `devin` | 转交聊天 | 自身默认 |
| OpenClaw | `openclaw` | `OPENCLAW` | `openclaw` | 转交终端 | 自身默认 |
| Jcode | `jcode` | `JCODE` | `jcode` | 转交终端 | 自身默认 |

Claude Agent Teams 是独立身份，需要 Orca 和 Claude 两个入口。在 Windows、WSL 下不启用该组合。停用 Claude 会阻止后续 Claude Agent Teams 调用，单独停用团队不会停用 Claude。DeepSeek Harness 还需检测到 `dsh`。这些依赖的身份变化也会使配置过期。
