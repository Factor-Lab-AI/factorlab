"""Collector operations acquire the shared project lock before business locks."""

from __future__ import annotations

from factorlab.locks import project_lock
from factorlab.production.collectors import collect_source
from factorlab.production.collectors.schema import CollectorError


def test_collect_refuses_when_upgrade_lock_is_held_without_creating_artifacts(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    report = {}
    with project_lock(root, exclusive=True):
        try:
            collect_source(root, "0" * 64)
            report["error"] = None
        except CollectorError as exc:
            report["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001 - prove the refusal is the public code
            report["error"] = type(exc).__name__
        report["artifacts"] = (root / "artifacts").exists()
    assert report == {"error": "COLLECTION_BUSY", "artifacts": False}
