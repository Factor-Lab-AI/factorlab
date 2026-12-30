"""Red-first coverage for the collector flow split in the factorlab-data Skill."""

from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[3] / "skills/factorlab-data"


def test_collector_flow_split():
    """New collection defaults to collector protocol; research ingestion is separate."""
    skill = SKILL_ROOT.joinpath("SKILL.md").read_text(encoding="utf-8")
    assert "## 先分流：新建采集脚本，还是研究接入" in skill
    split = skill.split("## 先分流：新建采集脚本，还是研究接入", 1)[1].split("\n## ", 1)[0]
    assert "先读[项目采集脚本](references/collector.md)" in split
    assert "collector 声明" in split and "save_collector" in split and "待用户确认" in split
    assert "BlueFeed" in split and "CSV" in split
    assert "不要求 csv_daily" in split or "不经过 csv_daily" in split
    assert "无时间列" in split or "time_column" in split
    assert "`[source]`" in split and "DailyData" in split
    assert "仅当用户明确要求研究接入" in split
    lines = skill.splitlines()
    collector_row = next(l for l in lines if l.startswith("| 新建采集脚本"))
    assert "csv_daily" not in collector_row and "[source]" not in collector_row
    assert "DailyData" not in collector_row
    ref = SKILL_ROOT.joinpath("references/collector.md").read_text(encoding="utf-8")
    assert '"time_column": null' in ref or '"time_column":null' in ref
    assert "无时间列" in ref
    assert "Studio AI" in ref and "严格对象" in ref and "不执行" in ref
    assert "独立 Agent" in ref and "本地保存" in ref
    assert "draft_id" in ref and "revision" in ref and "script_sha256" in ref
    assert "仅改变标题" in ref or "只改变标题" in ref
    assert "来源 pin" in ref or "来源的 pin" in ref
    assert "不访问数据商" in ref
    assert "不在生成、保存、查看或刷新时自动联网" in ref
    assert "对话全程不联网" not in ref and "均不联网" not in ref
    assert "模型不能返回代码" not in ref and "本地模板生成" not in ref
    assert "STRICT" not in ref and "WITHOUT ROWID" not in ref
    assert "list` 或 `tuple" in ref or "list`、`tuple" in ref
    assert "32 MiB" in ref and "100 MiB" in ref
    assert "```python" in ref
    assert '"dependencies": []' in ref or '"dependencies":[]' in ref
