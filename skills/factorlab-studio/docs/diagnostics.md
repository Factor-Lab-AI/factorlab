# 核验已发布的项目

在用户指定的受信任业务仓根使用安装好的 `.venv`。将本套 Skill 的父目录设为 `SKILLS`。下面用与业务仓同级的 `skills/` 举例，路径不同时替换为实际位置。成本比较同时需要同一套里的 `factorlab-replay`。

```sh
SKILLS=../skills
DIAG="$SKILLS/factorlab-studio/scripts/diagnose.py"
.venv/bin/python -I -B "$DIAG" --help
.venv/bin/python -I -B "$DIAG" . choices --help
```

## 开始前按名确认输入

**从首条命令开始只访问明确路径。** 直接按文件名读取 `AGENTS.md`、`factorlab.toml`、`configs/research.toml`、`configs/replay.toml`。不要先遍历项目。根目录的 `find`、`tree`、递归搜索和通配符展开都可能进入私有目录。过滤掉输出中的名称无法撤销已发生的访问。不要打开或枚举 `artifacts/state/` 下任何层级。

不确定授权路径是否齐全时，先运行下面的可选检查。参数按实际提供的文件填写，逐一写出相对路径，不用通配符。

```sh
.venv/bin/python -I -B "$DIAG" . inputs \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv
```

`inputs` 只检查文件类型和路径。它不读取文件内容、不列目录、不连接数据库、不启动 Studio，也不创建证据文件。标准输出是一份 JSON。`files` 先列出上述四个固定路径，再按参数顺序列出显式输入。`inputs` 只列显式输入，省略 `--input` 时为空列表。输入缺失、重复、越界、是目录或含链接时退出 1，只返回错误。先查明正确文件名，不能回退搜索全仓。文件存在不代表其内容已经通过验证。

## 执行诊断与引用回执

按需选择以下一条诊断命令。四种诊断都在 `var/acceptance/` 自动保存证据，**不要再次重定向到这些文件**。精确定位可追加 `--run 完整当前编号`。省略时锁定当前指针，执行 `.venv/bin/factorlab verify --run`，以原始回执 `verify.json` 为准。多个诊断或重复检查给每次任务加不同的 `--label NAME`，证据写在 `var/acceptance/NAME/`。名称以字母或数字开头，最多 64 个英文字母、数字、短横线和下划线。

- 生产插件要读的文件逐一传 `--input data/相对文件名`。例如另有获准的财报文件，再加 `--input data/reports.csv`。纯代码生成数据时省略所有 `--input`。禁止绝对路径、上级目录和链接。
- 诊断使用公开投影及受控副本。包括补充取数在内，不要在原项目启动服务、运行发布或模板测试，不连接原仓 SQLite，不扫描或复制 `artifacts/state/` 或内部评估表。即使只查一个数字或表结构，也不要用 `mode=ro`、`immutable=1` 或手写 SQL 代替隔离工具。
- `diagnosis.json` 是一次完整诊断的记录，含选中的运行、数据来源摘要、发布引用、实际获选规则、信号、输入清单、行数、查验结果及上下文。子命令在 `commands` 中保留参数、时间、退出码和原始输出的 SHA-256，命令路径用程序名表示。引用其中的数据与同目录原始回执即可。用户另需的字段若没有公开依据，说明缺口。

`maturity` 与 `exit` 成功后，在业务结论和数据来源之外，直接引用 `diagnosis.json` 中的 `delivery_text` 四行。每一行只写相应文件能证明的事实，不要合并成“全部字段逐项一致”。运行、发布或计数不一致时工具会拒绝生成这段说明。

| 文件 | 用于证明 |
| --- | --- |
| `artifacts/current.json` | 项目标识、当前运行编号和运行回执索引。它没有逐层发布摘要或成交笔数。 |
| `verify.json` | 正式运行编号、来源摘要、各层发布摘要和成交笔数。它没有事件数或净值行数。 |
| `published.json` | 同一正式版本的复验，以及回放事件数、净值行数和追溯成交笔数。 |
| `preflight.json` | 隔离重算的结果，独立核对其运行编号和发布摘要。 |

## 模型每折训练样本

```sh
.venv/bin/python -I -B "$DIAG" . maturity \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv
```

有多个在册模型时追加 `--model ID`。本项适用于日频证券模型和开盘到开盘的远期标签。在已验证的 Studio 副本上，按 search、decision 两折分别取 `label_value` 的 fit 行，逐键核对原因、可用标记和截止时刻，再与 `feature_binding.n_train` 交叉核对。不要把评分阶段的标签或插件自行过滤特征后的数量当成 `n_train`。

`maturity.json` 逐折列出 `n_train`、`missing_entry`、`missing_exit`、`unmatured`。在 `diagnosis.json` 的 `context.folds` 核对总数、训练截止和各类示例。入场是信号后的下一交易日开盘，退出在其后第 `horizon` 个交易日开盘。某天无报价仍占一个交易日，改用下一条有价记录会改变持有期和标签何时可知。

