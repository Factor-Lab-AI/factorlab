"""Restore acquires the shared project lock before business locks."""

from __future__ import annotations

from factorlab.locks import project_lock
from factorlab.production import restore_source


def test_restore_refuses_when_upgrade_lock_is_held(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    report = {}
    with project_lock(root, exclusive=True):
        try:
            with restore_source.locked(root):
                report["error"] = None
        except Exception as exc:  # noqa: BLE001 - public restore refusal code
            report["error"] = str(exc)
        report["unchanged"] = list(root.iterdir()) == []
    assert report == {"error": "RESTORE_REJECTED", "unchanged": True}
