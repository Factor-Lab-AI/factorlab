"""Rebuild the actual wheel without developer-only paths, caches or credentials."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile

from .conftest import source, build

from factorlab import __version__

def test_versioned_wheel_contains_assets_and_business_blueprint(wheel):
    assert wheel.name == f"factorlab_framework-{__version__}-py3-none-any.whl"
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    assert Path(str(wheel) + ".sha256").read_text().strip() == f"{digest}  {wheel.name}"
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        assert "factorlab/starter/factorlab.toml.in" in names
        assert "factorlab/starter/gitignore.in" in names
        assert "factorlab/web/studio_dist/index.html" in names
        assert "factorlab/web/six/static/app.js" in names
        assert "factorlab/production/examples/daily_composite.toml" in names
        for pattern in [".js", ".css"]:
            assert any(name.startswith("factorlab/web/studio_dist/assets/") and name.endswith(pattern) for name in names)
        for name in names:
            assert name.startswith(("factorlab/", "factorlab_framework-"))
            assert not name.endswith((".map",".pyc",".pem",".key",".sqlite",".parquet",".pth"))
            content = archive.read(name)
            for token in (b"/Users/", b"sp500_daily", b"sp500_reports", b"sharadar",
                          b"quant_dl", b"PRIVATE_SENTINEL", b"orca_session_id"):
                assert token not in content, (name, token)


def test_base_wheel_cli_without_research_or_web_dependencies(wheel, tmp_path):
    env = tmp_path / "clean"
    subprocess.run(["uv", "venv", "--offline", "--python", sys.executable, env], cwd=tmp_path, check=True)
    python = env / "bin/python"
    cli = env / "bin/factorlab"
    subprocess.run(["uv", "pip", "install", "--offline", "--python", python, "--no-deps", wheel],
                   cwd=tmp_path, check=True)
    def invoke(*args):
        return subprocess.run(args, cwd=tmp_path, capture_output=True, text=True)
    base = invoke(python, "-I", "-c", "import factorlab, sys; print(factorlab.__file__); "
                  "assert not {'numpy', 'fastapi', 'pyarrow'} & sys.modules.keys()")
    assert base.returncode == 0 and str(env) in base.stdout
    assert invoke(cli, "--version").stdout == invoke(python, "-I", "-m", "factorlab", "--version").stdout
    assert invoke(cli, "--help").stdout == invoke(python, "-I", "-m", "factorlab", "--help").stdout
    assert invoke(cli, "init", "alpha").returncode == 0
    failure = invoke(cli, "run", "--project", "alpha")
    assert failure.returncode == 1 and json.loads(failure.stderr) == {"error": "DEPENDENCY_MISSING"}


def test_stale_dependency_lock_fails_before_publication(tmp_path):
    source(tmp_path)
    (tmp_path / "factorlab/starter/requirements.lock.in").write_text("unlocked")
    rc = build(tmp_path)
    assert rc.returncode and "LOCK_MISMATCH" in rc.stderr
    assert not list((tmp_path / "dist").glob("*.whl"))


def test_identical_wheel_when_unpacking_below_an_ignored_build_directory(tmp_path, wheel):
    """An ancestor's ignore rules must not change the production Studio assets."""
    (tmp_path / ".gitignore").write_text("*\n")  # uv build output directories
    checkout = tmp_path / "unpacked"
    checkout.mkdir()
    source(checkout)
    proc = build(checkout)
    proc.check_returncode()
    rebuilt = checkout / "dist" / wheel.name
    assert hashlib.sha256(rebuilt.read_bytes()).digest() == hashlib.sha256(wheel.read_bytes()).digest()
