"""Red-first coverage for the third Skill resource (references/collector.md)."""

from pathlib import Path

import pytest

from factorlab.six.authoring import inputs

SOURCE = Path(__file__).resolve().parents[3] / "skills/factorlab-data"
FILES = ("SKILL.md", "references/daily-csv.md", "references/collector.md")


def _installed(tmp_path, monkeypatch):
    fake = tmp_path / "site-packages/factorlab/six/authoring/inputs.py"
    root = tmp_path / "site-packages/factorlab/data_skill"
    for name in FILES:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((SOURCE / name).read_bytes())
    monkeypatch.setattr(inputs, "__file__", str(fake))
    return root


def _load():
    try:
        return inputs.skill()
    except ValueError:
        return None


def test_skill_returns_third_resource_content():
    loaded = _load()
    assert loaded is not None
    collector = (SOURCE / "references/collector.md").read_text(encoding="utf-8")
    assert loaded["collector"] == collector
    assert loaded["collector"].startswith("# 项目采集脚本（collector 协议 v1）")
    assert "无时间列的单表最小样例" in loaded["collector"]
    assert "仅改变标题" in loaded["collector"]
    assert "不访问数据商" in loaded["collector"]
    assert "STRICT" not in loaded["collector"] and "WITHOUT ROWID" not in loaded["collector"]
    assert loaded["instructions"] == (SOURCE / "SKILL.md").read_text(encoding="utf-8")
    assert loaded["fields"] == (SOURCE / "references/daily-csv.md").read_text(encoding="utf-8")


def test_third_resource_tamper_is_detected(tmp_path, monkeypatch):
    root = _installed(tmp_path, monkeypatch)
    loaded = _load()
    assert loaded is not None
    (root / "references/collector.md").write_bytes(b"tampered")
    assert _load() is None
