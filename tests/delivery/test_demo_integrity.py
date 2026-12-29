"""Validate both the local wheel and the current run before selecting a demo."""
import json
from types import SimpleNamespace

import pytest

from scripts import demo
from .conftest import ROOT


@pytest.fixture
def sample(tmp_path, monkeypatch):
    for item in demo.demo_files(ROOT / "demo"):
        dest = tmp_path / item.relative_to(ROOT / "demo")
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(item.read_bytes())
    payload = b"installed wheel"
    install = tmp_path / ".factorlab"
    install.mkdir()
    name = "factorlab_framework-0.1.0-py3-none-any.whl"
    wheel = install / name
    wheel.write_bytes(payload)
    pin = tmp_path / "framework-wheel.sha256"
    pin.write_text(f"{demo._digest(payload)}  {name}\n")
    local = {"project_id": "one", "run_id": "abc", "fills": 28}
    record = dict(local, wheel=name, wheel_sha256=demo._digest(payload),
                  demo_sha256=demo.demo_digest(tmp_path))
    (tmp_path / "receipt.json").write_bytes(demo._encode(record))
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout=json.dumps(local))
    monkeypatch.setattr(demo.subprocess, "run", run)
    return SimpleNamespace(project=tmp_path, record=record, local=local, pin=pin, wheel=wheel, calls=calls)


def test_missing_local_pin_and_package_cannot_fall_back_to_an_unpinned_project(sample):
    sample.pin.unlink()
    sample.wheel.unlink()
    code = None
    try:
        demo._checked_project(sample.project, sample.record)
    except SystemExit as exc:
        code = str(exc)
    assert code == "DEMO_WHEEL_CHANGED"
    assert not sample.calls


def test_local_install_authenticates_before_running_the_cli(sample):
    demo._checked_project(sample.project, sample.record)
    assert list(sample.calls[-1][-2:]) == ["--run", "abc"]
    sample.local.update(fills=29)
    with pytest.raises(SystemExit, match="DEMO_RUN_MISMATCH"):
        demo._checked_project(sample.project, sample.record)
    sample.wheel.write_bytes(b"modified")
    with pytest.raises(SystemExit, match="DEMO_WHEEL_CHANGED"):
        demo._checked_project(sample.project, sample.record)
    (sample.project / "configs/research.toml").write_text("replaced")
    with pytest.raises(SystemExit, match="DEMO_PROJECT_CHANGED"):
        demo._checked_project(sample.project, sample.record)


def test_rejects_missing_or_symlinked_demo_sources(tmp_path):
    with pytest.raises(SystemExit, match="DEMO_INVALID_SOURCE"):
        demo.demo_files(tmp_path)
    for item in demo.demo_files(ROOT / "demo"):
        target = tmp_path / item.relative_to(ROOT / "demo")
        target.parent.mkdir(exist_ok=True)
        target.symlink_to(item)
    with pytest.raises(SystemExit, match="DEMO_INVALID_SOURCE"):
        demo.demo_files(tmp_path)
    with pytest.raises(SystemExit, match="DEMO_UNSAFE_INPUT"):
        demo._tree(tmp_path, [tmp_path / "factorlab.toml"])


def test_real_verification_failure_is_not_a_success(sample, monkeypatch):
    monkeypatch.setattr(demo.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1))
    with pytest.raises(SystemExit, match="DEMO_VERIFY_FAILED"):
        demo._checked_project(sample.project, sample.record)
