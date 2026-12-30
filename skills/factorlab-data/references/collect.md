# 从网页或定时批次更新日线

两入口生成 [CSV 日线快照](daily-csv.md)，日历、成分由用户另供；[csv_daily.py](../assets/csv_daily.py) 为因子、训练、模拟读取同一输入。

## 执行流程与结束检查

用获准的 Glob、Read 核实工具是否已存在，路径或命令清单不证明已安装。仅已有工具的获准只读或诊断可核配置后直行，原生直存回执、保留旧运行编号；不新增测试或申请不存在的动作。新增或修改先列前置条件、次数及预期；首改业务测试，走项目 Red 确认行为断言失败，再备脚本、获准依赖和配置。按指定时钟和顺序逐次执行禁用、未到、到点、重复，或失败、更正、同刻重试；不合并次数、不漏额外试跑。

1. 按用户授权确认入口和最小输入，只用已授权的工具、范围和已知路径。浏览目录优先用获准的 Glob、Read 等只读工具。
2. 需要新采集工具时，先在业务仓 `tests/` 写回归并取得有效 Red。只诊断时不新增测试、不改业务文件、不改配置，只读复用现有配置。
3. 网页目标只交给明确授权的现有 `fetch_web.py`。定时刷新以显式时钟调用 `refresh_once.py`。将原始 JSON、stderr 与退出码保存到证据目录。
4. 变更任务在校验输出与业务覆盖、明确授权并通过隔离预检后，才用 `acceptance.py` 发布并核对回执；需要非默认候选时追加 `--trial` 并核对实际执行。

结束前按任务逐项核对

- 只诊断：只读复用已有输入和配置，只执行获准的最少动作；按要求留存原始回执并核对原编号，不发布、不改业务文件或配置。
- 预检或失败：保留原运行指针。
- 变更发布：仅明确授权并通过预检后才发布；发布成功时核对新的 `current` 对应新运行，旧历史保持。
- 各任务：目标操作只执行了授权次数与范围，分别记录失败、未知和未执行；输入与既有产物保持原样；成功回执的状态、行数及覆盖、摘要和发布映射与实际文件及 Studio 读回一致。

## 只诊断时

只诊断时不改业务文件、不新增测试、不展开无关探索，只读复用现有配置。按原授权先确认最小输入，包括已有配置、快照、旧运行编号和证据目录。

浏览目录优先用已允许的 Glob、Read 等只读工具。一次无关命令被拒不能说明所有 Bash 都不可用。不重试被拒指令、不绕过批准、不擅自改成未授权调用。只用已授权的工具、范围和已知路径执行对应操作。目标工具或命令确实不能运行时，明确报告阻塞。

只执行获准的最少动作。CSV、网页、定时刷新和 collector 均适用。只读复用已有输入和配置，不新增业务测试、不改业务文件或配置、不发布。按授权执行 check、run、fetch、按原编号 verify。仅用户指定单次时才限一次 run 或一次 fetch；获准多次显式时钟重试、check 或 verify 时按次数执行，不合并、不省略，不强制未要求的动作。定位不能代替所要求的命令回执。失败也由原生程序按原授权直存原始 stdout、stderr 与退出码到指定文件（如 `error.json`、`verify.json`），并核对旧运行、保留历史。禁止手工转录、重建输出、重复抓取或绕过拒绝；缺授权如实报告。网页不预探，后续复用该次结果，测试用不同的合成输入。 用户指定证据名时原样使用，例如 `error.json` 存原始 stderr，`verify.json` 存原编号核对回执。保留输入、既有产物与历史，分别记录失败、未知和未执行。

## 先选动作

- 静态 CSV 按字段映射接入；合成 HTML 本机抓取、校验后从落地文件发布。
- 定时按收盘与延迟传入每次显式时刻，单次命令执行后退出。
- 核查在业务仓根用 Skill 脚本或受控副本。获准交付时把入口及依赖放 production/；计算插件 [source] 只注册 CSV 读取模块。

| 任务 | 入口 | 同目录依赖 |
| --- | --- | --- |
| 收集网页 | [fetch_web.py](../assets/fetch_web.py) | [snapshot.py](../assets/snapshot.py) |
| 处理定时批次 | [refresh_once.py](../assets/refresh_once.py) | [snapshot.py](../assets/snapshot.py) |

