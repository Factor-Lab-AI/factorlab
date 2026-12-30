"""Build from a separate copy so release tests never modify the checkout."""
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


def source(path):
    for item in ("factorlab", "frontend", "scripts", "skills/factorlab-init/scripts", "demo",
                 "skills/factorlab-data/SKILL.md", "skills/factorlab-data/references/daily-csv.md",
                 "skills/factorlab-data/references/collector.md",
                 "skills/factorlab-factors/SKILL.md", "skills/factorlab-models/SKILL.md",
                 "skills/factorlab-strategies/SKILL.md", "skills/factorlab-replay/SKILL.md",
                 "pyproject.toml", "uv.lock", ".gitignore", "README.md"):
        src = ROOT / item
        if src.is_file():
            (path / item).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, path / item)
        elif src.is_dir():
            shutil.copytree(src, path / item, ignore=shutil.ignore_patterns(
                "__pycache__", "node_modules", ".vite", "coverage", "dist", ".venv", ".git",
                ".env*", ".factorlab", "framework-wheel.sha256", "artifacts", "var", "data"))


def build(path):
    script = path / "scripts/build.py"
    assert script.is_file(), "release must have a lock-verifying build command"
    return subprocess.run([sys.executable, "-I", str(script), "--offline"], cwd=path.parent,
                          capture_output=True, text=True, timeout=180)


@pytest.fixture(scope="session")
def wheel(tmp_path_factory):
    path = tmp_path_factory.mktemp("release")
    source(path)
    proc = build(path)
    assert proc.returncode == 0, proc.stdout[-1600:] + proc.stderr[-1600:]
    result, = (path / "dist").glob("*.whl")
    return result
