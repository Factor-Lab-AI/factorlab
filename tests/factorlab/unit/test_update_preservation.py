"""Only the transaction's own files may be replaced or removed."""

import json
import os
from pathlib import Path

import pytest

from factorlab import update_framework as update
from tests.factorlab.unit import update_fixture as fixture


def test_environment_backup_does_not_share_mutable_files(tmp_path):
    source = tmp_path / ".venv"
    source.mkdir()
    file = source / "pyvenv.cfg"
    file.write_text("original")
    backup = tmp_path / "backup"
    update._clone_tree(source, backup)
    file.write_text("changed")
    assert (backup / file.name).read_text() == "original"


def test_backup_changed_during_copy_cannot_be_used_for_switch(tmp_path, monkeypatch):
    root = fixture.make_project(tmp_path)
    wheel = fixture.make_wheel(tmp_path / "candidate", lock_bytes=fixture.FULL_LOCK)
    clone = update._clone_tree

    def changed(source, target):
        clone(source, target)
        (source / "user-data").write_bytes(b"new")

    monkeypatch.setattr(update, "_clone_tree", changed)
    assert fixture.outcome(root, wheel) == {"error": "PROJECT_CHANGED"}
    assert (root / ".venv/user-data").read_bytes() == b"new"
    assert not (root / ".factorlab/upgrade-journal.json").exists()


def test_staging_does_not_scavenge_neighbors(tmp_path):
    local = tmp_path / ".factorlab"
    neighbor = local / ".upgrade-stage-12345678"
    neighbor.mkdir(parents=True)
    paths = [neighbor / "notes", local / ".upgrade-journal-123.tmp"]
    for path in paths:
        path.write_bytes(b"keep")
    assert update._make_stage(tmp_path) != neighbor
    assert [p.exists() and p.read_bytes() for p in paths] == [b"keep"] * 2


def test_unbound_committed_journal_cannot_remove_a_directory(tmp_path):
    local = tmp_path / ".factorlab"
    neighbor = local / ".upgrade-stage-12345678"
    neighbor.mkdir(parents=True)
    sentinel = neighbor / "notes"
    sentinel.write_bytes(b"keep")
    journal = local / "upgrade-journal.json"
    journal.write_text(json.dumps({
        "protocol": "factorlab.upgrade/1", "state": "committed",
        "backup": ".factorlab/backups/20261230T000000Z-deadbeef",
        "stage": ".factorlab/.upgrade-stage-12345678",
    }))
    with pytest.raises(update.UpgradeError, match="UPGRADE_RECOVERY_FAILED"):
        update.upgrade(tmp_path, tmp_path / "unused.whl")
    assert journal.is_file() and sentinel.read_bytes() == b"keep"


def test_same_name_wheel_is_rejected_before_install(tmp_path):
    root = fixture.make_project(tmp_path)
    wheel = fixture.make_wheel(tmp_path / "candidate", lock_bytes=fixture.FULL_LOCK)
    target = root / ".factorlab" / wheel.name
    target.write_bytes(b"existing wheel")
    before = fixture.snapshot(root)
    assert fixture.outcome(root, wheel) == {"error": "WHEEL_EXISTS"}
    assert fixture.snapshot(root) == before


def test_install_failure_does_not_delete_replacement_stage(tmp_path, monkeypatch):
    root = fixture.make_project(tmp_path)
    wheel = fixture.make_wheel(tmp_path / "candidate", lock_bytes=fixture.FULL_LOCK)

    def replace_stage(root, stage, *args):
        stage.rename(tmp_path / "original-stage")
        stage.mkdir()
        (stage / "user-data").write_bytes(b"keep")
        raise OSError("interrupted install")

    monkeypatch.setattr(update, "_install_environment", replace_stage)
    assert fixture.outcome(root, wheel) == {"error": "UPGRADE_FAILED"}
    assert [p.read_bytes() for p in (root / ".factorlab").glob("*/user-data")] == [b"keep"]


def test_upgrade_must_not_invalidate_frozen_demo_receipt(tmp_path):
    store = tmp_path / "var/demo/releases"
    store.mkdir(parents=True)
    root = fixture.make_project(store, name="a" * 64)
    (root / "receipt.json").write_text("{}")
    wheel = fixture.make_wheel(tmp_path / "candidate", lock_bytes=fixture.FULL_LOCK)
    before = fixture.snapshot(root)
    assert fixture.outcome(root, wheel) == {"error": "DEMO_PROTECTED"}
    assert fixture.snapshot(root) == before


def test_interrupted_switch_checks_ownership_before_any_restore(tmp_path, monkeypatch):
    root = fixture.make_project(tmp_path)
    local = root / ".factorlab"
    wheel = fixture.make_wheel(tmp_path / "candidate", lock_bytes=fixture.FULL_LOCK)
    config = root / "pyproject.toml"
    (root / ".venv/notes").write_bytes(b"original")
    real_replace = os.replace

    def interrupt(src, dst):
        real_replace(src, dst)
        if Path(dst) == config:
            raise SystemExit(9)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", interrupt)
        with pytest.raises(SystemExit):
            update.upgrade(root, wheel, offline=True)

    journal = local / "upgrade-journal.json"
    txn = json.loads(journal.read_bytes())
    backup = root / txn["backup"]
    stage = root / txn["stage"]
    active = root / ".venv"

    def refused():
        before = (config.read_bytes(), active.stat().st_ino, journal.read_bytes())
        assert fixture.outcome(root, wheel) == {"error": "UPGRADE_RECOVERY_FAILED"}
        assert before == (config.read_bytes(), active.stat().st_ino, journal.read_bytes())

    for path in (config, backup / "requirements.lock", backup / "venv/notes",
                 backup / "wheel" / txn["old"]["wheel"], backup / "manifest.json"):
        original = path.read_bytes()
        path.write_bytes(b"foreign")
        refused()
        assert path.read_bytes() == b"foreign"
        path.write_bytes(original)

    for path in (active, stage):
        path.rename(tmp_path / "held")
        path.touch()
        refused()
        path.unlink()
        path.mkdir()
        refused()
        path.rmdir()
        (tmp_path / "held").rename(path)
    pipe = backup / "venv/pipe"
    os.mkfifo(pipe)
    refused()
    pipe.unlink()
    journal.write_text(json.dumps(dict(txn, txn_id="0" * 32)))
    refused()
    journal.write_text(json.dumps(txn))
    foreign = local / wheel.name
    foreign.rename(tmp_path / "owned")
    foreign.write_bytes(wheel.read_bytes())
    inode = foreign.stat().st_ino
    user_file = active / "user-data"
    user_file.write_bytes(b"created after the switch")
    user_file.chmod(0o640)
    switched_inode = active.stat().st_ino
    occupied = backup / "switched"
    occupied.mkdir()
    (occupied / "keep").write_bytes(b"prior contents")
    assert fixture.outcome(root, wheel) == {"error": "UPGRADE_RETRY_REQUIRED"}
    assert foreign.stat().st_ino == inode and foreign.read_bytes() == wheel.read_bytes()
    assert (active / "notes").read_bytes() == b"original"
    assert (occupied / "keep").read_bytes() == b"prior contents"
    copies = list(backup.glob("switched-*/.venv/user-data"))
    assert len(copies) == 1
    kept = copies[0]
    assert kept.parent.stat().st_ino == switched_inode
    assert kept.read_bytes() == b"created after the switch"
    assert kept.stat().st_mode & 0o777 == 0o640
