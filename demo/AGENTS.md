# 内置合成演示

本项目是主工程维护的合成演示样例，无嵌套 Git。框架边界和交付规则见[主工程协作说明](../AGENTS.md)。在 `factorlab.toml` 注册本地可信插件，每个入口用 `build()` 返回公开接口对象。只在 `production/` 生产合成数据，策略只返回权重，成交由框架执行。先写回归再调整业务行为，保持依赖锁和框架一致。

在主工程根运行 `python3 -I scripts/build.py`，依赖已缓存时可加 `--offline`。构建先在干净副本中执行 `.venv/bin/python -I -B -m unittest discover -s tests`，验证通过后才更新 `var/demo/` 下的已验版本。复核当前版本用 `python3 -I scripts/demo.py --check`。用 `python3 -I scripts/demo.py --port 8131` 启动演示，运行中的启动器跟随已通过验证的构建。任何改动都要验证 demo 和受影响入口。

只使用受控合成数据和本机回环。演示关闭真实模型调用，禁止迁移旧仓的状态、环境、密钥和私有业务记录。运行数据、虚拟环境、安装包与历史发布均留在被忽略的运行目录。
