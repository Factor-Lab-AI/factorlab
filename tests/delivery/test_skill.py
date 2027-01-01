"""End-to-end business repository creation with a non-editable, hash-checked wheel."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

import pytest
import yaml

from factorlab import __version__

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills/factorlab-init"
CREATE = SKILL / "scripts/create.py"


def command(target, *args, env=None):
    assert CREATE.is_file(), "missing executable skill"
    proc = subprocess.run([sys.executable, "-I", CREATE, target, "--offline", *args],
                          cwd=target.parent, capture_output=True, text=True, env=env, timeout=210)
    assert str(target) not in proc.stdout + proc.stderr
    assert "PRIVATE_SENTINEL" not in proc.stdout + proc.stderr
    if proc.returncode:
        assert not proc.stdout and proc.returncode in (1, 2)
        return json.loads(proc.stderr)
    assert not proc.stderr
    return json.loads(proc.stdout)


def git(root, *args):
    return subprocess.check_output(["git", "--no-optional-locks", "-C", root, *args], text=True)


def snapshot(root):
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file() and ".venv" not in p.parts}


def test_skill_description_and_runner():
    assert CREATE.is_file()
    doc = (SKILL / "SKILL.md").read_text()
    front = yaml.safe_load(doc.split("---")[1])
    assert front["name"] == "factorlab-init" and "FactorLab" in front["description"]
    assert ("scripts/create.py" in doc and "start.sh" in doc and "update-framework.sh" in doc
            and "--port" in doc and "--wheel" in doc
            and "新环境恢复" in doc and "FACTORLAB_ENABLE_MODEL_CALLS" in doc)
    assert "TODO" not in doc and "/Users/" not in doc
    interface = yaml.safe_load((SKILL / "agents/openai.yaml").read_text())["interface"]
    assert "$factorlab-init" in interface["default_prompt"]


@pytest.mark.parametrize("existing", [False, True])
def test_skill_builds_a_new_repository_and_never_overwrites(wheel, tmp_path, existing):
    root = tmp_path / "含 空格的项目"
    if existing:
        root.mkdir()
    args = ["--wheel", str(wheel), "--name", "alpha"]
    result = command(root, *args)
    assert result.get("framework") == __version__, result
    assert result["project"] == "alpha" and result["studio"] == "ok" and result["fills"] > 0
    assert result["wheel_sha256"] == hashlib.sha256(wheel.read_bytes()).hexdigest()
    assert (root / "framework-wheel.sha256").read_text() == Path(str(wheel) + ".sha256").read_text()
    assert not (root / "factorlab").exists() and not (root / "frontend").exists()
    assert {p.name for p in root.iterdir()} >= {
        ".git", ".venv", ".gitignore", ".factorlab", "README.md", "AGENTS.md", "configs", "tests",
        "factorlab.toml", "pyproject.toml", "production", "factors", "models", "strategies",
        "artifacts", "start.sh", "update-framework.sh"}
    for name in ("start.sh", "update-framework.sh"):
        script = root / name
        assert script.is_file() and script.stat().st_mode & 0o777 == 0o755, name
        assert "FACTORLAB_ENABLE_MODEL_CALLS" not in script.read_text(), name
    assert git(root, "remote") == git(root, "ls-files") == ""
    assert git(root, "rev-list", "--all", "--count").strip() == "0"
    status = git(root, "status", "--short", "--untracked-files=all")
    assert "artifacts/" not in status and "?? start.sh" in status.splitlines()
    assert "?? update-framework.sh" in status.splitlines()
    for filename in [".venv/local", ".factorlab/secret", "weights.pt", "book.sqlite-wal", ".env",
                     "artifacts/plan/receipt.json", "data/quotes", "model.joblib", "x.parquet"]:
        assert git(root, "check-ignore", filename).strip() == filename
    for name in ("start.sh", "update-framework.sh"):
        ignored = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "check-ignore", "-q", name])
        assert ignored.returncode == 1, name
    pyproject = tomllib.loads((root / "pyproject.toml").read_text())
    assert pyproject["project"]["dependencies"] == [f"factorlab-framework[research,studio]=={__version__}"]
    def local(*args):
        return subprocess.check_output(args, cwd=root, text=True)
    py = root / ".venv/bin/python"
    cli = root / ".venv/bin/factorlab"
    assert str(root.resolve()) in local(py, "-I", "-c", "import factorlab; print(factorlab.__file__)")
    assert json.loads(local(cli, "verify"))["run_id"] == result["run_id"]
    assert json.loads(local(py, "-I", "-m", "factorlab", "run"))["run_id"] == result["run_id"]
    local(py, "-I", "-m", "unittest", "discover", "-s", "tests")
    script_bytes = {name: (root / name).read_bytes()
                    for name in ("start.sh", "update-framework.sh")}
    before = snapshot(root)
    assert command(root, *args) == {"error": "TARGET_NOT_EMPTY"}
    assert snapshot(root) == before
    assert {name: (root / name).read_bytes() for name in script_bytes} == script_bytes


def test_bad_wheel_and_invalid_arguments_do_not_initialize(wheel, tmp_path):
    target = tmp_path / "repository"
    bad = tmp_path / wheel.name
    bad.write_bytes(b"PRIVATE_SENTINEL")
    assert command(target, "--wheel", bad) == {"error":"WHEEL_UNVERIFIED"}
    shutil.copyfile(str(wheel) + ".sha256", str(bad) + ".sha256")
    assert command(target, "--wheel", bad) == {"error":"WHEEL_UNVERIFIED"}
    assert command(target, "--wheel", wheel, "--extra") == {"error":"INVALID_ARGUMENT"}
    assert not target.exists()


@pytest.mark.parametrize("failure,code", [
    ("git", "GIT_INIT_FAILED"), ("venv", "ENVIRONMENT_FAILED"),
    ("install", "INSTALL_FAILED"), ("verify", "FIRST_RUN_FAILED")])
@pytest.mark.parametrize("existing", [True, False])
def test_failure_rolls_back_only_its_own_stage(wheel, tmp_path, failure, code, existing):
    target = tmp_path / "target"
    if existing:
        target.mkdir()
    sentinel = tmp_path / "outside"
    sentinel.write_text("preserve")
    executable = tmp_path / ("git" if failure == "git" else "uv")
    uv = shutil.which("uv")
    reject = "echo PRIVATE_SENTINEL >&2; exit 42"
    if failure == "git":
        code_body = reject
    elif failure == "verify":
        code_body = f'"{uv}" "$@" || exit $?\ncase " $* " in *" pip install "*) echo "raise RuntimeError(123)" > production/prices.py;; esac'
    else:
        phase = "venv" if failure == "venv" else "pip install"
        code_body = f'case " $* " in *" {phase} "*) {reject};; esac\nexec "{uv}" "$@"'
    executable.write_text("#!/bin/sh\n" + code_body + "\n")
    executable.chmod(0o755)
    before = set(tmp_path.iterdir())
    env = dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"])
    assert command(target, "--wheel", wheel, env=env) == {"error":code}
    assert set(tmp_path.iterdir()) == before
    assert sentinel.read_text() == "preserve"
    assert target.exists() == existing
    if existing:
        assert not list(target.iterdir())
