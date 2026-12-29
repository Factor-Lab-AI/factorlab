"""Synthetic regression for the installed FactorLab demo project.

Run in an isolated runtime copy installed from the verified wheel:
    .venv/bin/python -I -B -m unittest discover -s tests

Only public CLI and same-origin Studio read APIs are used. The checks do not
write business state and do not assume the runtime copy is unused.
"""

from __future__ import annotations

import contextlib
import hashlib
import html.parser
import http.client
import importlib.metadata
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT_ID = "86349894713644709333c95a75762ae2"
PROJECT_NAME = "factorlab-demo"
SIDS = ("A", "B", "C", "D")
RELEASE_KINDS = {"dataset", "factor", "model", "strategy", "simulation"}
EXPECTED_PLUGINS = {
    "source": ["prices"],
    "factors": ["drift"],
    "models": ["trend_score"],
    "strategies": ["leaders"],
}
EXPECTED_CATALOG = (
    ("L2", "drift", "lookback", 5),
    ("L3", "trend_score", "ridge", 0.0),
    ("L4", "leaders", "count", 2),
)
EXPECTED_ROLES = ("lead", "researcher", "engineer", "reviewer", "analyst")


def _source_snapshot(root: Path) -> dict[str, str]:
    excluded = {
        ".venv", ".factorlab", "artifacts", "var", "data", "__pycache__",
        ".cache", ".pytest_cache",
    }
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        parts = path.relative_to(root).parts
        if any(part in excluded for part in parts):
            continue
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return result