直接执行 Skill 内资产时，以当前工作目录为业务根。复制到 `production/` 后，入口以自己的上级业务仓为根。配置、文件参数都相对业务根。使用该仓安装的 Python 3.11+ 环境。

## 在临时服务退出后独立复跑

以下两份完整测试面向已有 `production/csv_daily.py` 的业务仓。先设置 `ASSETS` 为本 Skill 的 `assets/` 目录。只复制本次功能的测试，已有同名文件时另选一个以 `test_` 开头的文件名。用户只要诊断时不要写入业务仓。

| 要新增的能力 | 在安装采集模块前选用的测试 |
| --- | --- |
| 从表格首次采集 | [网页回归](../assets/fetch_web_regression.py)　`cp "$ASSETS/fetch_web_regression.py" tests/test_web_snapshot.py` |
| 按计划更新和重试 | [时钟回归](../assets/refresh_once_regression.py)　`cp "$ASSETS/refresh_once_regression.py" tests/test_refresh_snapshot.py` |

1. 两份测试均会创建私有的日历、成分和一条原收盘，用已安装的 CSV 插件读取。此时执行 `acceptance.py red`，应能看到实际读到的收盘为 `[20.5]`，预期多出修订值 `21`。检查断言中的 `revised close`，只报缺少脚本、连接失败或导入错误不算有效 Red。首次网页采集前若用户仓尚无行情文件，原仓保持原状。
2. 再复制相应入口和 `snapshot.py`，用用户授权的真实配置在业务仓执行采集，保存回执。运行 `acceptance.py publish` 时传入业务插件读取的实际 CSV。需要核对用户行情的行数、成交口径或报告修订时，在已落地的快照上另加断言。
3. 网页单测会自建本机临时表，换价后复读，再确认坏页和重定向不能污染旧快照。单测结束自动关闭服务。时钟单测使用独立目录，多次命令共享该次测试的状态，验证坏批次修正和跨进程防重。不要把启动它们的临时端口、用户的 `web.json` 或上次的状态写入测试。
4. 保留真实采集记录，在新副本用业务解释器运行两次 `-I -B -m unittest discover -s tests`。比对快照与历史版本不变，确认离开原站点仍可回归。测试副本由 Skill 准备，原仓不能直接执行整套模板测试。

## 从表格抓取行情

用户指定地址或限制抓取次数时，直接将目标交给明确授权的现有 `fetch_web.py`，原样使用用户给出的命令、`--config` 和 `--output`。不得先探测、预览访问、额外 HEAD、直接 HTTP 或另跑一次采集。工具参数、默认值和路径以 Skill 实际脚本为准，遵守用户给定的边界。

预检、单测和夹具使用本地自建服务或冻结副本，不复用授权目标地址。后续步骤只消费这次下载的结果、快照或回执，不把额外访问混入授权次数。执行状态未知（如无回执、中断或仅见超时）时，先查原目录中的输出、错误、快照与进程记录，确认未执行前不自动重发。

仅在需要新建或更新抓取配置的变更任务中，将用户指定的地址和表格 ID 写入 `data/web.json`；只诊断时只读复用现有配置，不改写。下面的端口由本地测试服务实际分配，使用时换成获准的端口和路径。

```json
{"url":"http://127.0.0.1:8188/market/prices.html","table_id":"prices"}
```

用 `.venv/bin/python -I -B production/fetch_web.py --config data/web.json --output data/bars.csv` 发起一次 GET。成功返回行数 `rows` 和 `sha256`，按要求将原始标准输出保存到证据目录。若只做诊断，改用 Skill 目录下 `assets/fetch_web.py`，不向业务仓复制代码。遇到错误保留原始标准错误与退出码。

