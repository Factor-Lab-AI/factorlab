"""Boundary checks: imports, route allowlist, read-only behavior and symlink escape."""
from __future__ import annotations

import ast
import json
from pathlib import Path

from starlette.testclient import TestClient

from conftest import StandInController, start_session

from factorlab.io.artifacts import Table, publish

SIX_DIR = Path(__file__).resolve().parents[4] / "factorlab" / "web" / "six"
_ALLOWED_TOP = {
    "__future__", "collections", "contextlib", "copy", "dataclasses", "datetime",
    "hashlib", "hmac", "json", "math", "os", "pathlib", "re", "secrets", "sqlite3",
    "threading", "typing", "urllib", "fastapi", "starlette",
}


def _imports(path: Path) -> list[tuple[str, str | None]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[tuple[str, str | None]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append(("absolute", alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.append(("relative", node.module))
            else:
                found.append(("absolute", node.module))
    return found


def test_six_packages_import_only_stdlib_fastapi_and_shared_io_contract():
    files = sorted(SIX_DIR.glob("*.py"))
    assert {path.name for path in files} >= {
        "__init__.py", "app.py", "artifacts.py", "commands.py", "errors.py",
        "lineage.py", "sessions.py", "status.py", "trace.py",
    }
    for path in files:
        for kind, module in _imports(path):
            assert module, path.name
            if kind == "relative":
                continue
            top = module.split(".", 1)[0]
            if top == "factorlab":
                assert module == "factorlab.io.artifacts", (path.name, module)
            else:
                assert top in _ALLOWED_TOP, (path.name, module)
            assert not module.startswith(("factorlab.web.", "factorlab.storage", "factorlab.simulation",
                                          "factorlab.training", "factorlab.strategy", "factorlab.mining",
                                          "factorlab.factors", "factorlab.evaluation", "factorlab.consumers",
                                          "factorlab.market", "factorlab.jobs", "factorlab.adapters")), (path.name, module)


def test_six_sources_do_not_open_writable_sqlite_or_spawn_processes():
    for path in sorted(SIX_DIR.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if isinstance(node.func.value, ast.Name):
                    assert not (node.func.value.id == "sqlite3" and node.func.attr == "connect"), path.name
                    assert not (node.func.value.id in {"os", "subprocess"} and node.func.attr in {"system", "popen", "run"}), path.name
            if isinstance(node, ast.Name):
                assert node.id not in {"eval", "exec", "compile", "__import__"}, path.name


def test_route_allowlist_contains_only_documented_public_endpoints(release_set):
    from factorlab.web.six import create_app

    app = create_app(release_set["root"], StandInController())
    routes = set()
    for route in app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", "")
        if methods:
            for method in methods:
                if method in {"HEAD", "OPTIONS"}:
                    continue
                routes.add((method, path))
    expected = {
        ("GET", "/"),
        ("GET", "/api/session"),
        ("GET", "/api/workspaces"),
        ("GET", "/api/artifacts"),
        ("GET", "/api/artifacts/detail"),
        ("GET", "/api/artifacts/table"),
        ("GET", "/api/simulation/status"),
        ("GET", "/api/simulation/commands"),
        ("POST", "/api/simulation/commands"),
        ("GET", "/api/trace"),
        ("GET", "/api/trace/fill"),
    }
    assert routes == expected
    assert not any(any(word in path.lower() for word in ("sql", "file", "exec", "shell", "script", "run"))
                   for _, path in routes)


def test_unknown_query_parameters_rejected_on_all_read_endpoints(app_client):
    start_session(app_client)
    for path in (
        "/api/workspaces", "/api/artifacts", "/api/artifacts/detail",
        "/api/artifacts/table", "/api/simulation/status", "/api/simulation/commands",
        "/api/trace", "/api/trace/fill",
    ):
        response = app_client.get(path, params={"sql": "SELECT * FROM bars"})
        assert response.status_code in {404, 422}, (path, response.status_code)
        if response.status_code == 422:
            assert response.json()["code"] == "INVALID_QUERY"
    response = app_client.get("/api/workspaces", params={"path": "/etc/passwd"})
    assert response.status_code == 422 and response.json()["code"] == "INVALID_QUERY"


def test_symlinked_database_file_is_rejected_by_catalog(tmp_path):
    from factorlab.web.six import create_app

    root = tmp_path / "releases"
    release = publish(
        root,
        kind="dataset",
        name="linked_db",
        version="v1",
        tables={"bars": Table(
            columns={"sid": "text"},
            key=("sid",),
            rows=[{"sid": "AAA"}],
        )},
    )
    outside = tmp_path / "outside.sqlite"
    artifact_db = release / "artifact.sqlite"
    artifact_db.rename(outside)
    artifact_db.symlink_to(outside)
    assert artifact_db.is_symlink()
    # A valid release beside it ensures the rest of the catalog still works.
    good = publish(
        root,
        kind="dataset",
        name="good_db",
        version="v1",
        tables={"bars": Table(
            columns={"sid": "text"},
            key=("sid",),
            rows=[{"sid": "BBB"}],
        )},
    )
    app = create_app(root, StandInController())
    with TestClient(app) as client:
        start_session(client)
        response = client.get("/api/workspaces")
        assert response.status_code == 200
        body = response.json()
        by_id = {item["id"]: item for item in body["workspaces"]}
        assert by_id["data"]["names"] == ["good_db"]
        assert any(item["name"] == "linked_db" and item["code"] == "INVALID_RELEASE" for item in body["diagnostics"])
        assert str(tmp_path) not in response.text
        listing = client.get("/api/artifacts", params={"kind": "dataset"}).json()
        assert [item["name"] for item in listing["items"]] == ["good_db"]
        assert good.exists()
        assert json.dumps(body, ensure_ascii=False)
