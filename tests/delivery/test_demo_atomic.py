"""A candidate must not mix a previous demo, wheel and new UI assets."""
import hashlib
from pathlib import Path
from types import SimpleNamespace

from scripts import demo
import pytest


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    wheel = "factorlab_framework-0.1.0-py3-none-any.whl"
    project = tmp_path / "site"
    stage = tmp_path / "candidate"
    record = {"wheel": wheel, "release": "f" * 64, "fills": 28,
              "wheel_sha256": hashlib.sha256(b"next").hexdigest()}
    files = ["frontend/dist/index.html", "dist/" + wheel, "dist/" + wheel + ".sha256"]
    for root, data in [(project, b"old"), (stage, b"next")]:
        for path in files:
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(data)
    candidate = stage / "dist" / wheel
    candidate.with_suffix(".whl.sha256").write_text(record["wheel_sha256"] + "  " + wheel + "\n")
    store = project / "var/demo"
    store.mkdir(parents=True)
    pointer = store / "current.json"
    pointer.write_bytes(b"old")
    monkeypatch.setattr(demo, "_release", lambda *_: record)
    monkeypatch.setattr(demo, "source_digest", lambda *_: "input")
    def publish():
        demo.publish(project, stage, candidate, True, "input")
    return SimpleNamespace(root=project, pointer=pointer, store=store, publish=publish,
                           stage=stage, files=files, wheel=candidate)


def test_failed_switch_rolls_back_both_directories_and_keeps_the_pointer(checkout, monkeypatch):
    old_replace = Path.replace
    def interrupted(self, dst):
        if dst == checkout.pointer:
            raise OSError("could not publish pointer")
        return old_replace(self, dst)
    monkeypatch.setattr(Path, "replace", interrupted)
    with pytest.raises(OSError):
        checkout.publish()
    assert all((checkout.root / path).read_bytes() == b"old" for path in checkout.files)
    assert checkout.pointer.read_bytes() == b"old"
    assert not (checkout.store / "pending").exists()


def test_interrupted_swap_is_recovered_before_the_next_build(checkout):
    # Terminate the publisher after swapping the wheel and before exposing the pointer.
    import sys
    import subprocess
    program = """
import hashlib, os, sys
from pathlib import Path
from scripts import demo
root, stage, wheel = map(Path, sys.argv[1:])
demo._release = lambda *_: dict(wheel=wheel.name, fills=28, release="f"*64,
                               wheel_sha256=hashlib.sha256(b"next").hexdigest())
demo.source_digest = lambda *_: 'input'
real = Path.replace
def stop(self, target):
    if target == root / "var/demo/current.json":
        os._exit(73)
    return real(self, target)
Path.replace = stop
demo.publish(root, stage, wheel, True, "input")
"""
    child = subprocess.run([sys.executable, "-B", "-c", program, checkout.root,
                            checkout.stage, checkout.wheel], timeout=10)
    assert child.returncode == 73
    assert (checkout.store / "pending").exists()
    with demo.locked(checkout.root):
        assert not (checkout.store / "pending").exists()
        assert checkout.pointer.read_bytes() == b"old"
        assert all((checkout.root / path).read_bytes() == b"old" for path in checkout.files)
        with pytest.raises(SystemExit, match="DEMO_BUSY"):
            with demo.locked(checkout.root):
                pytest.fail("second publisher entered")


def test_drift_before_publication_is_rejected(checkout):
    checkout.wheel.write_bytes(b"changed")
    code = None
    try:
        checkout.publish()
    except SystemExit as exc:
        code = str(exc)
    assert code == "DEMO_WHEEL_CHANGED"
    assert checkout.pointer.read_bytes() == b"old"
    assert not (checkout.store / "pending").exists()


def test_completed_publication_has_no_pending_journal(checkout):
    checkout.publish()
    assert not (checkout.store / "pending").exists()
    assert checkout.pointer.read_bytes() != b"old"
    assert (checkout.root / checkout.files[0]).read_bytes() == b"next"


def test_changed_sources_cannot_promote_an_already_checked_candidate(checkout, monkeypatch):
    monkeypatch.setattr(demo, "source_digest", lambda *_: "changed")
    with pytest.raises(SystemExit, match="DEMO_INPUT_CHANGED"):
        checkout.publish()
    assert checkout.pointer.read_bytes() == b"old"
    assert all((checkout.root / path).read_bytes() == b"old" for path in checkout.files)


def test_linked_output_in_mid_publication_preserves_every_prior_file(checkout):
    pin = checkout.root / checkout.files[2]
    pin.unlink()
    pin.symlink_to(checkout.pointer)
    with pytest.raises(SystemExit, match="DEMO_UNSAFE_PATH"):
        checkout.publish()
    assert checkout.pointer.read_bytes() == b"old" and pin.is_symlink()
    assert (checkout.root / checkout.files[0]).read_bytes() == b"old"
