# 内置合成演示

本项目是主工程维护的合成演示样例，无嵌套 Git。框架边界和交付规则见[主工程协作说明](../AGENTS.md)。在 `factorlab.toml` 注册本地可信插件，每个入口用 `build()` 返回公开接口对象。只在 `production/` 生产合成数据，策略只返回权重，成交由框架执行。先写回归再调整业务行为，保持依赖锁和框架一致。

交付或变更演示行为时，按[演示契约](../docs/contract.md#内置演示)验证受影响入口。在主工程根运行 `python3 -I scripts/build.py`，缓存齐备可加 `--offline`。构建在干净副本执行 `.venv/bin/python -I -B -m unittest discover -s tests`，通过后才更新 `var/demo/`。用 `python3 -I scripts/demo.py --check` 核验，`python3 -I scripts/demo.py --port 8131` 启动。仅改本文也会改变演示摘要，下次使用新版前须重新构建。

只使用受控合成数据和本机回环。演示关闭真实模型调用，禁止迁移旧仓的状态、环境、密钥和私有业务记录。运行数据、虚拟环境、安装包与历史发布均留在被忽略的运行目录。

演示源和 `var/demo/releases/` 中的冻结副本都带可执行的 `start.sh` 与 `update-framework.sh`，两者与 `factorlab/starter/` 模板逐字一致并参与摘要。冻结发布只读，禁止原地修改其中任何文件、脚本或状态；变更演示需修改源后重新构建。试验框架升级时先将已验副本复制到发布目录之外（或重建演示），在可写副本中停服后运行 `./update-framework.sh --wheel PATH [--offline]`；升级不改变发布链和当前选择。
