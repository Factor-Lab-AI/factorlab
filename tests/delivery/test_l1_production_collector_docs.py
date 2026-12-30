"""docs/l1-production.md must document the arbitrary-source collector protocol v1."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_l1_production_documents_rows_release_semantics():
    text = (ROOT / "docs/l1-production.md").read_text(encoding="utf-8")
    assert "最新已登记" in text
    assert "不回退" in text or "不会自动回退" in text
    assert "损坏" in text
    assert "latest.release_sha256" in text
    assert "必须显式指定" not in text
    assert "显式传 `latest`" not in text
    assert "静默回退" not in text
    assert "查看结果" in text


def test_l1_production_documents_collector_protocol_v1():
    text = (ROOT / "docs/l1-production.md").read_text(encoding="utf-8")
    assert "factorlab.production.save_collector" in text
    assert "production/collectors/<source_id>/collect.py" in text
    assert "collect()" in text
    assert "草稿" in text and "不提交" in text and "脚本代码" in text
    assert ".venv/bin/python -I -m factorlab collect" in text
    assert "--project" in text
    assert "沙箱" in text
    assert "不发布" in text or ("采集" in text and "不改" in text and "current.json" in text)
    assert "INVALID_SPEC" in text
    assert "SOURCE_NOT_FOUND" in text
    assert "SOURCE_INTEGRITY" in text
    assert "COLLECTION_BUSY" in text
    assert "COLLECTION_FAILED" in text
    assert "INVALID_OUTPUT" in text
    assert "INCOMPLETE_OUTPUT" in text
    assert "ARTIFACT_INTEGRITY" in text
    assert "release_sha256" in text and "latest" in text
    assert "退出码" in text or "exit" in text.lower()
    assert "供应商名单" in text


def test_l1_production_documents_three_skill_resources():
    text = (ROOT / "docs/l1-production.md").read_text(encoding="utf-8")
    assert "references/collector.md" in text
    assert "三份 SHA-256" in text
    assert "草稿确认标识" in text and "draft_id" in text and "revision" in text
    assert "不是来源 pin" in text and "script_sha256" in text
    assert "仅新建外部采集脚本。变更既有脚本时另存新来源，原版本不被覆盖。" in text
    assert "`save_collector` 只返回来源 ID，独立 Agent 负责根据该 ID 整理相对路径" in text
    assert "新版本机制另存为新来源" in text and "不能在原页面上原地编辑覆盖" in text
    assert "不访问数据商" in text
    assert "模型不能返回代码" not in text and "由本地代码生成。" not in text
    assert "不会联网。" not in text
    assert "STRICT" not in text and "WITHOUT ROWID" not in text
