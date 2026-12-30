"""Contract of the Skill loaded into the actual collector request."""
import json
from pathlib import Path

from factorlab.six.authoring import inputs, planner, sources


def test_per_function_review_is_sent():
    message = "使用 Birch 本地 CSV 生成采集脚本"
    request = sources.intent(message, {})
    payload = dict(message=message, source="auto", mode="new", model=dict(model="unit", effort=""))
    wire = planner._prompt(payload, inputs.skill(), inputs.Files({}, {}, {}, {}), {}, None, request)
    document = json.loads(wire)["skill"]["collector"]
    reference = Path(__file__).resolve().parents[3] / "skills/factorlab-data/references/collector.md"
    missing = [s for s in ("逐函数", "非内建", "同级函数", "各自导入", "传参",
                           "合法合成输入", "静态走读", "修正草稿", "不执行、不联网") if s not in document]
    assert not missing and document == reference.read_text(), missing


def test_scope_help_explains_fix_and_history():
    article = (Path(__file__).resolve().parents[3] / "frontend/src/studio/articles.ts").read_text()
    assert all(s in article for s in (
        "同级函数", "各自导入或传参", "旧脚本", "sibling function", "pass it as an argument", "existing scripts",
    ))
