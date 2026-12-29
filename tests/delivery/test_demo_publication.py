"""Exercise the normal entry point with a broken in-tree project, not the starter."""
from .conftest import build, source


def test_broken_demo_never_replaces_a_release(tmp_path):
    source(tmp_path)
    dist = tmp_path / "dist"
    dist.mkdir()
    wheel = dist / "factorlab_framework-0.1.0-py3-none-any.whl"
    pin = wheel.with_suffix(".whl.sha256")
    wheel.write_bytes(b"last verified package")
    pin.write_bytes(b"last verified sha")
    ui = tmp_path / "frontend/dist/index.html"
    ui.parent.mkdir()
    ui.write_bytes(b"last verified index")
    marker = tmp_path / "var/demo/current.json"
    failing = tmp_path / "demo/tests/test_project.py"
    failing.write_text("import unittest\nclass Demo(unittest.TestCase):\n"
                       "    def test_failure(self): self.fail('PRIVATE_DEMO_EXCEPTION')\n")
    original = failing.read_bytes()
    result = build(tmp_path)
    assert result.returncode != 0
    assert "DEMO_TEST_FAILED" in result.stderr
    assert "PRIVATE_DEMO_EXCEPTION" not in result.stdout + result.stderr
    assert wheel.read_bytes() == b"last verified package"
    assert pin.read_bytes() == b"last verified sha"
    assert ui.read_bytes() == b"last verified index"
    assert not marker.exists()
    assert failing.read_bytes() == original
    assert not (tmp_path / "demo/artifacts").exists()
    assert not (tmp_path / "demo/.venv").exists()