- 此模板适用本地合成服务，只接受 `http://127.0.0.1:显式端口/普通路径`。传输仅支持未压缩的 UTF-8 HTML，要求 `Content-Type: text/html; charset=utf-8`，总抓取限时 5 秒，最大 2 MiB。拒绝重定向、查询串和外部主机。处理已获准的其他来源时，先明确允许访问的地址和字段，再用同结构的本地页面做回归。
- 解析唯一匹配 ID 的表格。表头放在 `thead` 的单行 `th` 中，数据放在 `tbody` 的 `td` 中，要求标签完整且列数一致。按列名读取，列序可调，解码 HTML 实体并去掉单元格边缘空白。保留证券 ID 的前导零。表格需使用 [bars 列名](daily-csv.md)，单元格为普通文本。
- 正例用不同的无关表作干扰，观察目标表实际请求和行数。反例包括表缺失、重复列、坏成交量、重定向及响应中断。比较失败前后目标文件的字节和修改时间，核对 `artifacts/current.json` 保持原样。
- 同一证券的收盘修订按不同 `available_at` 分行。单个开盘只产生一个 `execution`，例如三只证券各两个交易日且有一次修订时，预期 7 行行情、6 个开盘。

## 按交易时钟刷新

核实计划时只调用公开接口。可在业务解释器中执行下面的检查，无需读取框架源码。

~~~python
from datetime import datetime, timezone
from factorlab.production import parse_refresh

close = datetime(2025, 4, 7, 16, 0, tzinfo=timezone.utc)
due = parse_refresh("session_close+15m").scheduled_at(close)
assert due == datetime(2025, 4, 7, 16, 15, tzinfo=timezone.utc)
~~~

把计划写入 `configs/refresh.json`，把确认过的完整新行情放在 `data/incoming.csv`。一份配置描述一个交易日。交易所当地收盘时间须依据业务日历按日传入，包含 UTC 偏移。

```json
{
  "enabled": true,
  "refresh": "session_close+15m",
  "session_close": "2025-04-07T16:00:00Z",
  "input": "data/incoming.csv",
  "output": "data/bars.csv"
}
```

```sh
.venv/bin/python -I -B production/refresh_once.py --config configs/refresh.json --now 2025-04-07T16:15:00Z
```

`factorlab.production.parse_refresh` 支持收盘加正整数分钟、小时或日，单位为 `m`、`h`、`d`。按 UTC 比较同一时刻，示例中的到期时间也可写为 `2025-04-08T00:15:00+08:00`。使用受控时钟验证单次触发。此工具只执行当前一次检查，无后台进程。

| 测试动作 | 标准输出的 status | 目标文件 |
| --- | --- | --- |
| `enabled=false` | `disabled` | 保留 |
| 传入比到期早一秒的时间 | `pending` | 保留 |
| 到期或稍后传入有效批次 | `updated` | 原子替换，返回行数和摘要 |
| 新进程重试同一已完成收盘或更早收盘 | `duplicate` | 保留，不重复写入 |

每个输出文件在 `var/refresh/` 下独立记录已完成收盘。写入前校验交易日历、可知时间、主键、历史覆盖、开盘与拆股口径。一次只有一个写入者。进程中断留下的待确认回执由下一次命令对照实际输出摘要恢复。失败批次保留旧文件和同刻重试机会。若用户另交修正文件，保留原始输入，在新配置中指向修正副本，按相同到期时刻复验。

## 需要额外候选时

仅在用户要求或需要对比非默认候选时追加试跑，不强制未要求的额外试跑。先从当前项目实际登记的层级、插件 ID、参数范围与获准输入中确认可选参数，再选择真实有差异的非默认值，并核对实际注册和参数语法。

在现有 `acceptance.py publish` 命令后追加 `--trial` 参数，以单引号包住 JSON 对象。例如确认项目实际注册了 L2 层 `drift` 的 `lookback` 参数后，可写 `--trial L2 drift '{"lookback":3}'`（仅为示例，须按实际项目注册与允许范围替换，且为非默认值）。随发布完成隔离预检和正式复验后，`summary.json` 的 `extra_trials` 与 `trials` 是数量，`preflight.json` 和 `published.json` 的 `trials` 是用于核对实际传入参数与候选结果的明细；确认非默认候选确实执行且默认结果和流程未受影响，不得只跑默认候选或用试跑次数代替实际参数证据。

## 故障排查与交接

