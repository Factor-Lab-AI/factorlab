---
name: factorlab-replay
description: 在 FactorLab 业务仓配置历史推演、资金、交易成本和基准，验证相同冻结计划在批量回放与 Studio 模拟盘产生一致的订单、成交、现金和净值。
---

# L5 历史推演

只查业务仓、配套资料、命令帮助和公开 API。不要通过 `inspect.getsource`、反编译或打开安装目录读取框架实现。首次 Red 已记录后，禁止清空、改写或删除 `var/acceptance/`。修正测试后用 `retest`，不要覆盖首次记录。新任务用新的 `--label`。

定位业务仓的 `factorlab.toml` 和 `configs/`。确认要推演的规则与信号、数据分辨率、决策窗口、结算时段、基准和交易成本的单位。使用框架已有的日频事件执行机制。业务交付包含回放配置、预期账本样例与对账结果。

## 核对两个历史版本的交易成本

读完项目声明、注册和回放配置后，在业务仓根调用 [diagnose.py](../factorlab-studio/scripts/diagnose.py) 的 `costs`。将 `SKILLS` 设为整套 Skill 的父目录。只有一个旧版本时可直接执行下面的命令。多个旧版本须追加 `--old 完整历史编号`，指定当前版可再加 `--run 完整当前编号`。有文件输入时逐一传 `--input data/相对文件名`。

```sh
SKILLS=../skills
.venv/bin/python -I -B "$SKILLS/factorlab-studio/scripts/diagnose.py" . costs
```

这一条命令会按实际编号分别运行 `.venv/bin/factorlab verify --run`，调用 [compare_costs.py](scripts/compare_costs.py) 并在临时副本完成 `verify_project.py` 预检和当前版本复验。**不要另行重定向，不要为补充现金、费率或基准而开库。** 只从 `var/acceptance/` 中的文件回答。

- `old.json` 和 `verify.json` 分别是旧版、当前版的原始回执。`costs.json` 直接保存原工具的六字段结果。手续费来自逐笔成交费用之和，使用各自的执行开盘、买卖方向、滑点和成交量核对。期末净值含现金、持仓市值和待结算金额。
- `details.json` 是同一工具加 `--details` 的原始输出。`old`、`current` 各含 `last_cash`、`initial_cash`、`benchmark`、`event_count`、`status` 和该版账本的 `release_sha256`。用 `last_cash` 解释现金，用 `last_nav` 解释净值。两次输出的原有字段已逐项核对。
- `diagnosis.json` 汇总获选策略、数据来源、归档引用、子命令和结果。用 `preflight.json` 核对重算，用 `published.json` 核对当前发布。不得用当前配置推测旧版费率。

初次排查与后续复核都不允许在原仓启动 Studio、连接任何 SQLite（包括 `mode=ro` 和 `immutable=1`）、扫描或复制 `artifacts/state/`、手写指针、执行原仓 `run` 或清除附属文件。版本不明确或核验失败时停止，保留错误。重验另给 `--label`。见[诊断使用说明](../factorlab-studio/docs/diagnostics.md)。

## 动手前

**向用户交付时**，发布成功后直接引用 `summary.json` 中的 `delivery_text` 四行对账说明，再补充本层改动、测试和业务结果。若只做检查或诊断，只写已经执行的步骤。`check.json` 只含项目、`project_sha256` 与插件注册。不要把不同命令的结果概括成全部输出相同。

**发布前后都不要在原仓运行整套 unittest 或 pytest。** `publish` 已在副本用业务解释器执行 `-I -B -m unittest discover -s tests`，`green.log`、`test_result` 和对应尝试的 `commands.json` 是实际证据。需要补测时使用 `.venv/bin/python -I -B "$ACCEPT" retest .`，追加与发布相同的 `--input`。切勿在原仓直接调用会执行 `run` 的模板单测。

用户指定 `.venv/bin/factorlab` 命令行入口时，按授权在同一个业务仓另存每条命令的原始输出。比较时只配对同一命令、同一运行和同一发布。不同副本即使运行编号相同，`releases` 也可能不同。

所有交付证据，包括用户另取名的 JSON，统一写进 `var/acceptance/`。临时文件放在这里或进程专属 `TMPDIR`，禁写全局 `/tmp`。只读排查按要求复现和核验，保留原文件、发布指针及账户。

变更前在原仓 `tests/` 写出目标断言，核对真实失败。将 `ACCEPT` 设为同套 `factorlab-studio/scripts/acceptance.py` 的实际路径。各命令从业务根执行，每份输入都要追加 `--input data/文件名`。

- **调整推演配置**。运行 `.venv/bin/python -I -B "$ACCEPT" red . --draft`。新配置只写入 `var/acceptance/draft/configs/replay.toml`，按授权修改草稿研究窗口。以现有业务插件生成对账预期，不改其他模块或原注册。
- **核验旧版、检查费用或诊断缺报价**。只运行相应核对命令，不改业务，不进入草稿、不发布。

草稿模式下，原仓只编辑 `tests/`，测试按正式路径引用新模块和配置。用 `retest .` 在临时副本合并草稿并测试，`publish .` 自动预检和安装，不再加 `--draft`。异常时保留现场，禁止手改 `artifacts/current.json` 或删除任何运行目录。详见[草稿说明](../factorlab-studio/references/acceptance.md)。

