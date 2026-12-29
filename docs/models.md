# Studio 模型配置与运行授权

已有成功运行的业务仓可用 `.venv/bin/factorlab studio` 启动，进入[模型与角色](http://127.0.0.1:8131/studio/#/settings)。使用其他端口时替换地址中的 8131。

## 智能体发现与设置

进入「模型与角色」会自动查找本机命令。已检测项在前，未检测项默认收起。可以搜索名称、标识和命令，点「重新检测」再次核对。新装或删除程序后不必重启页面。若修改了服务进程的查找目录或环境变量，重启服务以取得新环境。检测不会运行登录 shell、CLI、版本查询、安装命令或模型请求。安装状态只说明找到了可执行入口。

1. 「默认智能体」可以选自动，也可以指定某个已安装、已启用、有有效选项的智能体。自动先考虑 Codex、CodeBuddy，再按其余 Orca 入口的优先顺序选择。无合格项时不预填。默认影响未编辑的快速创建表单，已有五角色不会因此自动调用模型。
2. 展开某个智能体，选模型和推理强度，保存为偏好。以后在角色行主动选择该智能体时带入。单击「带入快速创建」可以只使用当前选择，不改变已保存的偏好。要在研究中复用单项设置，请创建模型版本或保存分工。「恢复默认」清除该智能体的模型和强度偏好。
3. 关闭开关会停止该智能体的新调用，并保留分工、模型版本和历史记录。停用指定的默认智能体会恢复自动。已开始的请求仍记录结果与费用。已排队但尚未预留的交接在执行前发现停用时转人工，不新增调用记录；已经预留的尝试保留记录。重新启用不会自动重发已转人工的交接。原配置被停用时，仍可按相应交接和额度条件明确选择其他已启用配置。
4. 选择特定版本后，程序消失、被替换或模型目录改变会使旧绑定过期。请重新检测并分别重选默认和偏好，或清除旧设置。不会把旧偏好转给新版本。后台刷新不覆盖正在编辑的内容。其他标签页的启停或偏好变更会令待确认的试调和启动失效。

### 查找位置和能力

常规 Studio 优先使用宿主 `FACTORLAB_AGENT_EXECUTABLES` 指定的绝对程序路径。例如 `{"CODEX":"/opt/tools/codex"}`。在命令位置面板输入的路径仅用于本页生成 JSON，只有你点击复制才写入剪贴板。请在宿主机合并到现有映射。浏览器不能写启动命令、安装程序或提交环境变量。无效或缺失的指定程序不会回退到同名命令，无法解析的映射会使显式查找失败。

其余命令先检查启动进程的 PATH，再检查宿主 `FACTORLAB_AGENT_PATH`（冒号分隔的绝对目录），以及主目录下的 `.local/bin`、`.npm-global/bin`、`.volta/bin`、`.bun/bin`、`.cargo/bin`、`.cursor/bin`。同一搜索范围按标准命令名、别名、目录顺序匹配。支持指向普通可执行文件的有效符号链接，目录、断链、相对搜索目录和不可执行文件无效。CodeBuddy 还可识别 `cbc`，Cursor 还可识别 `agent`。新增的入口不会遮盖既有同名登记。

- Codex、CodeBuddy、Cursor 可用原生调用。在[智能体接入说明](agents.md)中查看全部 47 项、模型同步、Orca 授权工作区与受信任进程的配置方法。模型目录可以来自 Orca 导出、宿主登记、本机缓存或内置候选。只支持自身默认设置的入口无需指定具体型号。打开设置或重新检测不会执行 CLI。
- 内置 demo 的互动启动器使用独立的查找目录列表读取文件元数据和执行权限，依此计算版本标识。执行 PATH 仍为系统目录，使用临时主目录，不读取个人缓存、命令文件内容、账号和密钥，不继承宿主可执行文件映射或真实推理授权。可显式提供仅含模型和强度的 `FACTORLAB_DEMO_CATALOG`。内置候选和 `DEMO` 通道仅供配置体验。常规 Studio 的执行身份校验保持原有的严格策略。

### 智能体接口

`GET /api/studio/channels` 的 CLI 行增加 `agent`，其他传输方式不变。字段为 `command`（标准短名）、`source`（path / standard / host / missing）、`orca_id`（标准身份）、`adapter`（native / orca / bridge / unbound）、`catalog`（orca / default / invalid / cache / builtin / host / merged / empty）、`supported`、`enabled`、`preferred`、`is_default`、`stale`、`model`、`effort`、`config_revision`、`calls_enabled`、`preview`。其中安装与授权仍看外层 installed 和 auth。`supported` 表示支持配置。`unbound` 需要先完成宿主绑定才能调用。`catalog=default` 的模型项固定为 `{"id":"@agent-default","efforts":[]}`，用户界面显示“跟随智能体默认”。清空偏好仍提交双空字符串。preview 表示演示模式。enabled 是运行内的启停设置，calls_enabled 是独立的宿主授权开关。preferred 为显式指定，is_default 为实际解析结果，stale 表示默认或模型偏好任一绑定失效。显式默认不可用时保留标记并暂停解析，不自动替换。

`POST /api/studio/agents` 沿用同源命令、CSRF、操作记录、幂等与事件规则。每个 payload 包含 `provider`、`revision`（当前通道版本）、`expected_revision`（当前设置的 config_revision）。返回 `{"ok":true,"id":"<config_revision>"}`，产生 agents 事件。

| action | 额外字段与效果 |
| --- | --- |
| `default` | 无。指定智能体，或传空 provider 和空 revision 恢复自动 |
| `enable` | `enabled` 必须是布尔值。停用后保留模型偏好 |
| `defaults` | `model` 和 `effort` 均为字符串。模型来自目录，强度可空；双空清除该项，缺目录或设置失效也可清除 |

配置摘要仅覆盖本项目保存的默认与关联版本、排序后的停用集合、各智能体模型偏好及版本，不包含现场检测结果和调用开关。内容相同则摘要相同。命令和变更在同一事务内提交，重放旧命令只返回原回执。没有历史设置的新项目从自动选择、默认启用、空偏好开始。同项目的新运行继续使用保存的项目偏好。无效参数或未知智能体返回 `AGENT_INVALID`，版本冲突返回 409 `AGENT_SETTINGS_STALE`，随后检查通道 revision 和可配置性。停用返回 `AGENT_DISABLED`，其他错误沿用 `CHANNEL_*`。真实调用入口继续优先校验宿主开关与授权。


## 配置一次，按任务使用

1. 在「研究角色默认」里为每个角色选脚本、人工、已保存配置或一个登记通道。选通道后选模型和强度。空强度交给通道决定，换模型时失效的强度会清空。也可以点「前往模型中心」单独创建模型版本。
2. 「保存默认分工」只保存五个角色的选择。「存为团队模板」同时保存各角色上限。模板可以套用、复制和另存。新建研究会复制当前默认分工，已有任务和由研究模板或旧任务复制的分工保留原选择。
3. 在「RSI 研究」新建任务，选择因子、模型或策略插件，按需固定部分搜索参数。可以只为本次任务更换团队、角色或上限。共享上限默认 12 次，单个角色留空时使用共享上限。两种上限均接受 0 到 10000 的整数，取更严格的限制，0 次表示该角色需要人工接管。失败和中断也占次数。
4. 套用研究模板或克隆旧任务会带入原有研究假设，可编辑或清空。含自动角色时先核对确认面板里的假设、模型、通道、强度与上限，再确认启动。编辑假设会撤销待确认的请求。取消不发起任务。研究详情列出启动时的模型版本、阶段交接、调用结果与费用。服务未提供费用时显示未知。已记录金额不包含未知费用，拒答时已返回的费用仍会保留。
5. 自动调用失败时可以人工接管，或在预算内确认重试。换模型只影响本次重试。原始记录保留。结果不明时先查调用记录和交接状态，避免重复付费。

同名配置可通过模型、强度、通道和版本区分。页面使用短版本号方便核对，提交和执行均引用完整 ID。单个角色的「恢复模板」使用已复制的团队模板，「恢复团队默认」则重新读取当前项目的分工并清空本次角色上限。只在下拉框预览其他模板不会改变分工。

计划试验上限取试验预算与「最大代数 × 每代轮数 × 每轮候选」中的较小值。启动确认显示不含重试时的计划调用上限。每个自动角色每个候选最多调用一次，复盘从第二个候选开始，再按各角色额度和共享额度取上限。提前停止或人工接管可能减少实际调用。失败与重试共用原额度。

普通项目运行 `./start.sh` 即默认允许模型调用，无需配置环境变量。若要禁止调用，使用 `FACTORLAB_ENABLE_MODEL_CALLS=0 ./start.sh`。变量未设置或精确为 `1` 时允许，空串和其他值关闭。内置演示始终关闭。脚本研究和人工交接无需模型、登录或密钥。试调和推理可能收费，自动研究会发送当前层级、候选提示、允许的参数及下文约定的研究方向，复盘角色还会收到最近的历史评分。用户应先确认允许向所选通道传送这些信息。保存和复制配置不会授权推理。确认试调时请核对角色、配置版本和模型。切换团队、恢复默认、变更目标或离开表单后需重新确认。

| 操作 | 核对的内容 | 对外行为 |
| --- | --- | --- |
| 静态检查 | 配置、通道版本、服务地址及凭据是否齐备 | 不运行程序或连接模型服务 |
| 探测 | CLI 的版本及支持的登录检查，或兼容服务的模型清单 | 点击时探测，宿主禁用时不执行，无法证明连接时显示未验证 |
| 确认试调 | 合成输入能否返回约定 JSON | 确认后每个命令至多发送一次，宿主禁用时不执行，不使用研究数据 |

在设置页点「刷新登记」，或在研究页点「刷新模型配置」，会撤销待确认的试调、清除本页旧检查结果。刷新本身不连接模型或试调。登记失效时请核对宿主配置，重新选择有效版本。命令通道探测返回 `PROBE_UNVERIFIED` 只说明已核对登记，不能据此判断推理能否成功。操作记录中可按静态检查、测试连接、试调或模型重试查找回执。重试记录可跳到该任务的调用明细。

## 项目偏好和历史

- 在 **模型与角色 → 历史版本** 可以查看默认智能体、启停、模型偏好、五角色默认分工和各层对话选择。核对时间与版本后点 **恢复此版本**。如果页面提示读取失败，可在检查存储后点 **重新读取偏好**。模型配置、团队和研究模板保留各自的版本，在对应列表里选择、套用或复制。保存默认分工只保存角色，若还需要保留角色上限，请保存团队模板。
- 数据对话 L1、研究 L2/L3/L4 和模拟盘 L5 分层记住选定的通道、型号、强度及其精确版本。同层的研究设计与配置对话共享选择。浏览智能体或搜索型号不修改偏好。点击具体型号、改变强度后按项目保存。连续修改后切换 Studio 页面，尚未完成的保存会继续写入原层级。待保存完成后再关闭浏览器或停止服务。没有保存的选择时使用当前可用默认值。若项目偏好无法读取，或已选模型、强度、程序或版本失效，请刷新或手动重选。其他页面已保存不同值时，原页面显示版本冲突并保留对方的选择。
- 项目库在 `artifacts/preferences/studio.sqlite`，版本 1，按项目根和 `factorlab.toml` 中的 `project_id` 核对。请保留此目录及原项目标识。配置、历史和当前运行内的操作回执在同一事务中写入。除可复用设置外，任务、账户、试调结果、会话、草稿、凭据和调用授权均不会跟随设置转到新运行。恢复设置不会执行推理、恢复上次发送或自动启动研究。已开始的任务仍按原版本和额度执行。
- 首次升级从本项目 `artifacts/current.json` 登记的运行中导入可验证的旧配置。须匹配回执摘要、项目和运行标识、发布绑定、配置校验值。未识别或不匹配的来源不合并。各版本按内容去重，当前已有值优先，无法确定的旧默认值保留为历史供选择。停用集合合并，恢复历史不会自动启用已停用的智能体。旧目录原件保留。不从未登记目录或另一项目导入。
- 遇到 `STALE_PREFERENCE` 或 `AGENT_SETTINGS_STALE` 请先刷新，核对其他页面的最新选择再操作。`PREFERENCE_CONFLICT` 表示项目或位置不一致，`PREFERENCE_CORRUPT` 表示存储未通过校验，`PREFERENCE_UNAVAILABLE` 请检查权限和可用空间。不要通过删除数据库排除故障。服务停止后可从匹配该项目的备份恢复。需要重新发送时，点击发送或按 Enter 仅授权当前一轮。

## 宿主登记

通道目录来自启动 Studio 的宿主。模型配置和模板保存在当前业务项目。任务绑定到各自的运行。未设置分工的新项目默认使用全脚本。变更配置产生新版本，相同内容复用同一 ID。旧任务固定原 ID、模型、强度和通道版本，版本失效后不会自动切换。

- **本机 CLI** 根据宿主搜索路径发现。Codex、CodeBuddy、Cursor 自带原生适配。其他程序经 Orca 或受信任的单次进程接入。宿主可用 `FACTORLAB_CHANNELS_CATALOG` 增补模型，例如 `{"CODEX":[{"id":"example","efforts":["low","high"]}]}`。枚举目录时不会执行 CLI。安装、具备权限与成功推理是独立状态。
  原生 CLI 目录会核对入口文件身份，也识别直接用绝对路径转发参数的简短 shell 启动器。每次以新命令 ID 探测都会读取当前 `--version`。没有有效版本时停止，不执行登录检查。探测期间检测到程序已被替换时返回 `CHANNEL_REVISION_STALE`。同一命令 ID 和相同参数重放只返回原回执。
  开启调用并确认启动后，框架为有调用额度的原生 CLI 读取一次 `--version`，把版本输出的摘要随任务保存。每次自动调用前再次独立核对。版本行可以出现在启动提示之后。输出缺少有效版本、UTF-8 编码无效或命令失败时不发推理请求。动态启动器必须由宿主信任，并且能准确报告实际程序版本。无法用版本号认证内部依赖或同版本的动态替换。
  探测与任务绑定按适配器识别完整版本行。Codex 接受 `codex-cli 1.2.3`、`Codex CLI v1.2.3`、`codex 1.2.3` 或单行 `v1.2.3`。CodeBuddy 接受独立版本号或带 `CodeBuddy`、`CodeBuddy CLI`、`codebuddy-cli`、`CodeBuddy Code` 前缀的版本行。Cursor 接受独立版本号、带 `cursor-agent`、`Cursor Agent CLI` 等前缀的版本行和日期式构建号。版本号有两或三段数字，可带 v 前缀、预发布与构建后缀。仅有代理地址、其他工具的版本提示或同时报告多个不同版本时，探测返回 `PROBE_FAILED`，自动任务返回 `MODEL_UNAVAILABLE`。
- **兼容服务** 使用 `FACTORLAB_HTTP_MODELS` 登记模型，例如 `{"LOCAL":[{"id":"unit","efforts":["low","high"]}]}`。宿主通过 `FACTORLAB_LOCAL_BASE_URL` 提供以 `/v1` 结尾的回环地址。其他别名使用 `FACTORLAB_<别名>_BASE_URL` 和 `FACTORLAB_<别名>_API_KEY`。仅回环支持 HTTP，外部服务要求 HTTPS。拒绝嵌入凭据、查询串、片段和重定向。保留旧版的手填兼容别名入口，可先保存尚未配置地址的别名，此时不能调用。明确登记的别名须使用目录中的模型、强度及版本，不能改用手填入口跳过限制。
- **本机自定义命令** 在「模型中心」生成配置片段。浏览器只在本机生成和复制文本。由宿主将 JSON 存入受控文件，并在启动 Studio 前把 `FACTORLAB_CHANNELS_FILE` 指向该文件。原文件更新后可刷新登记。只登记本人信任的程序，命令进程拥有本机进程权限。不要在参数中放口令或密钥。

下面的路径和模型仅说明格式。一个授权文件最多 1 MiB，每条命令最多 64 个参数、64 个模型，超时 1 到 600 秒。使用绝对可执行路径和独立参数数组，以 `shell=False` 启动。只有 `{model}` 和 `{effort}` 两种替换，强度为空时省略对应参数。

```json
{
  "commands": [{
    "provider": "LAB",
    "name": "本机示例",
    "executable": "/opt/lab/bin/propose",
    "args": ["--model", "{model}", "--effort", "{effort}"],
    "models": [{"id": "unit", "efforts": ["low", "high"]}],
    "timeout_s": 30
  }]
}
```

命令从标准输入接收一个 UTF-8 JSON 对象，包含 `model`、`effort`、`instruction`、`layer`、`dataset`、`seed`、`iteration`、`allowed_params`、`current_params`，可能含 `summary`、`directions` 和 `history`。即使启动参数固定，命令也可以从标准输入读取所选模型和强度。默认强度为空字符串。在标准输出只返回一个符合 `allowed_params` 的 JSON 对象。例如试调返回 `{"ok":true}`，审查可返回 `{"approve":true,"note":"通过"}`。提示上限 32 KiB，响应上限 256 KiB。超时、异常退出、空输出、重复键、无效编码、无效 JSON 或超限均视为失败。

## 接口和回执

接口前缀为 `/api/studio/`。浏览器先通过同源 `GET /api/session` 建立会话，写入携带相应 Cookie、Origin、`X-CSRF-Token` 和 `Content-Type: application/json`。请求体最多 1 MiB，JSON 对象不可有重复键。写入采用 `POST /api/studio/<资源>`，请求只含 `command_id`、`action` 和 `payload`。下文以 `资源/动作` 简写，示例中的尖括号内容要替换为接口返回的完整值。

```json
{
  "command_id": "save-unit-v1",
  "action": "save",
  "payload": {
    "name": "研究员",
    "mode": "command",
    "provider": "LAB",
    "model": "unit",
    "effort": "high",
    "revision": "<通道 revision>"
  }
}
```

上例发往 `/api/studio/profiles`。响应为 `{"ok":true,"id":"<配置 ID>"}`。配置保存按项目和资源核对幂等键，任务命令还限定运行。已记录的 `command_id`（1 到 128 位字母、数字或 `_.:-`）同动作同参数返回原回执，异参返回 409 `IDEMPOTENCY_CONFLICT`。每次新操作使用新键。试调先持久化占位回执，中断后原键返回 `TEST_INTERRUPTED`，不自动重发。

| 读取资源 | 内容 |
| --- | --- |
| `channels` | 列表。每项含 `provider,name,mode,installed,auth,models,revision,description`，CLI 另有 `agent`。每个模型含 `id,efforts`。不返回程序路径、参数、URL 或凭据 |
| `profiles` | 已保存配置列表。每项为保存字段加内容 ID。CLI、命令和目录兼容服务要求完整 `effort,revision`。人工和未登目录的兼容别名只有 `name,mode,provider,model`，对应 `manual,compatible` |
| `team` | 当前五个角色键到选择值的对象，空字符串表示脚本，`manual` 表示人工，其余为配置 ID |
| `teams`、`templates` | 分别返回团队模板、研究模板的列表，每个对象含保存字段和 ID |
| `jobs/<任务 ID>` | 任务配置、状态、修订、交接、阶段和试验。五角色任务另有 `model_profiles,model_calls`。交接期间可见 `bridge_status` 及受阻时的 `bridge_reason` |
| `records`、`events` | 最近操作摘要与同源事件流。用 `Last-Event-ID` 补读资源变动后按资源刷新 |

五角色任务详情的 `stages` 按交接顺序显示已接受的回复。每项的 `handoff_id` 关联交接和调用记录，`profile_id` 保留启动时的角色分工，`reply_profile_id` 标记实际答复的模型配置 ID，人工回复为 `manual`。例如 A 失败、改用 B 后成功，阶段保留 A 的原始分工并记录 B 的回复。当前交接绑定中的历史阶段保持原结构。

| 写入 | payload | 成功响应或结果 |
| --- | --- | --- |
| `profiles/save` | 见上例，`mode` 可取 `cli,command,compatible,manual` | `{"ok":true,"id":"<配置 ID>"}` |
| `team/save` | `{"roles":{"lead":"","researcher":"<配置 ID>","engineer":"","reviewer":"manual","analyst":""}}` | `{"ok":true,"roles":<上述五个角色>}` |
| `teams/save` | `{"name":"研究组","roles":<五个角色>,"role_limits":{"researcher":2}}` | `{"ok":true,"id":"<团队模板 ID>"}` |
| `templates/save` | `{"name":"参数搜索","config":<任务配置>}`，不含本次授权 | `{"ok":true,"id":"<研究模板 ID>"}` |
| `team/check`、`team/probe`、`team/test` | 均为 `{"profile_id":"<配置 ID>"}` | `{"ok":true,"ready":true,"reason":"CONFIGURED"}` 表示配置齐备。兼容服务探测成功为 `MODEL_AVAILABLE`，试调成功为 `TEST_PASSED` |
| `jobs/reply` | `{"run_id":"<任务 ID>","handoff_id":"<当前交接>","proposal":{"approve":true}}` | 返回 `ok,run_id,state,revision` |
| `models/retry` | `{"run_id":"<任务 ID>","handoff_id":"<当前交接>","expected_revision":3,"profile_id":"<重试配置 ID>","previous_id":"<上一条调用 ID>"}` | `{"ok":true,"run_id":"<任务 ID>","state":"queued"}` 表示排队，详情更新为 `requested` 后等待最终回执 |

### 启动研究

以下是 `jobs/start` 的 payload。插件以当前项目 `options.catalog` 为准。含自动角色必须在该 payload 顶层显式给出布尔值 `confirm_calls: true`，字符串和数字均不接受。保存模板时去掉这个字段。成功返回 `{"ok":true,"run_id":"<任务 ID>","state":"queued","revision":1}`。

```json
{
  "name": "参数搜索", "layer": "L2", "dataset": "project",
  "generations": 1, "iterations": 1, "candidates": 1,
  "patience": 0, "min_delta": 0, "budget": 1, "seed": 7,
  "profile_id": "", "params": {"plugin": "<插件 ID>"},
  "design": {
    "version": 2, "mode": "explore", "hypothesis": "", "formula": "",
    "roles": {"lead":"","researcher":"<配置 ID>","engineer":"","reviewer":"manual","analyst":""},
    "max_calls": 12, "role_limits": {"researcher": 2}
  },
  "confirm_calls": true
}
```

L2、L3、L4 分别按当前因子、模型、策略插件评估。负责人提出目标，研究员和算法角色提议可选参数，审查决定是否通过。从第二个候选起先复盘。脚本角色直接由框架处理，人工角色等待回复。旧版不带 `design` 的任务仍可使用脚本或单一人工 `profile_id`。团队配置的 `profile_id` 留空。服务端在 `design.service_pins` 记录按配置 ID 索引的兼容服务端点或 CLI 版本摘要，不能用浏览器提交的值替换宿主校验结果。另选配置重试只固定该次重试的目标。

确认自动研究后，允许将 `design.hypothesis` 和同一候选已经回复的复盘、负责人 `note` 作为 `directions.hypothesis`、`directions.analyst`、`directions.lead` 交给后续模型参考。每项限 500 个 Unicode 码点。含换行的假设仅保存在本地。方向中的路径、网址、邮箱、控制字符、反引号及常见凭据特征会触发整项省略。筛选无法识别所有私密内容，请勿填写敏感信息。模型不会收到其他角色的备注、项目路径、任务名称或原始业务表。每个新候选重新收集方向，复盘另取最近 12 次试验中的有效评分。合成试调不包含这些内容。

重试按当前交接角色和任务剩余额度计数。某个 CLI 只分给零额度角色时，启动时不运行它。其他有额度的角色失败后可明确改选该配置，确认重试时才固定它的版本。每次预留调用时，私有账本同时保存本次实际绑定的版本摘要。即使刚才用过「换模型」，重启后「原配置重试」仍须匹配上一次使用的版本或服务端点。若无法核实旧版本，可转人工或明确选择另一份配置。读取旧账本不会改写记录，新增调用才会升级表结构。

交接的 `context.binding` 固定项目、业务运行、发布摘要、配置摘要、任务、候选、角色、插件版本和可选参数。使用当前 `allowed` 中列出的字段与类型。负责人和复盘回复非空 `note`，审查回复布尔 `approve`，研究员和算法角色从枚举中选至少一个参数，所有参数已固定时回复非空 `note`。人工和自动角色的备注均最多 500 字，插件字符串枚举仍限 200 字。评估由框架执行。重复候选和审查否决分别记录 `DUPLICATE_CANDIDATE` 和 `REVIEW_REJECTED`。

### 错误与恢复

看到“结果尚未确认”时，服务端可能已经执行了这次操作。请先到「操作记录」和任务详情核对，避免重复付费。在同一页面会话内，以相同参数再次确认会沿用未决命令的 ID，请求原回执。改用其他参数会另行提示，取消后显示“本次未提交”。刷新浏览器或新开窗口不会继承页面内的未决命令 ID。

遇到相同的通道问题时，检查、试调、启动和重试沿用相同的公开错误码。试调返回 `{"ok":true,"ready":false,"reason":"CHANNEL_REVISION_STALE"}` 表示已收到命令，但旧版本未通过校验。启动或重试在预检阶段遇到同一问题会返回 HTTP 422，`code` 为 `CHANNEL_REVISION_STALE`。未能验证的底层诊断只返回通用失败原因，原始程序输出不会进入回执。

- 关闭调用时探测和试调返回 `{"ok":true,"ready":false,"reason":"MODEL_CALLS_DISABLED"}`。自动研究和新的重试命令返回 422，例如 `{"code":"MODEL_CALLS_DISABLED","message":"宿主已禁用模型调用或当前处于演示模式。请使用离线规则、脚本或人工交接。"}`。缺少本次授权返回 `MODEL_CONFIRMATION_REQUIRED`，类型错误返回 `INVALID_CONFIRMATION`。
- 通道、模型、强度和登记版本异常分别可见 `CHANNEL_UNKNOWN`、`CHANNEL_MODEL_UNAVAILABLE`、`CHANNEL_EFFORT_UNAVAILABLE`、`CHANNEL_REVISION_STALE`。如果自动任务遇到 `CHANNEL_REVISION_STALE`，可转人工、明确更换配置重试或重新确认新任务。程序变更应重新核对登记。无法验证实际版本时返回 `MODEL_UNAVAILABLE`。
- 创建自动任务前，服务端把本次明确授权的请求摘要、实际配置摘要和启动意图一同持久化。若任务已经落库但启动回执未写完，重启会核对命令、原请求、任务回执及实际配置。只有一致时才恢复这一个任务的授权。旧任务缺少授权依据时仍需人工接管。
- 任务修订或上次调用不匹配返回 409 `STALE_REVISION` 或 `STALE_ATTEMPT`，交接不匹配返回 422 `HANDOFF_MISMATCH`，超过额度返回 422 `CALL_LIMIT`。任务和上游发布变化后重新核对当前运行。
- 调用记录含 `id,run_id,handoff_id,role,profile_id,provider,model,effort,mode,state,error,started_at,elapsed_ms,cost_usd`。未提供费用时 `cost_usd` 为 null。重启时对已提交的提案核对回执，结果不确定的调用标记为 `interrupted`，转人工处理，不自动重复推理。已确认且尚未预留调用的排队重试，只在当前任务仍有效且调用开关开启时继续。