- `INVALID_VOLUME` 表示成交量必须是 1 至 19 位 ASCII 十进制数字，数值在 0 到 2⁶³−1。定位到字段即可，勿回显私有值。
- `WEB_FETCH_FAILED` 时核对本机 URL、响应格式、表格结构和字段映射。`REFRESH_FAILED` 时检查启用开关类型、时区、收盘、日历、输入及既有历史。`INVALID_ARGUMENTS` 时检查选项及参数数量。
- 两个入口只写快照和必要的刷新状态。正式研究要按本 Skill 的验收顺序另行完成。给 Studio 检查工具传入实际由 `csv_daily` 读取的 `data/sessions.csv`、`data/membership.csv`、`data/bars.csv` 与可选财报。中间文件和抓取配置留在采集环节。

## 研究接入的注册与窗口清单

1. 按[字段、映射与反例](daily-csv.md)把 [csv_daily.py](../assets/csv_daily.py) 放草稿 `production/`，将 [csv_registration.toml](../assets/csv_registration.toml) 合入唯一 `[source]`。仅无外部文件的合成测试用 [sample_prices.py](../assets/sample_prices.py) 与[样例注册](../assets/registration.toml)。
2. 自定义来源用本层单 Python 文件的无参 `build()` 返回 `factorlab.api.DailyData`；读取文件放在调用时，用 `__file__` 定位项目根。`id/version` 与返回对象相符，`module` 为文件名去扩展名，保留项目身份；字段或规则变化同步插件版本。
3. 保留完整交易日历及成分的有效、可知区间；分别传研究开收价、原始成交开盘价和拆股比例；按可知时间保留修订；仅有可用财报时提供 `reports`；对照已注册因子 `requires` 确保依赖齐全。
4. 按实际交易日数核对研究窗口，满足 `decision_end + horizon < len(sessions)`；`benchmark` 指向有开盘报价的证券。样例用虚构 A–D 和 60 个交易日；切换数据同步检查基准、特征、标签与训练样本。

## 回归执行边界

**发布前后都不要在原仓运行整套 unittest 或 pytest。** `publish` 已在副本用业务解释器执行 `-I -B -m unittest discover -s tests`，`green.log`、`test_result` 与 `commands.json` 为证据。补测用 `.venv/bin/python -I -B "$ACCEPT" retest .` 并追加相同 `--input`；切勿在原仓调用会执行 `run` 的模板单测。用 `.venv/bin/factorlab` 时，按授权在同一业务仓另存原始输出；只配合同一命令、运行和发布比较，不同副本运行编号相同 `releases` 也可能不同。交付证据（含另取名 JSON）放 `var/acceptance/`；临时文件放这里或进程专属 `TMPDIR`，禁写全局 `/tmp`。只读排查保留原文件、发布指针及账户。

## 研究接入的草稿与 Red

变更前在原仓 `tests/` 写目标断言并核对真实失败。`ACCEPT` 设为同套 `factorlab-studio/scripts/acceptance.py` 路径；命令从业务根执行，输入追加 `--input data/文件名`。

- **研究接入：新接入 CSV 插件，保留原有源码**。运行 `.venv/bin/python -I -B "$ACCEPT" red . --draft` 并传入所需文件；在 `var/acceptance/draft/production/` 用独立模块名实现新来源，改草稿 `factorlab.toml` 和必要的 `configs/replay.toml`。原仓 `data/` 只经 `--input` 传入，不提前覆盖原插件或注册。
- **现有 CSV 插件增加网页或定时采集工具**。用 `.venv/bin/python -I -B "$ACCEPT" red .`，**不加 `--draft`**。独立采集脚本无需注册，授权后写到原仓 `production/` 并执行真实采集，计算插件仍读原 CSV 路径。

原仓草稿只改 tests/，测试引用正式模块和配置。retest . 在副本合并草稿并测试；publish . 不加 --draft，一次预检、回归、安装、发布、复验，保留测试、原始输出和首次失败；不撤实现重演。异常保留现场，禁改 artifacts/current.json 或删运行目录。自定义校验及拒绝用单测触发并核对值或错误码；未测不报覆盖率。详见[草稿说明](../../factorlab-studio/references/acceptance.md)。
