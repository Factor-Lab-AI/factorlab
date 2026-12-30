"""Precise controlled error codes and raw content for the bundled Skill resources."""

from pathlib import Path

import pytest

from factorlab.six.authoring import inputs

ROOT = Path(__file__).resolve().parents[3] / "skills/factorlab-data"
FILES = ("SKILL.md", "references/daily-csv.md", "references/collector.md")


def _installed(tmp_path, monkeypatch):
    fake = tmp_path / "site-packages/factorlab/six/authoring/inputs.py"
    root = tmp_path / "site-packages/factorlab/data_skill"
    for name in FILES:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    monkeypatch.setattr(inputs, "__file__", str(fake))
    return root


def test_raw_content_and_precise_error_codes(tmp_path, monkeypatch):
    root = _installed(tmp_path, monkeypatch)
    loaded = inputs.skill()
    assert loaded["instructions"] == (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert loaded["fields"] == (ROOT / "references/daily-csv.md").read_text(encoding="utf-8")
    assert loaded["collector"] == (ROOT / "references/collector.md").read_text(encoding="utf-8")

    (root / "references/collector.md").write_bytes(b"tampered")
    with pytest.raises(ValueError) as error:
        inputs.skill()
    assert str(error.value) == "PRODUCTION_SKILL_UNAVAILABLE"
    (root / "references/collector.md").unlink()
    with pytest.raises(ValueError) as error:
        inputs.skill()
    assert str(error.value) == "PRODUCTION_SKILL_UNAVAILABLE"
