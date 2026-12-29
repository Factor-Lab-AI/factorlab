#!/usr/bin/env python3
"""Build the locked Vue app, then the self-contained FactorLab wheel."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import tomllib
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "frontend"


def build(offline: bool) -> Path:
    demo = runpy.run_path(str(ROOT / "scripts/demo.py"))
    with demo["locked"](ROOT):
        return _build(offline, demo)


def _build(offline: bool, demo: dict) -> Path:
    inputs = demo["source_digest"](ROOT)
    env = {**os.environ, "CI": "1"}
    if offline:
        env.update(UV_OFFLINE="1", npm_config_offline="true")
    subprocess.run(["uv", "lock", "--check"], cwd=ROOT, env=env, check=True)
    lock = subprocess.check_output(
        ["uv", "export", "--frozen", "--no-dev", "--all-extras", "--no-emit-project",
         "--no-header", "--no-annotate"], cwd=ROOT, env=env,
    )
    if lock != (ROOT / "factorlab/starter/requirements.lock.in").read_bytes():
        raise SystemExit("LOCK_MISMATCH")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    package = json.loads((UI / "package.json").read_text())
    manager = package["packageManager"]
    pnpm = ["pnpm"] if shutil.which("pnpm") else ["npx", "--yes", manager]
    tool_version = subprocess.check_output([*pnpm, "--version"], cwd=UI, env=env, text=True)
    if manager != "pnpm@" + tool_version.strip():
        raise SystemExit("PNPM_VERSION_MISMATCH")
    install = [*pnpm, "install", "--frozen-lockfile"]
    subprocess.run(install + (["--offline"] if offline else []), cwd=UI, env=env, check=True)
    with tempfile.TemporaryDirectory(prefix="factorlab-build-") as tmp:
        stage = Path(tmp).resolve()
        assets = stage / "frontend/dist"
        subprocess.run([*pnpm, "run", "build", "--outDir", assets], cwd=UI, env=env, check=True)
        shutil.copytree(ROOT / "factorlab", stage / "factorlab",
                        ignore=shutil.ignore_patterns("__pycache__", "studio_dist", "*.pyc"))
        for file in ("pyproject.toml", "uv.lock", "README.md", ".gitignore"):
            shutil.copy2(ROOT / file, stage / file)
        for file in demo["SKILL_RESOURCES"]:
            (stage / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / file, stage / file)
        subprocess.run(["uv", "build", "--wheel", "--out-dir", stage / "dist"], cwd=stage,
                       env=env, check=True)
        artifact = stage / "dist" / f"factorlab_framework-{version}-py3-none-any.whl"
        with ZipFile(artifact) as contents:
            marker = f'__version__ = "{version}"'.encode()
            if marker not in contents.read("factorlab/__init__.py"):
                raise SystemExit("PACKAGE_VERSION_MISMATCH")
            contents.getinfo("factorlab/web/studio_dist/index.html")
            contents.getinfo("factorlab/starter/factorlab.toml.in")
            for file, target in demo["SKILL_RESOURCES"].items():
                if contents.read(target) != (ROOT / file).read_bytes():
                    raise SystemExit("STUDIO_SKILL_MISMATCH")
        sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
        sidecar = artifact.with_suffix(".whl.sha256")
        sidecar.write_text(f"{sha}  {artifact.name}\n", encoding="ascii")
        demo["publish"](ROOT, stage, artifact, offline, inputs)
    return ROOT / "dist" / artifact.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="use cached packages only")
    print(build(parser.parse_args().offline))
