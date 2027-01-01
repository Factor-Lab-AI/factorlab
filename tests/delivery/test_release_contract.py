"""Verify the release source, installed server startup and the Skill's first HTTP check."""

from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import tarfile
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, Response
import pytest

from factorlab import __main__ as cli
from factorlab.six import studio

ROOT = Path(__file__).resolve().parents[2]


def script(name):
    location = ROOT / "skills" / "factorlab-init" / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, location)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_source_release_includes_the_locked_rebuild_entry_point(tmp_path):
    subprocess.run(["uv", "build", "--offline", "--sdist", "--out-dir", tmp_path],
                   cwd=ROOT, timeout=60, check=True)
    archive, = tmp_path.glob("*.tar.gz")
    with tarfile.open(archive, "r:gz") as content:
        paths = {name.partition("/")[2] for name in content.getnames()}
    assert {"scripts/build.py", "uv.lock", "frontend/pnpm-lock.yaml",
            "skills/factorlab-init/SKILL.md", "factorlab/starter/requirements.lock.in"} <= paths
    assert {"tools/tdd.py", "docs/qa/tdd-history.json",
            "tests/factorlab/unit/test_tdd_evidence.py"} <= paths
    assert {"demo/factorlab.toml", "demo/pyproject.toml", "demo/requirements.lock",
            "demo/production/prices.py", "demo/factors/drift.py", "demo/models/regression.py",
            "demo/strategies/leaders.py", "demo/configs/research.toml", "demo/configs/replay.toml",
            "demo/tests/test_project.py", "demo/README.md",
            "demo/start.sh", "demo/update-framework.sh"} <= paths
    assert not any(path.startswith(("demo/artifacts/", "demo/.venv/", "demo/.factorlab/",
                                    "demo/.git/", "demo/.env", "demo/var/")) for path in paths)
    assert not any(path.startswith(("var/", ".venv/", ".factorlab/", "artifacts/",
                                    "frontend/node_modules/")) for path in paths)


def site(bundle, assets=True):
    app = FastAPI()
    seen = []

    @app.get("/studio/")
    def home():
        return HTMLResponse(bundle)

    @app.get("/studio/assets/{asset}")
    def asset(asset: str):
        seen.append(asset)
        return Response(content="asset" if assets else None, status_code=200 if assets else 404)

    @app.get("/api/session")
    def session():
        response = JSONResponse({})
        response.set_cookie("local-session", "test")
        return response

    @app.get("/api/studio/options")
    def options():
        return {"run_id": "hello"}

    return app, seen


HTML = ('<script src="/studio/assets/main.js"></script>'
        '<link href="/studio/assets/main.css" rel="stylesheet">')


@pytest.mark.parametrize("bundle", [HTML, '<script src="/studio/assets/main.js"></script>',
                                     '<!-- /studio/assets/ -->'])
def test_missing_or_incomplete_studio_bundle_fails_first_check(bundle, monkeypatch):
    check = script("check_studio")
    app, _ = site(bundle, assets=False)
    monkeypatch.setattr(check, "project_app", lambda root: app)
    with pytest.raises(RuntimeError, match="INVALID_ASSETS"):
        check.check("hello")


def test_first_check_retrieves_both_files_and_binds_run(monkeypatch):
    check = script("check_studio")
    app, seen = site(HTML)
    monkeypatch.setattr(check, "project_app", lambda root: app)
    check.check("hello")
    assert sorted(seen) == ["main.css", "main.js"]
    with pytest.raises(RuntimeError, match="INVALID_PROJECT"):
        check.check("other")


def test_busy_port_reports_stable_error_before_announcing_startup(tmp_path, capsys, monkeypatch):
    (tmp_path / "factorlab.toml").touch()
    app = FastAPI()

    @contextmanager
    def workers(seconds):
        yield

    app.state.studio = SimpleNamespace(workers=workers)
    monkeypatch.setattr(studio, "project_app", lambda root: app)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        try:
            result = cli.main(["studio", "--project", str(tmp_path), "--port", str(taken.getsockname()[1])])
        except SystemExit as exc:
            pytest.fail(f"server escaped CLI error handling with exit {exc.code}")
    captured = capsys.readouterr()
    assert result == 1 and not captured.out
    assert json.loads(captured.err) == {"error": "PORT_UNAVAILABLE"}