`publish` 一次完成隔离预检、回归、正式发布与复验，并保留测试原件和原始输出。保留首次真实失败，不要撤走实现后重演。自定义校验或额外拒绝分支要用单测直接触发，核对返回值或错误码。没有实测覆盖率时不要报百分比。

## 配置

将[示例配置](assets/replay.toml)中的四个字段按需求写入草稿的 `configs/replay.toml`。保留下面的键集合。

| 键 | 核对方式 |
| --- | --- |
| `initial_cash` | 正的有限金额，币种与数据一致。示例为 20,000。 |
| `fee_bps` | 佣金基点数。0.1% 填 10，合法范围为 0 到小于 10,000。 |
| `slippage_bps` | 滑点基点数。买入加价、卖出减价，取值范围同上。 |
| `benchmark` | 证券 ID 字符串。示例 A 必须按实际数据替换，检查搜索及决策期间都有该证券的开盘报价。 |

在 `configs/research.toml` 核对 `signal = "model:<证券模型ID>"`。检查搜索、决策窗口及结算尾部，以交易日计数，区间左闭右开，`decision_end + horizon` 严格小于交易日总数。回放使用决策后的实际开盘事件，在事件内按原始成交开盘价计价。信号后没有下一个可执行事件时要保留未执行的原因。

## 先确定对账预期

- 用测试固定一组简单金额。若初始现金 1,000、权重 0.5、原始开盘 100、佣金 10 bp、滑点 0、每手一股，则首次买入 5 股，费用 0.50，现金 499.50。下一决策降至 0，在 110 卖出 5 股，费用 0.55，最后现金与净值均为 1,048.95。
- 买入按原始执行价乘以 `1 + slippage_bps / 10000`，卖出按原始执行价乘以 `1 - slippage_bps / 10000`。例如 2 bp 滑点对应买入乘 1.0002、卖出乘 0.9998。拆股时先对照 `split_ratio`、原持仓和执行价。缺开盘的标的检查拒单或未成交原因，禁止用收盘价补成交。
- 有意空仓时预期为完整事件序列、零成交和相应现金曲线。若意外无成交，先查选中的规则、实际目标权重、可执行事件、价格和资金。

## 分方向复算成交

解释价格或费用时，从实际发布的 `fill.detail` 解析出单笔成交，先核对 `price` 和同证券同一时刻的 `execution_open`。将该版本费用、滑点和原始成交传给下方函数。只引用已验算的方向、乘数和金额。同一项目的不同历史版本可能有不同费率。

~~~python
def verify_fill_costs(fill: dict, fee_bps: float, slippage_bps: float) -> dict:
    if fill["side"] == "buy":
        multiplier = 1 + slippage_bps / 10000
    elif fill["side"] == "sell":
        multiplier = 1 - slippage_bps / 10000
    else:
        raise ValueError("UNKNOWN_SIDE")
    price = fill["price"] * multiplier
    fee = fill["quantity"] * price * (fee_bps / 10000)
    if not (abs(price - fill["fill_price"]) <= 1e-12 and abs(fee - fill["fee"]) <= 1e-12):
        raise ValueError("FILL_COST_MISMATCH")
    return {"side": fill["side"], "multiplier": multiplier, "fill_price": price, "fee": fee}
~~~

## 用同一发布对账

历史比较时分列期末现金与净值。`costs` 诊断已在静态副本核对 `report.cash`，直接引用 `details.json` 的 `last_cash`。同一份回执的 `last_nav` 为末个事件的现金、持仓市值和待结算金额之和。费率也按版本分别保存，不需要重新查询任何库或切换指针。

1. 改配置时先完成上面的 `red`。改动完成后，用 `.venv/bin/python -I -B "$ACCEPT" publish . --strategy leaders --first-buy` 一次完成测试、发布和对账。把 `leaders` 换成真实规则，按需追加 `--input`。仅核对已有发布时，用 `factorlab-studio/scripts/verify_project.py` 的预检和 `--run` 两种方式，保存两份回执。
2. `--first-buy` 依据首笔买入的独立执行报价、滑点及费用重新计价，检查账本，`publish` 额外写 `var/acceptance/first.json`。需要精确零成交时改用 `--expect-no-fills`。B 发布的 `fill`、`nav` 和 `replay` 提供成交、现金、净值、完整请求和报告，可在本地只读复核。按 `fill_id` 比较成交及其 `decision_id`，按 `seq` 比较每期现金和净值。
3. **只做对账就只在副本建账**。上述脚本已在副本中用相同的策略、区间和成本运行真实模拟盘并完整比对。在原仓启动新账户会永久新增账本，停止服务也会保留记录。只有用户明确要在其业务仓保存模拟账户时才在那里创建。
4. 比较两版费用时按上面的历史成本流程执行。要诊断缺开盘，定位 `MISSING_PRICE` 订单、同事件的成交数及首次后续成交的时间。无效基准和结算尾不足时，保留失败码和原运行，按用户要求给出可选参数。
