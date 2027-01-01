---
name: factorlab-init
description: 从空目录创建独立的 FactorLab 业务 Git 仓，锁定本地框架 wheel，安装研究环境，运行合成行情、因子发掘、模型训练、策略、模拟回放和 Studio 首验。用户要求初始化 FactorLab 新项目、业务仓或研究样例时使用。
---

# 创建 FactorLab 业务仓

使用随本技能交付的脚本。不要把框架、前端源码、旧项目、密钥或真实行情复制进业务仓。

1. 确定用户要创建的本地目标目录。用户没有给出位置且无法从上下文确定时，询问目标路径。父目录必须存在且位于已有 Git 仓及其关联工作树之外。目标可以不存在，也可以是空目录。不要清理、覆盖或借用已有仓库。
2. 检查本机有 Python 3.11+、Git 和 uv。脚本优先用已安装的 Python 3.12。按需使用可信的 `factorlab_framework-0.1.0-py3-none-any.whl` 及其同目录的 `.whl.sha256` 摘要。仓内技能会自动从框架根目录的 `dist/` 查找。独立复制的技能使用 `--wheel` 指定文件。摘要用于检测错包或文件损坏，应从可信渠道取得构建和摘要。
3. 将下方的技能目录和目标路径替换成真实绝对路径。保留 `-I`。使用者给定名称时可附加 `--name`。已有精确依赖缓存或要求离线时附加 `--offline`。常规模式只从包索引获取带哈希的依赖。

```sh
python3 -I "$SKILL_DIR/scripts/create.py" "$TARGET"
```

4. 核对退出码为零且返回 `project`、`framework`、`wheel_sha256`、`run_id`、`fills` 和 `studio=ok`。进入新仓执行 `.venv/bin/factorlab verify`，确认运行编号一致。用 `git status --short` 确认环境和产物未被跟踪，并确认新仓根目录存在可执行的 `start.sh` 与 `update-framework.sh`，两者均未被忽略、可被 Git 跟踪。建仓和验收流程本身不启动常驻服务，不得提交、添加远端或推送，不要写 Git 索引，也不要覆盖已有目录。
5. 告诉用户新仓路径、框架版本、合成首验结果、启动方式和升级方式。新仓根目录已有可执行的 `./start.sh`，推荐用它一键启动同源 Studio 后台 API 与 Web；也可以使用 `.venv/bin/factorlab studio`。`./start.sh` 使用项目自己的 `.venv`，可从任意 cwd 用绝对或相对路径启动（项目路径含空格或中文也可以），支持 `--port N` 和 `--port=N`（默认 8131），只接受 `--port`，会拒绝 `--project` 等其它参数；启动后打开终端打印的 localhost URL，按 Ctrl+C 停止。不要把启动常驻服务作为建仓步骤，也不要自动安装依赖或自动执行 `factorlab run`。普通业务项目默认允许模型调用，无需设置 `FACTORLAB_ENABLE_MODEL_CALLS=1`；需要关闭时显式设置 `FACTORLAB_ENABLE_MODEL_CALLS=0`（空字符串或其他非 1 值同样按关闭处理）。内置演示项目始终禁止真实模型调用；`./start.sh` 不设置、不改写、不删除该变量。缺 `.venv` 或运行依赖时，让用户按新仓 README.md 的“新环境恢复”一节重建环境。
6. 新仓根目录同时提供可执行的 `./update-framework.sh`，用于停服后以本地 wheel 升级框架：`./update-framework.sh --wheel PATH [--offline]`，`--help` 可直接查看中文用法（不依赖项目文件、`.venv` 或 Python）。脚本按自身目录定位项目根，可从任意 cwd 用绝对或相对路径调用（路径含空格或中文也可以），相对 `--wheel` 按调用者当前 cwd 解析为绝对路径；只接受 `--wheel PATH`、`--offline` 和 `--help`，拒绝 `--wheel=PATH`、`--project`、重复参数、位置参数、`--`、`-h` 以及 `--help` 附带其它参数；用法错误退出 2，操作失败退出 1，成功退出 0。升级前必须停止 Studio 和所有写入进程（停服）。脚本只接受本地 wheel 和同目录的 `<wheel>.sha256` 摘要文件（摘要只用于核对一致性，不是签名），拒绝同版或降级，只允许严格升版；自动备份在 `.factorlab/backups/`，失败回滚，修复后可再次运行。它不改模型调用开关，也不会自动执行 `factorlab run`；升级后让用户先执行 `.venv/bin/factorlab check`，确认后再自行 `.venv/bin/factorlab run`，然后可用 `./start.sh` 启动 Studio。历史运行需使用备份中的旧环境和旧 wheel 核对。仅用 `factorlab init` 创建的骨架同样包含这两个脚本，需要先按新仓 README 安装依赖并完成首次运行。
7. 说明业务代码在 `production/`、`factors/`、`models/`、`strategies/`，配置在 `factorlab.toml` 和 `configs/`，本地发布、模型及账户在 `artifacts/`。样例使用虚构日行情，无需财报，不验证真实表现。

## 确认目标和回执

- 建仓证据统一存到调用方的 `var/acceptance/`，和目标目录分开。所有临时文件放本次工作区或进程专属 `TMPDIR`。建仓完成后用完整项目路径进入业务仓，或对命令显式传 `--project`。从下级目录启动 CLI 时它只读取当前目录；`./start.sh` 与 `./update-framework.sh` 始终按脚本所在目录定位项目根，不接受 `--project`。
- 验证已有路径的拒绝行为时，把用户给出的原路径直接传给脚本，禁止先解析目录链接。检查隐藏文件、原始内容、工作树和锁都得到保全。坏摘要和被占用的目标都要保留原始标准错误与退出状态。
- 在新项目里继续编写插件和配置时，模板自带的完整单测会执行 `run`。先按对应层的 Skill 从 `factorlab-studio/scripts/acceptance.py red` 开始，在副本中验证。

## 失败恢复

- 遇到 `TARGET_IN_GIT` 时说明可用路径条件，只有用户要求另建才选取父仓之外的新目录，保留原来的 `.git`。非空目录、符号链接或初始化锁会被拒绝。重跑同一条命令也不会更新仓库。保留现场，已有项目用 `verify` 核对。
- 摘要或版本错误时停止使用该 wheel。请从可信构建重新取得匹配的一对文件。不要用可疑包自行生成新摘要。
- 环境安装或首验失败会自动撤回本次暂存目录。若进程遭硬终止，保留锁和临时目录，先确认没有正在执行的初始化。不要自行删除用户文件。
- 用户运行 `./start.sh` 或 `.venv/bin/factorlab studio` 时若 `.venv/bin/python` 缺失、不可执行，或无法导入 `factorlab`、`fastapi`、`uvicorn`，请按项目 README.md 的“新环境恢复”一节重建环境；不要让用户改用全局 Python，也不要自动安装依赖。`./update-framework.sh` 的前置检查同样不写文件、不调用全局 Python、uv 或 git；无法导入 `factorlab.update_framework` 时提示当前项目环境中的框架版本不支持自动升级，并按 README.md 的手动升级说明（停服后按“新环境恢复”换装已核对的新 wheel）处理。缺少 `factorlab.toml`、非法参数、非法端口或端口被占用时按脚本或 CLI 的清晰错误处理，不覆盖已有项目、不杀已有进程。
- 不在聊天中输出令牌、原始业务数据或私有日志。只报告失败阶段、错误码和必要的恢复条件。
