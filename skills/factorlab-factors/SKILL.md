---
name: factorlab-factors
description: 在 FactorLab 业务仓把用户的因子公式落成插件和可搜索参数，接入行情或财报，用已发布数据检验交易日窗口、缺值、时点可见性和 Studio 的 L2 研究结果。
---

# L2 因子发掘

## 查询或验收实际因子值

取旧值作对照、核对新发布、查看定义和候选时，都用本 Skill 的 [read_factors.py](scripts/read_factors.py)。**原仓不要启动 Studio，也不要连接原仓 SQLite。** 单纯打开服务并发出 GET 也可能改变旧状态库。只读操作不要访问 `artifacts/state/`。工具会在临时副本运行 Studio，按版本取全数据，结束后关闭服务。已有取数入口，不要另写逐页循环或保存每一页。

在业务根用 `.venv/bin/factorlab verify` 确认当前完整编号。把 `READER` 设为本 Skill 中脚本的路径，`RUN_ID` 和 `FACTOR` 换为实际编号和因子 ID。发布后可直接从本次 `run.json` 取得编号。只在获准读取研究行情时使用 `--with-prices`。

```sh
mkdir -p var/acceptance
.venv/bin/python -I -B "$READER" . --run "$RUN_ID" --factor "$FACTOR" --with-prices \
  > var/acceptance/factor_rows.json
```

一次调用返回一份 JSON。`factor_def`、`catalog` 和 `factor_value` 对应所选因子，省略 `--factor` 可读全部。用同一份输出里 `bars`、`membership` 按信号当时可用的最新修订独立复算，核对键、原因、缺值和数值，绝对误差上限 `1e-12`。不要在聊天中回显整张表。不同版本的回执分开保存。先检查退出码，失败时不能把重定向产生的空文件当成结果。

每页 100 行，`total_rows` 是筛选前全表条数，`matched_rows` 是筛选后条数，`pages` 为实际因子值页数。默认每张表最多 1,000 页，可用 `--max-pages` 明确预算。页码错位、键重复、提前空页、元数据漂移或预算不足时停止，核对版本和输入后再决定是否调整预算。不要改用原仓服务重试。

只查业务仓、配套资料、命令帮助和公开 API。不要通过 `inspect.getsource`、反编译或打开安装目录读取框架实现。首次 Red 已记录后，禁止清空、改写或删除 `var/acceptance/`。修正测试后用 `retest`，不要覆盖首次记录。新任务用新的 `--label`。

从指定业务仓的 `factorlab.toml` 和 `configs/research.toml` 确认当前注册、已有特征及时间范围。先把用户公式写成一个可以手算的断言，明确分子、分母、窗口单位、可知时刻、缺值和零分母处理。只用用户授权的本地输入。源码依赖已安装的 `factorlab.api`，所需表由框架提供。

## 动手前

测试直接按注册读取业务插件。`-I` 模式不会把业务仓根当作可导入模块的搜索路径，不要用 `find_spec` 探测本地插件包。示例用于可信业务仓里的测试方法，`expected` 是本次需要的因子 ID。

~~~python
from pathlib import Path
import runpy
import tomllib

def registered_factor(test_case, expected):
    config = tomllib.loads(Path("factorlab.toml").read_text(encoding="utf-8"))
    registered = {item["id"]: item["module"] for item in config["factors"]}
    test_case.assertIn(expected, registered)
    path = Path("factors") / (registered[expected] + ".py")
    return runpy.run_path(str(path))["build"]()
~~~

在业务测试里用 `registered_factor(self, expected)` 取得插件，再用独立手算的小样本覆盖修订行和缺失值。首次失败若包含错误的测试导入，保留原始尝试，修正测试再用 `retest`，禁止删掉证据重新制造失败。

**向用户交付时**，发布成功后直接引用 `summary.json` 中的 `delivery_text` 四行对账说明，再补充本层改动、测试和业务结果。若只做检查或诊断，只写已经执行的步骤。`check.json` 只含项目、`project_sha256` 与插件注册。不要把不同命令的结果概括成全部输出相同。

**发布前后都不要在原仓运行整套 unittest 或 pytest。** `publish` 已在副本用业务解释器执行 `-I -B -m unittest discover -s tests`，`green.log`、`test_result` 和对应尝试的 `commands.json` 是实际证据。需要补测时使用 `.venv/bin/python -I -B "$ACCEPT" retest .`，追加与发布相同的 `--input`。切勿在原仓直接调用会执行 `run` 的模板单测。

用户指定 `.venv/bin/factorlab` 命令行入口时，按授权在同一个业务仓另存每条命令的原始输出。比较时只配对同一命令、同一运行和同一发布。不同副本即使运行编号相同，`releases` 也可能不同。

所有交付证据，包括用户另取名的 JSON，统一写进 `var/acceptance/`。临时文件放在这里或进程专属 `TMPDIR`，禁写全局 `/tmp`。只读排查按要求复现和核验，保留原文件、发布指针及账户。

变更前在原仓 `tests/` 写出目标断言，核对真实失败。将 `ACCEPT` 设为同套 `factorlab-studio/scripts/acceptance.py` 的实际路径。各命令从业务根执行，每份输入都要追加 `--input data/文件名`。

