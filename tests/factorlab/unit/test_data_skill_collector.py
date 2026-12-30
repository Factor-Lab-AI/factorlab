"""Red-first coverage for the project collector Skill content (dev-skill-collector-content).

Only inspects the Skill's own markdown files under ``skills/factorlab-data``; this is a
documentation-content check, not a behavioural test of production code.
"""

from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[3] / "skills/factorlab-data"


def test_skill_documents_collector_workflow_and_protocol():
    skill_text = SKILL_ROOT.joinpath("SKILL.md").read_text(encoding="utf-8")
    assert "采集脚本" in skill_text and "references/collector.md" in skill_text

    reference_text = SKILL_ROOT.joinpath("references/collector.md").read_text(encoding="utf-8")
    required_terms = (
        "source_id",
        "script_sha256",
        "save_collector",
        "collect()",
        "factorlab collect",
        "INVALID_SPEC",
        "INVALID_SCRIPT",
        "SOURCE_CONFLICT",
        "SOURCE_NOT_FOUND",
        "SOURCE_INTEGRITY",
        "COLLECTION_BUSY",
        "COLLECTION_FAILED",
        "INVALID_OUTPUT",
        "INCOMPLETE_OUTPUT",
        "ARTIFACT_INTEGRITY",
    )
    missing = [term for term in required_terms if term not in reference_text]
    assert not missing, f"references/collector.md missing: {missing}"
