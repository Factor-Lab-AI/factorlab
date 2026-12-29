# 从当前发布重载模型

仅在需要实际重载证券模型时使用本页。只查训练样本、标签成熟或断价原因时，直接使用 [maturity](../../factorlab-studio/docs/diagnostics.md)，无需打开模型状态。

把 `RUN_ID` 设为当前运行的完整编号，在受信任的 `factorlab.project/1` 业务仓根执行。先验证项目，再将已发布模型库复制到专属临时目录，核对文件摘要后只连接这份副本。不要把查询代码写进 `fit` 或 `predict`。

```sh
.venv/bin/python -I -B - "$RUN_ID" <<'PY'
from contextlib import closing
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib

from factorlab.api import model_from_json


def cli(*args):
    output = subprocess.check_output([sys.executable, "-I", "-B", "-m", "factorlab", *args])
    return json.loads(output)


run = cli("verify", "--run", sys.argv[1])
assert run == cli("verify")
assert run["project_sha256"] == cli("check")["project_sha256"]
project = tomllib.loads(Path("factorlab.toml").read_text(encoding="utf-8"))
research = tomllib.loads(Path("configs/research.toml").read_text(encoding="utf-8"))
name = research["signal"].removeprefix("model:")
spec, = [m for m in project["models"] if m["id"] == name]
plugin = runpy.run_path(f"models/{spec['module']}.py")["build"]()
key, = [k for k in run["releases"] if k.startswith("model/")]
folder = Path("artifacts/runs") / run["run_id"] / "published" / key
manifest = json.loads((folder / "manifest.json").read_bytes())
assert manifest["release_sha256"] == run["releases"][key]
assert manifest["database"] == "artifact.sqlite"
with tempfile.TemporaryDirectory(prefix="model-view-") as temp:
    copy = Path(temp).resolve() / "model.sqlite"
    shutil.copyfile(folder / "artifact.sqlite", copy)
    with copy.open("rb") as raw:
        assert hashlib.file_digest(raw, "sha256").hexdigest() == manifest["file_sha256"]
    with closing(sqlite3.connect(copy.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        states = db.execute(
            "SELECT fold, state_json, state_sha256 FROM model_state WHERE plugin=?",
            (name,),
        ).fetchall()
        assert sorted(row[0] for row in states) == ["decision", "search"]
        for fold, text, digest in states:
            assert hashlib.sha256(text.encode()).hexdigest() == digest
            assert json.loads(text)["feature_names"] == research["features"]
            restored = model_from_json(text, registry={name: plugin})
            count, matched = db.execute(
                "SELECT count(*), sum(state_sha256=?) FROM prediction WHERE model=? AND fold=?",
                (digest, name, fold),
            ).fetchone()
            assert count == matched and count > 0
            print(name, fold, count)
PY
```

此步骤核对两折状态都能重载，且每条预测都引用正确的状态。对照预测数值时，另用独立业务测试按每个信号时点重建相同的可见截面，传给 `plugin.predict(restored, rows)`。按 `sid, signal_at` 对齐发布中的 `score` 和 `reason`，包括缺失值的位置。要校验多个模型时，逐一选取对应的注册项。

训练发布的 `n_train` 统计提供给插件的成熟样本数。插件自行过滤缺特征行时，实际参与拟合的行数另计。重载验证只输出计数和结果，保留模型状态于本机。
