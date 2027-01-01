"""run acquires the shared project lock before touching business state."""

from __future__ import annotations

from factorlab.locks import project_lock
from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.scaffold import ProjectError, create


def test_run_refuses_when_upgrade_lock_is_held_without_touching_artifacts(tmp_path):
    root = tmp_path / "project"
    create(root, "lock-sample")
    project = load_project(root)
    with project_lock(root, exclusive=True):
        try:
            execute(project)
            outcome = {"result": "ran"}
        except ProjectError as exc:
            outcome = {"error": str(exc)}
        outcome["artifacts"] = (root / "artifacts").exists()
    assert outcome == {"error": "RUN_BUSY", "artifacts": False}