class _Assets(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.assets: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        fields = dict(attrs)
        if tag == "script" or (
            tag == "link" and fields.get("rel") == "stylesheet"
        ):
            value = fields.get("src" if tag == "script" else "href")
            if value:
                self.assets.add(value)


class ProjectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = ROOT.resolve()
        cls._temp = tempfile.TemporaryDirectory(prefix="factorlab-demo-test-")
        base = Path(cls._temp.name)
        cls.home = base / "home"
        cls.codex_home = base / "codex"
        cls.home.mkdir()
        cls.codex_home.mkdir()
        cls.env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"HOME", "CODEX_HOME", "VIRTUAL_ENV", "CONDA_PREFIX"}
            and not key.startswith(("FACTORLAB_", "PYTHON", "UV_", "PIP_", "GIT_"))
        }
        cls.env.update(
            HOME=str(cls.home),
            CODEX_HOME=str(cls.codex_home),
            PATH="",
            LANG="C.UTF-8",
            TMPDIR=str(base),
        )
        cls.version = importlib.metadata.version("factorlab-framework")
        cls.source_before = _source_snapshot(cls.root)

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            assert _source_snapshot(cls.root) == cls.source_before, (
                "demo project source changed during regression"
            )
        finally:
            cls._temp.cleanup()

    def cli(self, command: str, *args: str) -> dict:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-m", "factorlab", command, *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertEqual(proc.stderr, "")
        return json.loads(proc.stdout)

    def test_installed_wheel_and_locked_identity(self) -> None:
        import factorlab

        prefix = (self.root / ".venv").resolve()
        self.assertEqual(Path(sys.prefix).resolve(), prefix)
        self.assertGreaterEqual(sys.version_info[:2], (3, 11))
        module = Path(factorlab.__file__).resolve()
        self.assertTrue(
            module.is_relative_to(prefix),
            f"factorlab imported outside the installed copy: {module}",
        )
        distribution = importlib.metadata.distribution("factorlab-framework")
        self.assertEqual(distribution.version, self.version)
        wheel_name = f"factorlab_framework-{self.version}-py3-none-any.whl"
        wheel = self.root / ".factorlab" / wheel_name
        self.assertTrue(wheel.is_file(), f"verified wheel copy missing: {wheel}")
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        pin = (self.root / "framework-wheel.sha256").read_text(encoding="ascii").split()
        self.assertEqual(pin, [digest, wheel_name])
        package = module.parent
        with zipfile.ZipFile(wheel) as archive:
            members = [
                name for name in archive.namelist()
                if name.startswith("factorlab/") and not name.endswith("/")
            ]
            self.assertGreater(len(members), 10)
            for member in members:
                installed = package.joinpath(*member.split("/")[1:])
                self.assertTrue(installed.is_file(), member)
                self.assertEqual(installed.read_bytes(), archive.read(member), member)
        pyproject = tomllib.loads(
            (self.root / "pyproject.toml").read_text(encoding="utf-8")
        )
        self.assertIn(
            f"factorlab-framework[research,studio]=={self.version}",
            pyproject["project"]["dependencies"],
        )
        config = tomllib.loads(
            (self.root / "factorlab.toml").read_text(encoding="utf-8")
        )
        self.assertEqual(config["name"], PROJECT_NAME)
        self.assertEqual(config["project_id"], PROJECT_ID)
        self.assertEqual(config["protocol"], "factorlab.project/1")

    def test_check_run_verify_and_exact_old_run(self) -> None:
        check = self.cli("check")
        self.assertEqual(check["project"], PROJECT_NAME)
        self.assertEqual(check["project_id"], PROJECT_ID)
        self.assertEqual(check["framework"], self.version)
        for key, expected in EXPECTED_PLUGINS.items():
            self.assertEqual(set(check["plugins"][key]), set(expected), key)

        run = self.cli("run")
        self.assertEqual(run["project"], PROJECT_NAME)
        self.assertEqual(run["project_id"], PROJECT_ID)
        self.assertEqual(run["framework"], self.version)
        self.assertEqual(run["fills"], 28)
        for key, expected in EXPECTED_PLUGINS.items():
            self.assertEqual(set(run["plugins"][key]), set(expected), key)
        run_id = run["run_id"]
        self.assertRegex(run_id, r"^[0-9a-f]{64}$")
        self.assertEqual(
            set(run["releases"]),
            {
                "dataset/prices/1.0",
                f"factor/factors/{run_id}",
                f"model/models/{run_id}",
                f"strategy/strategies/{run_id}",
                f"simulation/ledger/{run_id}",
            },
        )
        self.assertEqual(
            {key.split("/")[0] for key in run["releases"]}, RELEASE_KINDS
        )
        for value in run["releases"].values():
            self.assertRegex(value, r"^[0-9a-f]{64}$")

        verify = self.cli("verify")
        verify_named = self.cli("verify", "--run", run_id)
        for other in (verify, verify_named):
            for key in (
                "run_id", "project", "project_id", "framework", "plugins",
                "fills", "releases",
            ):
                self.assertEqual(other[key], run[key], key)

        again = self.cli("run")
        self.assertEqual(again["run_id"], run_id)
        self.assertEqual(again["fills"], 28)
        self.assertEqual(again["releases"], run["releases"])
        self.assertEqual(self.cli("verify")["run_id"], run_id)

        failed = subprocess.run(
            [sys.executable, "-I", "-B", "-m", "factorlab", "verify",
             "--run", "0" * 64],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(failed.stdout, "")
        self.assertEqual(json.loads(failed.stderr), {"error": "RUN_NOT_FOUND"})

    @contextlib.contextmanager
    def studio(self):
        from factorlab.six.studio import project_app
        import uvicorn

        app = project_app(self.root)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            server = uvicorn.Server(
                uvicorn.Config(
                    app, access_log=False, log_level="error", proxy_headers=False
                )
            )
            thread = threading.Thread(
                target=server.run, kwargs={"sockets": [listener]}, daemon=True
            )
            thread.start()
            host, port = listener.getsockname()
            client = http.client.HTTPConnection(host, port, timeout=10)
            try:
                limit = time.monotonic() + 15
                while not server.started:
                    if not thread.is_alive() or time.monotonic() > limit:
                        self.fail("Studio failed to start on temporary loopback port")
                    time.sleep(0.02)

                def request(
                    path: str,
                    cookie: str | None = None,
                    host_header: str | None = None,
                ) -> tuple[int, dict[str, str], bytes]:
                    sent = {"Host": host_header or f"127.0.0.1:{port}"}
                    if cookie:
                        sent["Cookie"] = cookie
                    client.request("GET", path, headers=sent)
                    response = client.getresponse()
                    body = response.read()
                    return (
                        response.status,
                        {k.lower(): v for k, v in response.getheaders()},
                        body,
                    )

                yield request
            finally:
                client.close()
                server.should_exit = True
                thread.join(timeout=10)
                self.assertFalse(thread.is_alive(), "Studio did not stop cleanly")

    def test_studio_public_read_only_api(self) -> None:
        isolated = {
            "HOME": str(self.home),
            "CODEX_HOME": str(self.codex_home),
            "PATH": "",
            "LANG": "C.UTF-8",
            "TMPDIR": str(Path(self._temp.name)),
        }
        with mock.patch.dict(os.environ, isolated, clear=True):
            with self.studio() as get:
                self.assertEqual(get("/studio/", host_header="evil.example")[0], 403)
                status, _, body = get("/studio/")
                self.assertEqual(status, 200)
                assets = _Assets()
                assets.feed(body.decode("utf-8"))
                paths = sorted(
                    path
                    for path in assets.assets
                    if re.fullmatch(
                        r"/studio/assets/[A-Za-z0-9_.-]+\.(?:js|css)", path
                    )
                )
                self.assertEqual(
                    {Path(path).suffix for path in paths}, {".js", ".css"}
                )
                for path in paths:
                    asset_status, _, content = get(path)
                    self.assertEqual(asset_status, 200, path)
                    self.assertTrue(content, path)

                status, _, body = get("/api/session")
                self.assertEqual(status, 200)
                session = json.loads(body)
                self.assertEqual(session["operator"], "local")
                self.assertEqual(session["csrf_header"], "X-CSRF-Token")
                self.assertGreater(session["polling_ms"], 0)
                status, headers, _ = get("/api/session")
                cookie = headers["set-cookie"].split(";", 1)[0]
                self.assertTrue(
                    cookie.startswith(f"fl6_session_{PROJECT_ID}="), cookie
                )
                status, _, body = get("/api/studio/team")
                self.assertEqual(status, 401)
                self.assertEqual(json.loads(body)["code"], "SESSION_REQUIRED")

                def get_json(path: str) -> object:
                    code, _, raw = get(path, cookie=cookie)
                    self.assertEqual(code, 200, (path, raw[:200]))
                    return json.loads(raw)

                run = self.cli("verify")
                run_id = run["run_id"]

                artifacts = get_json("/api/artifacts?page=1&page_size=100")
                self.assertIsInstance(artifacts["items"], list)
                self.assertGreaterEqual(artifacts["total"], 5)
                by_key = {
                    f"{item['kind']}/{item['name']}/{item['version']}": item[
                        "release_sha256"
                    ]
                    for item in artifacts["items"]
                }
                for key, release in run["releases"].items():
                    self.assertEqual(by_key.get(key), release, key)
                self.assertLessEqual(
                    RELEASE_KINDS,
                    {item["kind"] for item in artifacts["items"]},
                )

                sessions = get_json(
                    "/api/artifacts/table?kind=dataset&name=prices&version=1.0"
                    "&table=sessions&page=1&page_size=100"
                )
                self.assertEqual(sessions["total"], 60)
                self.assertEqual(len(sessions["items"]), 60)
                membership = get_json(
                    "/api/artifacts/table?kind=dataset&name=prices&version=1.0"
                    "&table=membership&page=1&page_size=100"
                )
                self.assertEqual(
                    sorted(item["sid"] for item in membership["items"]),
                    list(SIDS),
                )
                bars = get_json(
                    "/api/artifacts/table?kind=dataset&name=prices&version=1.0"
                    "&table=bars&page=1&page_size=1"
                )
                self.assertEqual(bars["total"], 240)
                fills = get_json(
                    "/api/artifacts/table?kind=simulation&name=ledger"
                    f"&version={run_id}&table=fill&page=1&page_size=100"
                )
                self.assertEqual(fills["total"], 28)
                self.assertTrue(
                    {item["sid"] for item in fills["items"]} <= set(SIDS)
                )

                simulation_release = run["releases"][f"simulation/ledger/{run_id}"]
                trace = get_json(f"/api/trace?release_sha256={simulation_release}")
                self.assertEqual(trace["root"], simulation_release)
                self.assertEqual(trace["missing"], [])
                self.assertIsInstance(trace["nodes"], list)
                self.assertIsInstance(trace["edges"], list)
                self.assertTrue(trace["edges"])
                self.assertLessEqual(
                    RELEASE_KINDS, {node["kind"] for node in trace["nodes"]}
                )

                status = get_json("/api/simulation/status")
                self.assertIsInstance(status["active"], bool)
                self.assertIsInstance(status["state"], str)
                self.assertIsInstance(status["positions"], dict)
                self.assertIsInstance(status["fills"], list)
                self.assertIsInstance(status["orders"], list)
                self.assertIsInstance(status["nav_history"], list)
                self.assertIsInstance(status["tasks"], list)

                options = get_json("/api/studio/options")
                self.assertEqual(options["run_id"], run_id)
                self.assertEqual(options["project"], PROJECT_NAME)
                self.assertEqual(options["project_id"], PROJECT_ID)
                for key, expected in EXPECTED_PLUGINS.items():
                    self.assertEqual(
                        set(options["plugins"][key]), set(expected), key
                    )
                catalog = options["catalog"]
                for layer, plugin_id, param, value in EXPECTED_CATALOG:
                    items = catalog[layer]
                    self.assertIsInstance(items, list)
                    item = next(entry for entry in items if entry["id"] == plugin_id)
                    self.assertIsInstance(item["version"], str)
                    self.assertIsInstance(item["params"], dict)
                    self.assertIsInstance(item["choices"], dict)
                    self.assertEqual(item["params"].get(param), value)
                    self.assertIn(value, item["choices"][param])

                plans = get_json("/api/studio/plans")
                self.assertIsInstance(plans, list)
                self.assertTrue(plans)
                plan = plans[0]
                self.assertEqual(plan["symbols"], list(SIDS))
                self.assertEqual(plan["benchmark"], "A")
                self.assertEqual(plan["initial_cash"], 100000.0)
                self.assertEqual(plan["fee_bps"], 3.0)
                self.assertEqual(plan["slippage_bps"], 2.0)
                self.assertEqual(plan["timezone"], "UTC")
                self.assertTrue(plan["strategy"].startswith("strategy/strategies/"))
                self.assertRegex(plan["strategy_sha"], r"^[0-9a-f]{64}$")

                channels = get_json("/api/studio/channels")
                self.assertIsInstance(channels, list)
                for item in channels:
                    self.assertIsInstance(item, dict)
                    self.assertIsInstance(item.get("provider"), str)
                    self.assertIsInstance(item.get("name"), str)
                    self.assertIsInstance(item.get("mode"), str)
                    self.assertIsInstance(item.get("installed"), bool)
                    self.assertIsInstance(item.get("auth"), str)
                    self.assertIsInstance(item.get("revision"), str)
                    self.assertIsInstance(item.get("description"), str)
                    self.assertIsInstance(item.get("models"), list)
                    for model in item["models"]:
                        self.assertIsInstance(model.get("id"), str)
                        self.assertIsInstance(model.get("efforts"), list)

                for resource in (
                    "profiles", "teams", "templates", "jobs", "books", "records",
                ):
                    self.assertIsInstance(
                        get_json(f"/api/studio/{resource}"), list, resource
                    )
                team = get_json("/api/studio/team")
                self.assertIsInstance(team, dict)
                for role in EXPECTED_ROLES:
                    self.assertIn(role, team)
                    self.assertIsInstance(team[role], str)


if __name__ == "__main__":
    unittest.main()
