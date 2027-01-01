# factorlab-demo

这是 FactorLab 主工程的内置演示。四只虚构证券 A、B、C、D 的 60 个交易日由本地代码合成。默认研究发布数据、因子、模型、策略、模拟五类结果，样例回放产生 28 笔模拟成交。它只用于验证流程。

## 在主工程根目录运行

```sh
python3 -I scripts/build.py
python3 -I scripts/demo.py --check
python3 -I scripts/demo.py --port 8131
```

需要 Python 3.11+、uv、Node 22.12+ 和 pnpm 10.15.1。依赖缓存齐备时，可将第一条换成 `python3 -I scripts/build.py --offline`。默认端口为 8131，已占用时请指定其他端口。

打开 [工作台](http://127.0.0.1:8131/studio/) 体验从研究到模拟的流程。

1. 在[模型与角色](http://127.0.0.1:8131/studio/#/settings)查看自动检测的智能体。展开可搜索完整候选列表、查看命令和目录来源、保存模型及强度偏好。未安装的项可展开预览。新安装后点击「重新检测」。若从精简环境启动，可将额外的绝对安装目录加入宿主 `FACTORLAB_AGENT_PATH` 再启动。只识别命令文件的存在与执行属性，不读取个人配置，真实模型调用保持关闭。如需展示经宿主核对的模型清单，可将只含模型标识与强度的导出放到主工程 `var/demo/agent-catalog/models.json`，或用 `FACTORLAB_DEMO_CATALOG` 显式指定绝对路径。重启和版本更新不会重新请求账号目录。刷新会重新读取该文件，不启动 Orca。没有可用 Agent 时也可选 `DEMO` 通道体验模型与强度联动。
2. 在「RSI 研究」创建任务，使用默认脚本角色走完整个流程。也可以指定人工交接，在任务详情中从可选参数里提交提案。
3. 在「模拟盘」查看回放计划和模拟账户。合成结果不代表真实收益。

## 版本与更新

每次标准构建都在源码外用候选 wheel 安装新的干净副本，先跑研究、回放、校验、Studio 和本目录的 [回归测试](tests/test_project.py)。失败保留上一版。成功后更新 `var/demo/current.json`，已启动的演示会核对新版本并切换，刷新浏览器即可。仅编辑源文件不会启动构建。

- `demo/` 只维护配置、插件、依赖声明、测试和可执行的 `start.sh`、`update-framework.sh`，无嵌套 Git。两个脚本与 `factorlab/starter/` 模板逐字一致，参与演示源码摘要，安装副本保留 0755 权限。不要把旧独立仓的虚拟环境、历史记录、状态或密钥迁移到这里。
- `var/demo/releases/<release>/` 保存已验运行副本，副本同样包含上述两个脚本并绑定对应摘要。禁止原地修改任何冻结发布（包括其中脚本、配置、状态和虚拟环境）。同一版本重复构建保留本地记录。不同版本独立保存任务、模型配置和模拟账户。查阅旧记录时可用 `python3 -I scripts/demo.py --release <完整版本摘要> --port 8147`，不改变当前版本。
- 需要试用 `update-framework.sh` 升级时，先把可写的已验副本复制到 `var/demo/releases/` 之外，或通过标准构建重建演示；升级只在另复制/重建的可写副本中进行，不改变当前发布链、`var/demo/current.json` 或既有冻结副本。升级后先运行 `.venv/bin/factorlab check`，再自行运行 `.venv/bin/factorlab run`，然后可用 `./start.sh` 启动。
- 默认 pytest 会在临时端口运行实际浏览器检查。若需复查单个副本，先停止占用该副本的 Studio，进入对应的运行目录，再执行 `.venv/bin/python -I -B -m unittest discover -s tests`。

普通研究项目继续在主工程外使用 [factorlab-init](../skills/factorlab-init/SKILL.md) 建仓。详见[更新与恢复约定](../docs/contract.md#内置演示)。
