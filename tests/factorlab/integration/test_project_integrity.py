"""Version binding, target isolation and interruption between directory and index."""
import hashlib
from pathlib import Path
import shutil

import pytest

from factorlab import __version__, runs, workflow
from factorlab.project import load_project
from factorlab.scaffold import ProjectError, create


@pytest.fixture
def local(tmp_path):
    root = tmp_path / "alpha"
    create(root)
    return root


def test_no_initialization_through_a_linked_parent(tmp_path):
    parent = tmp_path / "outside"
    parent.mkdir()
    (parent / "subdir").mkdir()
    alias = tmp_path / "link"
    alias.symlink_to(parent, target_is_directory=True)
    with pytest.raises(ProjectError, match="INVALID_TARGET"):
        create(alias / "subdir" / "new")
    assert not list((parent / "subdir").iterdir())


@pytest.mark.parametrize("pin", ["==9.8.7", ">=0.1", "", "==0.1.0.*"])
def test_framework_version_is_checked_before_plugins(local, pin):
    metadata = local / "pyproject.toml"
    metadata.write_text(metadata.read_text().replace("==" + __version__, pin))
    (local / "factors/drift.py").write_text("raise AssertionError('must not import')")
    with pytest.raises(ProjectError, match="FRAMEWORK_MISMATCH"):
        load_project(local)
    assert not (local / "artifacts").exists()


def test_lock_and_project_metadata_are_inputs(local):
    one = load_project(local)
    assert {"pyproject.toml", "requirements.lock"} <= set(one.files)
    path = local / "pyproject.toml"
    path.write_text(path.read_text() + "\n# dependency metadata changed\n")
    assert load_project(local).project_sha256 != one.project_sha256
    lock = local / "requirements.lock"
    lock.write_bytes(b"")
    with pytest.raises(ProjectError, match="INVALID_LOCK"):
        load_project(local)


def test_stale_distribution_cannot_be_reused(local):
    folder = local / ".factorlab"
    folder.mkdir()
    name = f"factorlab_framework-{__version__}-py3-none-any.whl"
    pin = local / "framework-wheel.sha256"
    pin.write_text("0" * 64 + "  " + name + "\n")
    package = folder / name
    package.write_bytes(b"unverified")
    with pytest.raises(ProjectError, match="WHEEL_MISMATCH"):
        load_project(local)
    pin.write_text(hashlib.sha256(package.read_bytes()).hexdigest() + "  " + name + "\n")
    with pytest.raises(ProjectError, match="WHEEL_MISMATCH"):
        load_project(local)


def test_inconsistent_version_of_a_parsed_document_is_never_bound(local, monkeypatch):
    path = local / "configs/replay.toml"
    before = path.read_bytes()
    after = before.replace(b"fee_bps = 3", b"fee_bps = 7")
    original = Path.read_text

    def read(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if self == path:
            path.write_bytes(after)
        return result

    monkeypatch.setattr(Path, "read_text", read)
    project = load_project(local)
    expected = before if project.replay["fee_bps"] == 3 else after
    assert project.files["configs/replay.toml"] == hashlib.sha256(expected).hexdigest()


def test_no_publish_after_a_plugin_changed_on_disk(local):
    loaded = load_project(local)
    plugin = local / "factors/drift.py"
    plugin.write_bytes(plugin.read_bytes() + b"\n# changed\n")
    with pytest.raises(ProjectError, match="PROJECT_CHANGED"):
        runs.execute(loaded)
    assert not (local / "artifacts/current.json").exists()


def test_drift_during_calculation_preserves_the_old_index(local, monkeypatch):
    first = runs.execute(load_project(local))
    config = local / "configs/replay.toml"
    config.write_bytes(config.read_bytes().replace(b"fee_bps = 3", b"fee_bps = 7"))
    publish = workflow.publish_run

    def change(*args, **kwargs):
        result = publish(*args, **kwargs)
        config.write_bytes(config.read_bytes() + b"\n# while running\n")
        return result

    monkeypatch.setattr(workflow, "publish_run", change)
    with pytest.raises(ProjectError, match="PROJECT_CHANGED"):
        runs.execute(load_project(local))
    assert runs.verify(local).summary == first.summary


@pytest.fixture(scope="module")
def interrupted(tmp_path_factory):
    root = tmp_path_factory.mktemp("retry") / "business"
    create(root)
    first = runs.execute(load_project(root))
    config = root / "configs/replay.toml"
    config.write_bytes(config.read_bytes().replace(b"fee_bps = 3", b"fee_bps = 6"))
    original = runs._write

    def fail_index(path, data):
        if path.name == "current.json":
            raise OSError("IO interruption")
        original(path, data)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(runs, "_write", fail_index)
        with pytest.raises(OSError, match="IO interruption"):
            runs.execute(load_project(root))
    assert runs.verify(root).summary == first.summary
    new, = (x for x in (root / "artifacts/runs").iterdir() if x.name != first.base.name)
    return root, first, new.name


def test_interrupted_index_retry_verifies_completed_work_before_reuse(interrupted, tmp_path, monkeypatch):
    original, first, key = interrupted
    root = tmp_path / "work"
    shutil.copytree(original, root)
    monkeypatch.setattr(workflow, "publish_run", lambda *a, **k: pytest.fail("must not re-evaluate"))
    recovered = runs.execute(load_project(root))
    assert recovered.summary["run_id"] == key
    assert runs.verify(root).summary == recovered.summary
    assert runs.verify(root, first.base.name).summary == first.summary
    assert not list((root / "artifacts").glob(".pending-*"))


def test_recovery_verifies_pending_receipt(interrupted, tmp_path):
    original, first, key = interrupted
    root = tmp_path / "work"
    shutil.copytree(original, root)
    path = root / "artifacts/runs" / key / "receipt.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ProjectError, match="RUN_CORRUPT"):
        runs.execute(load_project(root))
    assert runs.verify(root).summary == first.summary


def test_unindexed_directory_without_intent_is_never_trusted(interrupted, tmp_path):
    original, first, key = interrupted
    root = tmp_path / "work"
    shutil.copytree(original, root)
    for marker in (root / "artifacts").glob(".pending-*"):
        marker.unlink()
    with pytest.raises(ProjectError, match="UNINDEXED_RUN"):
        runs.execute(load_project(root))
    assert runs.verify(root).summary == first.summary
