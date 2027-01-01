"""A verified upgrade replaces only the five managed items and keeps a full backup."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tomllib

import factorlab
from tests.factorlab.unit import update_fixture as fixture
from factorlab import update_framework


def test_upgrade_replaces_only_the_five_managed_items_and_backs_up_the_old_environment(tmp_path):
    root = fixture.make_project(tmp_path)
    old = factorlab.__version__
    old_name = f"factorlab_framework-{old}-py3-none-any.whl"
    old_wheel = (root / ".factorlab" / old_name).read_bytes()
    (root / "production" / "notes.txt").write_text("keep\n", encoding="utf-8")
    (root / "artifacts").mkdir()
    (root / "artifacts" / "current.json").write_text('{"keep": 1}\n', encoding="utf-8")
    (root / "artifacts" / "run.lock").write_bytes(b"")
    old_pyproject = (root / "pyproject.toml").read_bytes()
    old_marker = (root / "framework-wheel.sha256").read_bytes()
    old_lock = (root / "requirements.lock").read_bytes()
    before = fixture.snapshot(root)
    wheel = fixture.make_wheel(tmp_path / "new", "0.2.0", lock_bytes=fixture.FULL_LOCK)
    new_sha = fixture.wheel_sha(wheel)
    new_name = wheel.name
    try:
        result = update_framework.upgrade(root, wheel, offline=True)
    except update_framework.UpgradeError as exc:
        result = None
        error = exc.code
    except Exception as exc:  # noqa: BLE001 - a crash must fail the assertion, not error the test
        result = None
        error = type(exc).__name__
    if result is None:
        report = {"error": error}
    else:
        after = fixture.snapshot(root)
        backup_rel = result["backup"]
        backup = root / backup_rel
        changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
        allowed = (
            ".venv", ".venv/", ".factorlab/backups/", ".factorlab/" + old_name,
            ".factorlab/" + new_name, "pyproject.toml", "requirements.lock",
            "framework-wheel.sha256",
        )
        unexpected = sorted(key for key in changed
                            if not (key == allowed[0] or key.startswith(allowed[1])
                                    or key.startswith(".factorlab/backups")
                                    or key in allowed[3:]))
        manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
        old_doc = tomllib.loads(old_pyproject.decode("utf-8"))
        new_doc = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        check = subprocess.run(
            [str(root / ".venv/bin/python"), "-I", "-B", "-m", "factorlab", "check",
             "--project", str(root)],
            cwd=tmp_path, capture_output=True, text=True, timeout=120,
            env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "LANG": "en_US.UTF-8"},
        )
        report = {
            "result": {key: result[key] for key in ("old_version", "new_version", "wheel",
                                                   "wheel_sha256", "cleanup")},
            "backup_prefix": backup_rel.startswith(".factorlab/backups/") and backup.is_dir(),
            "backup_old": (
                (backup / "wheel" / old_name).read_bytes() == old_wheel
                and (backup / "framework-wheel.sha256").read_bytes() == old_marker
                and (backup / "pyproject.toml").read_bytes() == old_pyproject
                and (backup / "requirements.lock").read_bytes() == old_lock
                and (backup / "venv/bin/python").exists()
            ),
            "manifest": {key: manifest.get(key) for key in (
                "protocol", "old_version", "new_version", "old_wheel", "new_wheel", "state")},
            "unexpected_changes": unexpected,
            "local_entries": sorted(path.name for path in (root / ".factorlab").iterdir()),
            "journal_absent": not (root / ".factorlab/upgrade-journal.json").exists(),
            "pyproject_deps": new_doc["project"]["dependencies"],
            "pyproject_rest_same": {k: v for k, v in old_doc.items() if k != "project"}
            == {k: v for k, v in new_doc.items() if k != "project"}
            and {k: v for k, v in old_doc["project"].items() if k != "dependencies"}
            == {k: v for k, v in new_doc["project"].items() if k != "dependencies"},
            "lock": (root / "requirements.lock").read_bytes() == fixture.FULL_LOCK,
            "marker": (root / "framework-wheel.sha256").read_text(encoding="ascii")
            == f"{new_sha}  {new_name}\n",
            "new_wheel": (root / ".factorlab" / new_name).read_bytes() == wheel.read_bytes(),
            "old_wheel_removed": not (root / ".factorlab" / old_name).exists(),
            "venv": (root / ".venv").is_dir() and not (root / ".venv").is_symlink(),
            "new_check": (check.returncode == 0
                          and json.loads(check.stdout)["framework"] == "0.2.0"),
        }
    assert report == {
        "result": {"old_version": "0.1.0", "new_version": "0.2.0", "wheel": new_name,
                   "wheel_sha256": new_sha, "cleanup": "ok"},
        "backup_prefix": True,
        "backup_old": True,
        "manifest": {"protocol": "factorlab.upgrade/1", "old_version": "0.1.0",
                     "new_version": "0.2.0", "old_wheel": old_name, "new_wheel": new_name,
                     "state": "committed"},
        "unexpected_changes": [],
        "local_entries": ["backups", new_name],
        "journal_absent": True,
        "pyproject_deps": ["factorlab-framework[research,studio]==0.2.0"],
        "pyproject_rest_same": True,
        "lock": True,
        "marker": True,
        "new_wheel": True,
        "old_wheel_removed": True,
        "venv": True,
        "new_check": True,
    }
