"""The framework is installable, lean on import and independent of legacy databases."""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import factorlab
from factorlab.io.artifacts import ArtifactError, Table, describe, publish

ROOT = Path(__file__).resolve().parents[3]


def invoke(*args):
    return subprocess.run([sys.executable, "-B", "-m", "factorlab", *args],
                          cwd=ROOT, capture_output=True, text=True)


def test_distribution_and_help():
    file = ROOT / "pyproject.toml"
    assert file.is_file(), "the framework needs its own distribution"
    metadata = tomllib.loads(file.read_text())["project"]
    assert metadata["name"] == "factorlab-framework"
    assert metadata["version"] == factorlab.__version__
    assert metadata["scripts"]["factorlab"] == "factorlab.__main__:main"
    assert not metadata.get("dependencies")
    assert {"research", "studio"} <= metadata["optional-dependencies"].keys()
    help_text = invoke("--help")
    assert help_text.returncode == 0
    assert all(x in help_text.stdout for x in ("init", "check", "run", "verify", "studio"))
    version = invoke("--version")
    assert version.returncode == 0 and factorlab.__version__ in version.stdout


def test_cli_errors_are_safe(tmp_path):
    invalid = invoke("not-a-command", "DO_NOT_ECHO")
    assert invalid.returncode == 2
    assert json.loads(invalid.stderr) == {"error": "INVALID_ARGUMENT"}
    for cmd in ("run", "check", "verify", "studio"):
        absent = invoke(cmd, "--project", str(tmp_path))
        assert absent.returncode == 1 and not absent.stdout
        assert json.loads(absent.stderr) == {"error": "PROJECT_NOT_FOUND"}
        assert not list(tmp_path.iterdir())


def test_portable_projection(tmp_path):
    path = publish(tmp_path, kind="dataset", name="daily", version="one",
                   tables={"bars": Table({"sid": "text", "v": "int64"}, ["sid"], [{"sid":"X","v":3}])})
    assert callable(getattr(factorlab, "load_panel", None))
    sha = describe(path)["release_sha256"]
    assert factorlab.load_panel(path, columns=["v"], expected_sha=sha) == [{"v":3}]
    with pytest.raises(ArtifactError):
        factorlab.load_panel(path, expected_sha="a" * 64)
    with pytest.raises(AttributeError):
        getattr(factorlab, "no_legacy_session")


def test_top_level_stays_lazy():
    proc = subprocess.run([sys.executable, "-B", "-S", "-c",
        "import factorlab, sys; print(','.join(sorted(sys.modules)))"], capture_output=True,text=True)
    assert proc.returncode == 0
    assert {"factorlab.web","factorlab.jobs","pyarrow","torch","numpy","factorlab.io"}.isdisjoint(
        proc.stdout.strip().split(","))


def test_studio_and_init_help_describe_the_local_launcher_and_explicit_opt_out():
    init = invoke("init", "--help")
    studio = invoke("studio", "--help")
    assert init.returncode == studio.returncode == 0
    assert "start.sh" in init.stdout and ".venv" in init.stdout
    assert "API" in studio.stdout and "Web" in studio.stdout
    assert "FACTORLAB_ENABLE_MODEL_CALLS=0" in studio.stdout
    assert "FACTORLAB_ENABLE_MODEL_CALLS=1" not in studio.stdout
