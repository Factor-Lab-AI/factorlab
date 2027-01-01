"""Studio start acquires the shared project lock before the run writer lock."""

from __future__ import annotations

from pathlib import Path

from factorlab.locks import project_lock
from factorlab.scaffold import ProjectError
from factorlab.six import studio


def test_studio_refuses_when_upgrade_lock_is_held(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    report = {}
    with project_lock(root, exclusive=True):
        try:
            studio.project_app(root)
            report["error"] = None
        except ProjectError as exc:
            report["error"] = str(exc)
        report["unchanged"] = list(root.iterdir()) == []
    assert report == {"error": "STUDIO_BUSY", "unchanged": True}
