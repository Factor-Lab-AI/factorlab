"""README must document the collector CLI and the collector-capable factorlab-data entry."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_readme_documents_collect_command_and_agent_table():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    daily = text.index("## 日常使用")
    building = text.index("## 构建框架")
    usage = text[daily:building]
    assert ".venv/bin/python -I -m factorlab collect" in usage
    assert "--project" in usage
    agent = text.index("## 用 Agent 接入业务代码")
    verify = text.index("### 验证 Agent 的交付")
    table = text[agent:verify]
    assert "collector" in table.lower() or "采集脚本" in table
    assert "save_collector" in table
