"""Black box local project creation and preservation of existing files."""

from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

import factorlab


def init(path, *args, env=None):
    return subprocess.run([sys.executable, "-B", "-m", "factorlab", "init", str(path), *args],
                          env=env, text=True, capture_output=True)


def files(root):
    return {p.relative_to(root):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("existing", [True, False])
def test_project_is_owned_by_the_user(tmp_path, existing):
    target = tmp_path / "第一个 研究"
    if existing:
        target.mkdir()
    result = init(target, "--name", "local-alpha")
    assert (target / ".git").is_dir(), "init must create the local Git project"
    assert result.returncode == 0 and not result.stderr
    assert json.loads(result.stdout)["project"] == "local-alpha"
    for folder in ("production", "factors", "models", "strategies", "configs", "tests"):
        assert any((target / folder).iterdir())
    assert all((target / p).is_file() for p in ("AGENTS.md", "README.md", "requirements.lock", "start.sh"))
    launcher = target / "start.sh"
    assert launcher.stat().st_mode & 0o777 == 0o755
    launcher_text = launcher.read_text()
    assert "FACTORLAB_ENABLE_MODEL_CALLS" not in launcher_text
    assert not any(token in launcher_text for token in ("@NAME@", "@VERSION@", "@ID@"))
    cfg = tomllib.loads((target / "factorlab.toml").read_text())
    assert cfg["name"] == "local-alpha" and cfg["protocol"] == "factorlab.project/1"
    deps = tomllib.loads((target / "pyproject.toml").read_text())["project"]["dependencies"]
    assert deps == [f"factorlab-framework[research,studio]=={factorlab.__version__}"]
    assert not (target / "factorlab").exists() and not (target / "frontend").exists()
    assert all("/Users/" not in p.read_text() for p in target.rglob("*")
               if p.is_file() and ".git" not in p.parts)
    def git(*args):
        return subprocess.run(["git", *args], cwd=target, text=True, capture_output=True)
    assert git("rev-parse", "--show-toplevel").stdout.strip() == str(target.resolve())
    assert git("rev-parse", "--verify", "HEAD").returncode != 0
    assert not git("ls-files").stdout and not git("remote").stdout
    assert git("check-ignore", "start.sh").returncode != 0
    assert "?? start.sh" in git("status", "--short", "--untracked-files=all").stdout.splitlines()
    for p in ("artifacts/runs/a/model.bin", ".venv/secret", ".factorlab/x.whl", ".env",
              "config.key","data.sqlite-wal", "fold.parquet", "model.pt","secret.pem"):
        assert git("check-ignore", p).returncode == 0, p
    (target / "factors" / "mine.py").write_text("# important\n")
    before = files(target)
    saved_launcher = launcher.read_bytes()
    saved_mode = launcher.stat().st_mode
    repeated = init(target, "--name", "local-alpha")
    assert repeated.returncode == 1
    assert json.loads(repeated.stderr)["error"] == "TARGET_NOT_EMPTY"
    assert files(target) == before
    assert launcher.read_bytes() == saved_launcher
    assert launcher.stat().st_mode == saved_mode


def test_target_guard_and_failure_rollback(tmp_path):
    target = tmp_path / "business"
    target.mkdir()
    original = target / ".keep"
    original.write_text("private")
    link = tmp_path / "link"
    link.symlink_to(target)
    for path, err in ((target,"TARGET_NOT_EMPTY"),(link,"INVALID_TARGET"),(original,"INVALID_TARGET")):
        proc = init(path)
        assert proc.returncode == 1 and json.loads(proc.stderr)["error"] == err
    assert original.read_text() == "private"
    failed = tmp_path/"failed"
    proc = init(failed, env={**os.environ, "PATH":""})
    assert proc.returncode == 1 and json.loads(proc.stderr)["error"] == "GIT_INIT_FAILED"
    assert not failed.exists()
    assert sorted(tmp_path.iterdir()) == [target,link]
    proc = init(failed, "--name", 'x"\nINJECT')
    assert proc.returncode == 1 and json.loads(proc.stderr) == {"error":"INVALID_PROJECT_NAME"}
    assert not failed.exists()


def test_concurrent_create_one_winner(tmp_path):
    target = tmp_path / "research"
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _:init(target), range(3)))
    assert sorted(p.returncode for p in results) == [0,1,1]
    assert (target/"factorlab.toml").exists()
    assert list(tmp_path.iterdir()) == [target]


def test_renders_both_executable_entry_scripts(tmp_path):
    target = tmp_path / "双脚本 项目"
    result = init(target, "--name", "dual-scripts")
    assert result.returncode == 0 and not result.stderr, result.stderr

    def git(*args):
        return subprocess.run(["git", *args], cwd=target, text=True, capture_output=True)

    status = git("status", "--short", "--untracked-files=all").stdout.splitlines()
    for name in ("start.sh", "update-framework.sh"):
        script = target / name
        assert script.is_file(), name
        assert script.stat().st_mode & 0o777 == 0o755, name
        text = script.read_text(encoding="utf-8")
        assert text.startswith("#!/bin/sh\n"), name
        assert not any(token in text for token in ("@NAME@", "@VERSION@", "@ID@")), name
        assert "FACTORLAB_ENABLE_MODEL_CALLS" not in text, name
        assert git("check-ignore", name).returncode != 0, name
        assert f"?? {name}" in status, name
    template = Path(factorlab.__file__).resolve().parent / "starter/update-framework.sh.in"
    assert (target / "update-framework.sh").read_bytes() == template.read_bytes()
    before = files(target)
    modes = {name: (target / name).stat().st_mode for name in ("start.sh", "update-framework.sh")}
    repeated = init(target, "--name", "dual-scripts")
    assert repeated.returncode == 1
    assert json.loads(repeated.stderr) == {"error": "TARGET_NOT_EMPTY"}
    assert files(target) == before
    assert {name: (target / name).stat().st_mode for name in modes} == modes


def test_init_help_mentions_both_entry_scripts():
    result = subprocess.run([sys.executable, "-B", "-m", "factorlab", "init", "--help"],
                            capture_output=True, text=True)
    assert result.returncode == 0 and "start.sh" in result.stdout and "update-framework.sh" in result.stdout