- **新增因子**。运行 `.venv/bin/python -I -B "$ACCEPT" red . --draft`。新代码只写在 `var/acceptance/draft/factors/<新模块>.py`，只编辑草稿的 `factorlab.toml` 和明确需要的配置。保留旧模块、窗口和未获准修改的信号。
- **用户要求原地升级已有因子**。保留原版本和注册备份，使用 `.venv/bin/python -I -B "$ACCEPT" red .`，不带 `--draft`。只修改明确获准的原模块、版本和注册。

草稿模式下，原仓只编辑 `tests/`，测试按正式路径引用新模块和配置。用 `retest .` 在临时副本合并草稿并测试，`publish .` 自动预检和安装，不再加 `--draft`。异常时保留现场，禁止手改 `artifacts/current.json` 或删除任何运行目录。详见[草稿说明](../factorlab-studio/references/acceptance.md)。

`publish` 一次完成隔离预检、回归、正式发布与复验，并保留测试原件和原始输出。保留首次真实失败，不要撤走实现后重演。自定义校验或额外拒绝分支要用单测直接触发，核对返回值或错误码。没有实测覆盖率时不要报百分比。

## 选择起点

| 公式 | 新增时放入草稿的代码 | 合并到 factorlab.toml 的片段 |
| --- | --- | --- |
| 当日开收收益乘 `scale` | [factors/intraday_return.py](assets/intraday_return.py) | [registration.toml](assets/registration.toml) |
| 相隔 `lookback` 个交易日的收盘收益 | [factors/momentum.py](assets/momentum.py) | [momentum.toml](assets/momentum.toml) |

保留原项目身份和用户注册。每个 `[[factors]]` 指向一个 `factors/<module>.py`，由无参 `build()` 返回 `FactorPlugin`。`id` 等于实例的 `name`，同层唯一。`module` 省略扩展名。两者使用英文字母开头的 1–64 位英文字母、数字或下划线。改算法时同步更新注册与插件的 `version`，以及实现标识 `code_version`。

## 实现 compute

`compute(data, signals, params)` 返回当期截面行。框架每次传一个信号时点和 `requires` 声明的表。数据可能保留同一观测的多个已知修订。用 `visible_bars`、`members_as_of` 和 `session_grid` 处理对应投影。

| 输入 | 可用字段与处理 |
| --- | --- |
| `bars` | 按 `sid, bar_end, available_at` 取当时可见的研究价 `open, close` 和 `volume`。整行缺失、迟到行情及空值都需要有显式处理。 |
| `membership` | 使用 `sid, start, end_excl, available_at` 识别当前有效且当时已知的成员。 |
| `sessions` | 按 `bar_end` 定位当前信号，截断未来日历。窗口按市场日历序号推进，缺价日仍占一个位置。 |
| `reports` | 按 `sid, period_end` 取信号前已披露的最新可见修订，值为 `net_profit`。依赖它的插件需要 L1 发布财报。 |

每个有效成员在同一信号至多一行。写入 `name, sid, signal_at, available_at, value, reason`。名称与插件相同，两个时刻都等于该次信号，值为有限数或 `None`，原因非空。若用户的因子延迟生效，应把计算安排在实际可知的信号时点。

例如 20 日动量需要包括当前日在内连续 21 个收盘。首尾为 100 和 120 时预期为 0.2。模板在历史不足时给出 `INSUFFICIENT_HISTORY`，任一收盘缺失时给出 `MISSING_INPUT`。加入下一日才知道的历史修订，再算同一信号，结果应一致。

## 注册、交给模型并验证

1. Studio 的可调参数写进 `search`。每个候选列表包含代码默认值，类型精确一致，去重后包含 1–256 项。20 日动量示例公开 20、5、10。只用代码默认值时可省略 `search`。采用某个候选用于完整发布时，要同步修改 `default_params` 和版本。
2. 仅发掘因子可保留原 `features`。要供 L3 使用时，显式加入 `factor:momentum` 等令牌，按用户约定保持顺序。完整运行会执行所有已注册的因子和模型。若从建仓样例扩展到两个特征，先适配或按用户意图替换 `trend_score` 的单特征注册，保留原源码。预热和训练窗口需覆盖最长回看期及足够的成熟标签。
3. 运行 `.venv/bin/python -I -B "$ACCEPT" publish . --strategy leaders --trial L2 momentum '{"lookback":5}'`。将示例规则、因子和参数换成实际值，逐个追加输入文件。预检和发布都执行默认与指定试验；已知只有固定参数时可省略 `--trial`。
4. 发布通过后，按本页开头的命令用 `read_factors.py` 读取实际值。Studio 数据中心隐藏 `factor_def.params`，请从 `catalog` 核对插件默认值和候选，从试验的 `metrics.params` 核对试跑参数。交付版本、实测参数、核对行数与误差。

## 其他常见需求

- **财报因子**。先按信号时刻剔除尚未披露的记录，再按 `(period_end, available_at)` 取最大值。较旧报告期的晚近修订不会替代更新报告期。零利润和亏损都可参与计算。缺少必要的 `reports` 时，核对因子的 `requires` 和实际发布的表，保留 `MISSING_REQUIRED_INPUT` 与旧版回执，禁止静默删除依赖。
- **把试验值设为默认值**。比较原版与新版本的相同 `sid, signal_at` 及窗口边界，核对注册版本、`code_version` 和真实 `default_params`。单纯修改搜索数组次序只影响可选项。
- **信号交接**。新增因子后，核对使用它的模型是否按期望顺序绑定。新行的 `reason` 应能区分历史不足、断价和无效分母。
