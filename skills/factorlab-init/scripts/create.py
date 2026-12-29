#!/usr/bin/env python3
"""Initialize a business project from a verified, local FactorLab distribution."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

VERSION = "0.1.0"
FILENAME = f"factorlab_framework-{VERSION}-py3-none-any.whl"


class Failure(Exception):
    """Only stable, non-sensitive error codes are reported."""


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(2, '{"error": "INVALID_ARGUMENT"}\n')


def wheel_copy(source: Path, directory: Path) -> tuple[Path, str]:
    if source.name != FILENAME:
        raise Failure("WHEEL_VERSION_MISMATCH")
    try:
        archive = source.read_bytes()
        pin = source.with_suffix(".whl.sha256").read_text(encoding="ascii").split()
    except (OSError, UnicodeError):
        raise Failure("WHEEL_UNVERIFIED") from None
    checksum = hashlib.sha256(archive).hexdigest()
    if pin != [checksum, FILENAME]:
        raise Failure("WHEEL_UNVERIFIED")
    # Reject incomplete archives before a missing module can fall back to site-packages.
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            bundle.getinfo("factorlab/__init__.py")
            bundle.getinfo("factorlab/scaffold.py")
            bundle.getinfo(f"factorlab_framework-{VERSION}.dist-info/METADATA")
            if bundle.testzip() is not None:
                raise Failure("WHEEL_UNVERIFIED")
    except (KeyError, zipfile.BadZipFile):
        raise Failure("WHEEL_UNVERIFIED") from None
    # Import and install the very same verified bytes, even if the build is replaced later.
    wheel = directory / FILENAME
    wheel.write_bytes(archive)
    return wheel, checksum


def prepare(stage: Path, wheel: Path, checksum: str, offline: bool, *,
            runtime_env: dict[str, str] | None = None) -> dict:
    local = stage / ".factorlab"
    local.mkdir()
    package = local / FILENAME
    shutil.copyfile(wheel, package)
    (stage / "framework-wheel.sha256").write_text(f"{checksum}  {FILENAME}\n", encoding="ascii")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GIT_", "UV_", "PIP_"))
           and k not in ("VIRTUAL_ENV", "CONDA_PREFIX")}
    uv = ["uv", "--no-config"] + (["--offline"] if offline else [])

    def call(code: str, *args, timeout: int = 180, runtime: bool = False) -> str:
        process_env = runtime_env if runtime and runtime_env is not None else env
        try:
            return subprocess.run(args, cwd=stage, env=process_env, capture_output=True, text=True,
                                  timeout=timeout, check=True).stdout.strip()
        except (OSError, subprocess.SubprocessError, UnicodeError):
            raise Failure(code) from None

    # Prefer an installed 3.12. Fall back to the invoking Python without downloading runtimes.
    try:
        interpreter = call("NO_PYTHON_312", "uv", "--offline", "--no-config", "python",
                           "find", "--no-project", "--system", "3.12")
    except Failure:
        interpreter = sys.executable
    call("ENVIRONMENT_FAILED", *uv, "venv", "--no-project", "--relocatable", "--python",
         interpreter, ".venv")
    python = stage / ".venv/bin/python"
    install = [*uv, "pip", "install", "--python", str(python), "--no-build"]
    call("INSTALL_FAILED", *install, "--require-hashes", "-r", "requirements.lock", timeout=600)
    call("INSTALL_FAILED", *install, "--no-deps", str(package))
    call("INSTALL_FAILED", *uv, "pip", "check", "--python", str(python))

    def invoke(command: str) -> dict:
        return json.loads(call("FIRST_RUN_FAILED", python, "-I", "-m", "factorlab", command,
                               runtime=True))

    check = invoke("check")
    result = invoke("run")
    if (invoke("verify") != result or result["project_id"] != check["project_id"]
            or result["framework"] != VERSION or result["fills"] <= 0
            or {k.split("/")[0] for k in result["releases"]} !=
            {"dataset", "factor", "model", "strategy", "simulation"}):
        raise Failure("FIRST_RUN_FAILED")
    call("STUDIO_CHECK_FAILED", python, "-I", Path(__file__).resolve().with_name("check_studio.py"),
         result["run_id"], timeout=45, runtime=True)
    return dict(run_id=result["run_id"], project_id=result["project_id"], fills=result["fills"],
                wheel_sha256=checksum, studio="ok")


def bootstrap(args: argparse.Namespace) -> dict:
    with tempfile.TemporaryDirectory(prefix="factorlab-wheel-") as directory:
        wheel, checksum = wheel_copy(args.wheel.expanduser(), Path(directory))
        sys.path.insert(0, str(wheel))
        from factorlab import __version__
        from factorlab.scaffold import ProjectError, create

        if __version__ != VERSION:
            raise Failure("WHEEL_VERSION_MISMATCH")
        try:
            return create(args.target, args.name,
                          prepare=lambda stage: prepare(stage, wheel, checksum, args.offline))
        except ProjectError as exc:
            raise Failure(str(exc)) from None


def main() -> int:
    parser = Parser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--name")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--wheel", type=Path, default=Path(__file__).resolve().parents[3] / "dist" / FILENAME)
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.exit(1, '{"error": "PYTHON_311_REQUIRED"}\n')
    try:
        result = bootstrap(args)
    except Exception as exc:
        code = str(exc) if isinstance(exc, Failure) and re.fullmatch("[A-Z0-9_]+", str(exc)) else "INIT_FAILED"
        print(json.dumps({"error": code}), file=sys.stderr)
        return 1
    print(json.dumps(result, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
