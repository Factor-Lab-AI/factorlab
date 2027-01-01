"""Validate both the local wheel and the current run before selecting a demo."""
import json
from pathlib import Path
import shutil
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
        dest.chmod(item.stat().st_mode & 0o777)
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


def build_source_root(tmp_path):
    root = tmp_path / "framework"
    shutil.copytree(ROOT / "demo", root / "demo")
    for name in demo.SKILL_RESOURCES:
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
    for folder in ("factorlab", "frontend/src", "scripts", "skills/factorlab-init/scripts"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    for name in ("pyproject.toml", "uv.lock", "frontend/package.json",
                 "frontend/pnpm-lock.yaml", "frontend/index.html",
                 "frontend/tsconfig.json", "frontend/vite.config.ts"):
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(name)
    return root


def test_demo_files_include_both_executable_entry_scripts(tmp_path):
    source = ROOT / "demo"
    names = {item.name for item in demo.demo_files(source)}
    assert {"start.sh", "update-framework.sh"} <= names
    for name, template in (("start.sh", "start.sh.in"),
                           ("update-framework.sh", "update-framework.sh.in")):
        script = source / name
        assert script.stat().st_mode & 0o777 == 0o755, name
        assert script.read_bytes() == (ROOT / "factorlab/starter" / template).read_bytes(), name
    before = demo.demo_digest(source)
    root = build_source_root(tmp_path)
    before_source = demo.source_digest(root)
    with (root / "demo/update-framework.sh").open("ab") as stream:
        stream.write(b"\n# changed\n")
    assert demo.demo_digest(root / "demo") != before
    assert demo.source_digest(root) != before_source


def demo_files_outcome(source):
    try:
        demo.demo_files(source)
    except SystemExit as exc:
        return str(exc.code)
    return "OK"


def test_demo_files_reject_missing_symlink_nonregular_or_non_executable_scripts(tmp_path):
    outcomes = {}
    for kind in ("missing", "symlink", "directory", "not-executable"):
        target = tmp_path / kind
        shutil.copytree(ROOT / "demo", target)
        script = target / ("start.sh" if kind in ("missing", "symlink") else "update-framework.sh")
        if kind == "missing":
            script.unlink()
        elif kind == "symlink":
            real = target / "real.sh"
            real.write_bytes(script.read_bytes())
            script.unlink()
            script.symlink_to(real.name)
        elif kind == "directory":
            script.unlink()
            script.mkdir()
        else:
            script.chmod(0o644)
        outcomes[kind] = demo_files_outcome(target)
    assert outcomes == {kind: "DEMO_INVALID_SOURCE" for kind in outcomes}


def test_copy_demo_preserves_executable_script_modes(tmp_path):
    source = ROOT / "demo"
    dest = tmp_path / "installed"
    assert hasattr(demo, "copy_demo")
    dest.mkdir()
    demo.copy_demo(source, dest)
    for name in ("start.sh", "update-framework.sh"):
        assert (dest / name).stat().st_mode & 0o777 == 0o755, name
        assert (dest / name).read_bytes() == (source / name).read_bytes(), name
    for item in demo.demo_files(source):
        assert (dest / item.relative_to(source)).read_bytes() == item.read_bytes()
