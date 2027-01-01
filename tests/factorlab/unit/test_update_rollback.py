"""Switch failures and termination restore the exact old project state."""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import tomllib

from tests.factorlab.unit import update_fixture as fixture
from factorlab import update_framework


def test_switch_failures_and_termination_roll_back_to_the_exact_old_state(tmp_path, monkeypatch):
    wheel = fixture.make_wheel(tmp_path / "new", "0.2.0", lock_bytes=fixture.FULL_LOCK)
    old_name = "factorlab_framework-0.1.0-py3-none-any.whl"
    new_name = wheel.name
    report = {}

    def fake_install(root, stage, state, candidate, new_pyproject, offline):
        new = stage / "new"
        new.mkdir(mode=0o700)
        marker = f"{candidate.sha256}  {candidate.name}\n".encode("ascii")
        (new / candidate.name).write_bytes(candidate.data)
        (new / "requirements.lock").write_bytes(candidate.lock)
        (new / "framework-wheel.sha256").write_bytes(marker)
        (new / "pyproject.toml").write_bytes(new_pyproject)
        (stage / "venv" / "bin").mkdir(parents=True)
        python = stage / "venv" / "bin" / "python"
        python.write_text("new venv placeholder\n")
        python.chmod(0o755)
        return {"marker": marker, "python": python}

    for label in ("move_old_venv", "move_new_venv", "remove_old_wheel", "install_new_wheel",
                  "replace_marker", "replace_lock", "replace_pyproject", "final_check",
                  "term_install", "term_commit"):
        root = fixture.make_project(tmp_path, name=label)
        before = fixture.snapshot(root)
        project_id = tomllib.loads((root / "factorlab.toml").read_text())["project_id"]
        with monkeypatch.context() as patch:
            def install(root, stage, state, candidate, new_pyproject, offline, label=label):
                if label == "term_install":
                    os.kill(os.getpid(), signal.SIGTERM)
                return fake_install(root, stage, state, candidate, new_pyproject, offline)

            patch.setattr(update_framework, "_install_environment", install)
            real_run = update_framework._run

            def run(args, *, cwd, env, timeout, code, message, out_path, err_path,
                    label=label, project_id=project_id):
                if "check" in args:
                    if label == "final_check":
                        raise update_framework.UpgradeError("CHECK_FAILED", "injected check failure")
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_text(json.dumps(
                        {"framework": "0.2.0", "project_id": project_id}), encoding="utf-8")
                    err_path.write_text("", encoding="utf-8")
                    return
                return real_run(args, cwd=cwd, env=env, timeout=timeout, code=code,
                                message=message, out_path=out_path, err_path=err_path)

            patch.setattr(update_framework, "_run", run)
            real_rename, real_replace, real_unlink = os.rename, os.replace, os.unlink
            real_link = os.link
            fired = {"rename": False, "replace": False, "unlink": False}

            def rename(src, dst, *args, **kwargs):
                if (label == "move_old_venv" and Path(dst).name == "old-venv"
                        and not fired["rename"]):
                    fired["rename"] = True
                    raise OSError("injected rename failure")
                if (label == "move_new_venv" and Path(dst) == root / ".venv"
                        and not fired["rename"]):
                    fired["rename"] = True
                    raise OSError("injected rename failure")
                if label == "term_commit" and Path(dst).name == "old-venv":
                    os.kill(os.getpid(), signal.SIGTERM)
                return real_rename(src, dst, *args, **kwargs)

            def link(src, dst, *args, **kwargs):
                if label == "install_new_wheel" and Path(dst) == root / ".factorlab" / new_name:
                    raise OSError("injected wheel publication failure")
                return real_link(src, dst, *args, **kwargs)

            def replace(src, dst, *args, **kwargs):
                targets = {
                    "replace_marker": root / "framework-wheel.sha256",
                    "replace_lock": root / "requirements.lock",
                    "replace_pyproject": root / "pyproject.toml",
                }
                if (label in targets and Path(dst) == targets[label]
                        and not fired["replace"]):
                    fired["replace"] = True
                    raise OSError("injected replace failure")
                return real_replace(src, dst, *args, **kwargs)

            def unlink(path, *args, **kwargs):
                if (label == "remove_old_wheel" and Path(path) == root / ".factorlab" / old_name
                        and not fired["unlink"]):
                    fired["unlink"] = True
                    raise OSError("injected unlink failure")
                return real_unlink(path, *args, **kwargs)

            patch.setattr(os, "link", link)
            patch.setattr(os, "rename", rename)
            patch.setattr(os, "replace", replace)
            patch.setattr(os, "unlink", unlink)
            try:
                update_framework.upgrade(root, wheel, offline=True)
                error = "unexpected-success"
            except update_framework.UpgradeError as exc:
                error = exc.code
            except Exception as exc:  # noqa: BLE001 - a crash must fail the assertion
                error = type(exc).__name__
        after = fixture.snapshot(root)
        restored = {k: v for k, v in after.items()
                    if not k.startswith(".factorlab/backups")} == before
        backups = list((root / ".factorlab/backups").glob("*")) if (root / ".factorlab/backups").is_dir() else []
        stages = [p.name for p in (root / ".factorlab").iterdir() if p.name.startswith(".upgrade")]
        report[label] = {
            "error": error,
            "restored": restored,
            "backups": len(backups),
            "journal": (root / ".factorlab/upgrade-journal.json").exists(),
            "stages": stages,
        }
    expected_errors = {
        "move_old_venv": "UPGRADE_FAILED",
        "move_new_venv": "UPGRADE_FAILED",
        "remove_old_wheel": "UPGRADE_FAILED",
        "install_new_wheel": "UPGRADE_FAILED",
        "replace_marker": "UPGRADE_FAILED",
        "replace_lock": "UPGRADE_FAILED",
        "replace_pyproject": "UPGRADE_FAILED",
        "final_check": "CHECK_FAILED",
        "term_install": "UPGRADE_INTERRUPTED",
        "term_commit": "UPGRADE_INTERRUPTED",
    }
    assert report == {
        label: {"error": code, "restored": True,
                "backups": 0 if label == "term_install" else 1,
                "journal": False, "stages": []}
        for label, code in expected_errors.items()
    }
