"""Cross-check bilingual Studio disclosure against the model request boundary."""
from pathlib import Path


def test_planning_scope_is_disclosed():
    root = Path(__file__).resolve().parents[2]
    scope = (root / "frontend/src/production/ProductionPage.vue").read_text()
    article = (root / "frontend/src/studio/articles.ts").read_text()
    missing = [
        phrase for doc, phrases in [
            (scope, ("本地核验的可用操作", "locally verified operations", "原始数据行", "project identifiers")),
            (article, ("本地核验的可用操作", "locally verified operations", "项目相对文件名", "project-relative filename")),
        ] for phrase in phrases if phrase not in doc
    ]
    assert not missing, missing


def test_wrong_edit_recovery_bilingual():
    article = (Path(__file__).resolve().parents[2] / "frontend/src/studio/articles.ts").read_text()
    assert all(phrase in article for phrase in (
        "与本轮明确要求不符", "不会自动重试", "does not match the requested change", "no automatic retry",
    ))