`context.gap_opens` 只列 fit 行实际引用的缺价开盘，按 `open_at`、`sid` 排序。同一证券同一开盘可能既是某个样本缺失的入场价，也是另一条样本缺失的退出价。这里只列一次，并在 `folds` 中按 search、decision 顺序列出涉及的折。没有此类缺价时为空列表。回答可直接使用 `open_at` 的 UTC 日期，不要把从零开始的下标写成自然序数。

## 成分退出与实际卖出

```sh
.venv/bin/python -I -B "$DIAG" . exit --sid B \
  --input data/sessions.csv --input data/membership.csv --input data/bars.csv
```

`--sid` 使用原证券文本，保留前导零。多次退出时追加 `--excluded-at` 和带时区的首次排除收盘时刻。取当时可见的成员修订，按 `start <= 收盘 < end_excl` 判断是否仍在池，核实首次排除时的决策目标，再按决策编号确认下一交易日开盘的清仓成交。

`exit.json` 给出证券、首次排除时点、决策、卖出时点、数量和成交编号。用 `context.prior_fills` 及 `splits` 说明持仓如何变化，核实清仓前后的股数以及 `execution_open`、`fill_price` 和 `fee`。不要将排除当日上午由更早决策触发的调仓计作退出。没有后续开盘、目标不为零、成交缺失、关联不明或未卖清，均不能报告已清仓。

## 新旧两版的交易成本

```sh
.venv/bin/python -I -B "$DIAG" . costs
```

只有一个旧版本时自动配对。存在多个旧版本时必须由用户指明，追加 `--old 完整历史编号`。两份运行各用自己的交易成本和实际报价。工具另存 `old.json`，并调用 [compare_costs.py](../../factorlab-replay/scripts/compare_costs.py) 的默认及 `--details` 两种形式。两次都仅在校验后的临时发布副本读取对应账本，原仓不切换版本。

| 文件 | 如何对账 |
| --- | --- |
| `costs.json` | 每个版本保留原始六项。运行编号、佣金和滑点基点、成交笔数、累计费用、期末净值。 |
| `details.json` | 同一版本的六项应与上表逐项一致。另含 `last_cash`、`initial_cash`、`benchmark`、`event_count`、`status` 和账本摘要。 |

一基点为 0.01%。买入成交价为报价乘以一加滑点率，卖出乘以一减滑点率。佣金按成交价、数量和佣金率复算。净值含现金、持仓市值与待结算金额。需要引用期末现金时读 `details.json`，不应从净值倒推。

前三种诊断均自动调用 [verify_project.py](../scripts/verify_project.py)，保存 `preflight.json` 与 `published.json`。前者确认隔离重算，后者用 `--run` 绑定当前正式版本。预检和正式发布可能产生不同的发布摘要，逐项对照的是 `published.json` 和当前 `verify.json`。成交为零时也要回放到终态。

## 参数范围与候选拒绝

例如用户指定整数回看期，先将 `VALUE` 设为实际请求值。下例使用整数 3。试验使用真实注册和获选策略，不需要提前查询策略库。

```sh
VALUE=3
.venv/bin/python -I -B "$DIAG" . choices \
  --layer L2 --plugin drift --field lookback --requested "$VALUE"
```

层级支持 L2、L3、L4。插件和字段用确切 ID，`--requested` 为 JSON 标量。整数 `3`、浮点数 `3.0`、字符串 `'"3"'` 需按配置区分，不能擅自改值或扩充候选。

1. 从隔离 Studio 取实际获选策略与指定插件的有序候选，`choices.json` 保留 `plugin`、`field`、`allowed`、`requested`。
2. 在当前运行执行基线复验并保留 `baseline.json`，随后以同一运行号和策略调用 `verify_project.py --run … --trial …`，实际试验用户请求。
3. 接受时退出 0，保存 `trial.json`。请求超范围且真实收到相应拒绝时退出 1，`error.json` 与命令 stderr 完全一致，`diagnosis.json` 的 `outcome` 为 `rejected`。退出码为 1 却没有该拒绝回执时，按普通失败处理，不能宣称已经验证了越界行为。

## 失败后怎么办

配置和参数语法错误会给出错误码。核对执行目录、运行编号和实际输入，原样保留首次记录。错误编号、发布损坏、输入变化、无法唯一确定历史版本或策略都会阻止成功归档。重复使用完整证据目录返回 `EVIDENCE_EXISTS`，不要清空原件。工具会重新执行精确验证，已存在的 `verify.json` 或 `old.json` 仅当内容逐字节相同且为无链接普通文件时才原样保留。若任务已经完成，直接引用现有证据。需要重验时换一个新的 `--label`。
