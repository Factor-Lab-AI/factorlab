"""docs/l1-production.md must describe the current rows release_sha256 semantics."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_l1_production_documents_rows_release_reading():
    text = (ROOT / "docs/l1-production.md").read_text(encoding="utf-8")
    assert "最新已登记" in text
    assert "不回退" in text or "不会自动回退" in text
    assert "损坏" in text
    assert "latest.release_sha256" in text
    assert "必须显式指定" not in text
    assert "显式传 `latest`" not in text
    assert "静默回退" not in text
    assert "不会自动回退" in text


def test_l1_production_documents_migration_boundary():
    text = (ROOT / "docs/l1-production.md").read_text(encoding="utf-8")
    section = text.split("## 迁移旧来源", 1)[1].split("\n## ", 1)[0]
    assert "用旧项目的解释器运行" in section
    assert "restore_source.py --prepare" in section
    assert "独立保留" in section and "校验信息" in section
    assert "按提示在本地预览" in section and "显式确认" in section
    assert "[项目升级](projects.md#产物恢复与升级)" in section
    assert "Studio" in section and "转存" in section
    assert "--from-run" not in section and "--confirm" not in section
    assert "不会自动转存" in section and "不会自动执行" in section
    assert "不会自动联网" in section
    assert "skills/factorlab-data/**" in section and "pin" in section
