"""Built-in synthetic demo project: source contract, relocation regression and gates."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tomllib

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demo"
CREATE = ROOT / "skills/factorlab-init/scripts/create.py"
PROJECT_ID = "86349894713644709333c95a75762ae2"
OLD_PROJECT_ID = "9e9b5e3d72bd4566870a8c891138895b"
REQUIRED_FILES = {
    ".gitignore",
    "AGENTS.md",
    "README.md",
    "configs/replay.toml",
    "configs/research.toml",
    "factorlab.toml",
    "factors/drift.py",
    "models/regression.py",
    "production/prices.py",
    "pyproject.toml",
    "requirements.lock",
    "strategies/leaders.py",
    "tests/test_project.py",
}
RUNTIME_ENTRIES = (
    ".venv", ".factorlab", "artifacts", "var", "data", "framework-wheel.sha256",
    "dist", "__pycache__",
)
PRIVATE_TOKENS = (
    b"/Users/",
    b"/private/",
    b"PRIVATE_SENTINEL",
    b"orca_session_id",
    b"sp500_daily",
    b"sp500_reports",
    b"sharadar",
    b"quant_dl",
)
PREPARED = {}
STUDIO_SCRIPT = r'''
import http.client
import json
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn

from factorlab.six.studio import project_app

root = Path(sys.argv[1]).resolve()
mode = sys.argv[2]
app = project_app(root)
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(
        uvicorn.Config(app, access_log=False, log_level="error", proxy_headers=False)
    )
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [sock]}, daemon=True
    )
    thread.start()
    host, port = sock.getsockname()
    client = http.client.HTTPConnection(host, port, timeout=10)
    try:
        limit = time.monotonic() + 15
        while not server.started:
            if not thread.is_alive() or time.monotonic() > limit:
                raise SystemExit("START_FAILED")
            time.sleep(0.02)
        base = {"Host": f"127.0.0.1:{port}"}
        client.request("GET", "/api/session", headers=base)
        response = client.getresponse()
        session = json.loads(response.read())
        cookie = response.getheader("Set-Cookie").split(";", 1)[0]

        def get(path):
            client.request("GET", path, headers={**base, "Cookie": cookie})
            response = client.getresponse()
            return response.status, json.loads(response.read())

        def post(path, payload):
            headers = {
                **base,
                "Cookie": cookie,
                "Origin": f"http://127.0.0.1:{port}",
                "X-CSRF-Token": session["csrf_token"],
                "Content-Type": "application/json",
            }
            client.request("POST", path, body=json.dumps(payload), headers=headers)
            response = client.getresponse()
            return response.status, json.loads(response.read())

        if mode == "clean":
            out = {}
            for resource in (
                "profiles", "team", "teams", "templates", "jobs", "books",
                "records", "channels",
            ):
                status, data = get("/api/studio/" + resource)
                assert status == 200, (resource, status, data)
                out[resource] = data
            status, data = get("/api/simulation/status")
            assert status == 200, (status, data)
            out["simulation"] = data
            print(json.dumps(out))
        else:
            commands = [
                (
                    "/api/studio/profiles",
                    {
                        "action": "save",
                        "command_id": "seed-profile-1",
                        "payload": {
                            "name": "seed", "mode": "manual",
                            "provider": "MANUAL", "model": "seed",
                        },
                    },
                ),
                (
                    "/api/studio/team",
                    {
                        "action": "save",
                        "command_id": "seed-team-1",
                        "payload": {
                            "roles": {
                                "lead": "manual", "researcher": "",
                                "engineer": "", "reviewer": "manual", "analyst": "",
                            }
                        },
                    },
                ),
                (
                    "/api/studio/teams",
                    {
                        "action": "save",
                        "command_id": "seed-team-tpl-1",
                        "payload": {
                            "name": "seed-team",
                            "roles": {
                                "lead": "manual", "researcher": "",
                                "engineer": "", "reviewer": "manual", "analyst": "",
                            },
                            "role_limits": {},
                        },
                    },
                ),
            ]
            for path, payload in commands:
                status, data = post(path, payload)
                assert status == 200 and data.get("ok"), (path, status, data)
            out = {}
            for resource in ("profiles", "team", "teams", "records"):
                status, data = get("/api/studio/" + resource)
                assert status == 200, (resource, status, data)
                out[resource] = data
            print(json.dumps(out))
    finally:
        client.close()
        server.should_exit = True
        thread.join(timeout=10)
'''


def _load_create():
    assert CREATE.is_file(), "missing factorlab-init create script"
    spec = importlib.util.spec_from_file_location("_demo_create", CREATE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _source_files(root: Path) -> dict[str, bytes]:
    excluded = {
        ".venv", ".factorlab", "artifacts", "var", "data", "__pycache__",
        ".cache", ".pytest_cache",
    }
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
        and not any(part in excluded for part in path.relative_to(root).parts)
    }


def _isolated_env(base: Path, **extra: str) -> dict[str, str]:
    home = base / "home"
    codex = base / "codex"
    home.mkdir(parents=True, exist_ok=True)
    codex.mkdir(parents=True, exist_ok=True)
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"HOME", "CODEX_HOME", "VIRTUAL_ENV", "CONDA_PREFIX"}
        and not key.startswith(("FACTORLAB_", "PYTHON", "UV_", "PIP_", "GIT_"))
    }
    env.update(
        HOME=str(home), CODEX_HOME=str(codex), PATH="", LANG="C.UTF-8",
        TMPDIR=str(base), **extra,
    )
    return env


def _prepared_demo(wheel: Path, tmp_path_factory):
    key = str(wheel)
    if key not in PREPARED:
        assert DEMO.is_dir(), "demo source project is missing"
        base = tmp_path_factory.mktemp("demo-installed")
        origin = base / "origin"
        shutil.copytree(DEMO, origin)
        wheel_dir = base / "wheel"
        wheel_dir.mkdir()
        create = _load_create()
        copied, checksum = create.wheel_copy(wheel, wheel_dir)
        assert checksum == hashlib.sha256(wheel.read_bytes()).hexdigest()
        result = create.prepare(origin, copied, checksum, offline=True)
        final = base / "releases" / "release-1"
        final.parent.mkdir()
        origin.rename(final)
        assert not origin.exists()
        PREPARED[key] = {
            "origin": origin,
            "stage": final,
            "result": result,
            "checksum": checksum,
            "wheel": wheel,
        }
    return PREPARED[key]


def _link_or_copy(source: str, target: str) -> None:
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _clone_installed(source: Path, target: Path, *, copy_artifacts=False) -> Path:
    ignore = ["__pycache__", ".pytest_cache"]
    if not copy_artifacts:
        ignore.append("artifacts")

    def copy(source_name: str, target_name: str) -> None:
        if copy_artifacts and "artifacts" in Path(source_name).parts:
            shutil.copy2(source_name, target_name)
        else:
            _link_or_copy(source_name, target_name)

    return Path(shutil.copytree(
        source, target, symlinks=True, copy_function=copy,
        ignore=shutil.ignore_patterns(*ignore),
    ))


def _replace(path: Path, data: bytes) -> None:
    path.unlink()
    path.write_bytes(data)


def _run_demo_tests(stage: Path, env: dict[str, str]):
    python = stage / ".venv/bin/python"
    return subprocess.run(
        [str(python), "-I", "-B", "-m", "unittest", "discover", "-s", "tests"],
        cwd=stage, env=env, capture_output=True, text=True, timeout=120,
        check=False,
    )


def _run_studio_script(stage: Path, mode: str, base: Path) -> dict:
    base.mkdir(parents=True, exist_ok=True)
    script = base / f"studio_{mode}.py"
    script.write_text(STUDIO_SCRIPT, encoding="utf-8")
    env = _isolated_env(base / "env")
    python = stage / ".venv/bin/python"
    proc = subprocess.run(
        [str(python), "-I", "-B", str(script), str(stage), mode],
        cwd=stage, env=env, capture_output=True, text=True, timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    return json.loads(proc.stdout)


def test_demo_source_keeps_clean_synthetic_boundary_and_identity():
    assert DEMO.is_dir(), "demo/ is missing"
    assert not DEMO.is_symlink()
    found = {
        path.relative_to(DEMO).as_posix()
        for path in DEMO.rglob("*")
        if path.is_file()
    }
    assert REQUIRED_FILES <= found, REQUIRED_FILES - found
    for path in DEMO.rglob("*"):
        assert not path.is_symlink(), path
        assert ".git" not in path.parts, path
    for forbidden in RUNTIME_ENTRIES:
        assert not (DEMO / forbidden).exists(), forbidden
    for path in DEMO.rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            for token in PRIVATE_TOKENS:
                assert token not in content, (path.relative_to(DEMO).as_posix(), token)
            assert OLD_PROJECT_ID.encode() not in content, path

    config = tomllib.loads((DEMO / "factorlab.toml").read_text(encoding="utf-8"))
    assert config["protocol"] == "factorlab.project/1"
    assert config["name"] == "factorlab-demo"
    assert config["project_id"] == PROJECT_ID
    for group, folder in (
        ("source", "production"),
        ("factors", "factors"),
        ("models", "models"),
        ("strategies", "strategies"),
    ):
        entries = [config[group]] if group == "source" else config[group]
        assert entries
        for entry in entries:
            assert (DEMO / folder / (entry["module"] + ".py")).is_file()
    framework_version = tomllib.loads(
        (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]["version"]
    pyproject = tomllib.loads((DEMO / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["name"] == "factorlab-demo"
    assert pyproject["project"]["dependencies"] == [
        f"factorlab-framework[research,studio]=={framework_version}"
    ]
    lock = (DEMO / "requirements.lock").read_bytes()
    assert lock == (ROOT / "factorlab/starter/requirements.lock.in").read_bytes()
    assert lock and b"--hash=sha256:" in lock


def test_demo_ignore_rules_cover_runtime_and_local_environment(tmp_path):
    assert DEMO.is_dir(), "demo/ is missing"
    repo = tmp_path / "ignore-check"
    repo.mkdir()
    subprocess.run(
        ["git", "init", "-q", "--template="], cwd=repo, check=True,
        capture_output=True, text=True,
    )
    shutil.copyfile(DEMO / ".gitignore", repo / ".gitignore")
    ignored = [
        "framework-wheel.sha256",
        ".venv/bin/python",
        ".factorlab/factorlab_framework-0.1.0-py3-none-any.whl",
        "artifacts/current.json",
        "data/quotes.csv",
        "var/demo/runtime.json",
        ".cache/state",
        "tests/__pycache__/test_project.cpython-312.pyc",
        "state.sqlite3",
        "bars.parquet",
        "weights.pt",
        "model.onnx",
        "copy.whl",
        "run.log",
        ".env.local",
        "private.key",
        ".DS_Store",
    ]
    tracked = [
        "factorlab.toml", "pyproject.toml", "requirements.lock", "README.md",
        "AGENTS.md", ".gitignore", "production/prices.py", "factors/drift.py",
        "models/regression.py", "strategies/leaders.py", "configs/research.toml",
        "configs/replay.toml", "tests/test_project.py",
    ]
    for name in ignored:
        proc = subprocess.run(
            ["git", "check-ignore", "--no-index", "-q", "--", name],
            cwd=repo, capture_output=True, text=True, check=False,
        )
        assert proc.returncode == 0, f"expected ignored: {name}"
    for name in tracked:
        proc = subprocess.run(
            ["git", "check-ignore", "--no-index", "-q", "--", name],
            cwd=repo, capture_output=True, text=True, check=False,
        )
        assert proc.returncode == 1, f"source file unexpectedly ignored: {name}"


def test_demo_documents_describe_verified_workflow_and_migration_boundary():
    assert DEMO.is_dir(), "demo/ is missing"
    readme = (DEMO / "README.md").read_text(encoding="utf-8")
    agents = (DEMO / "AGENTS.md").read_text(encoding="utf-8")
    for name, text in (("README.md", readme), ("AGENTS.md", agents)):
        assert OLD_PROJECT_ID not in text, name
        for token in ("/Users/", "/private/", "/tmp/", "PRIVATE_SENTINEL", "orca_session_id"):
            assert token not in text, (name, token)
        for token in (
            "python3 -I scripts/build.py",
            "--offline",
            "var/demo",
            "python3 -I scripts/demo.py",
            "--port 8131",
            ".venv/bin/python -I -B -m unittest discover -s tests",
            "合成",
            "演示",
            "迁移",
            "真实模型",
        ):
            assert token in text, (name, token)
        assert (
            "嵌套 Git" in text or "不嵌套Git" in text or "无嵌套 Git" in text
        ), name
    assert "factorlab-demo" in readme + agents
    assert "factorlab-init" in readme or "factorlab init" in readme
    assert "factorlab.toml" in agents and "build()" in agents


def test_demo_installs_from_candidate_wheel_and_relocates_outside_source(
    wheel, tmp_path_factory
):
    assert DEMO.is_dir(), "demo source project is missing"
    installed = _prepared_demo(wheel, tmp_path_factory)
    stage = installed["stage"]
    origin = installed["origin"]
    result = installed["result"]
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    assert installed["checksum"] == digest
    assert result["project_id"] == PROJECT_ID
    assert result["fills"] == 28
    assert result["studio"] == "ok"
    assert result["wheel_sha256"] == digest
    assert not origin.exists()
    assert stage.is_dir()
    assert stage.resolve() != DEMO.resolve()
    assert not stage.resolve().is_relative_to(ROOT.resolve())
    assert not any(path.name == ".git" for path in stage.rglob("*"))
    expected_top = {path.name for path in DEMO.iterdir()} | {
        ".venv", ".factorlab", "artifacts", "framework-wheel.sha256",
    }
    assert {path.name for path in stage.iterdir()} == expected_top
    assert not (stage / "factorlab").exists()
    assert not (stage / "frontend").exists()
    for name, content in _source_files(DEMO).items():
        assert (stage / name).read_bytes() == content, name
    marker = (stage / "framework-wheel.sha256").read_text(encoding="ascii").split()
    staged = stage / ".factorlab" / wheel.name
    assert staged.is_file()
    staged_digest = hashlib.sha256(staged.read_bytes()).hexdigest()
    assert marker == [staged_digest, wheel.name] == [installed["checksum"], wheel.name]
    assert staged_digest == digest


def test_demo_runtime_copy_survives_relocation_and_runs_regression(
    wheel, tmp_path_factory, tmp_path
):
    assert DEMO.is_dir(), "demo source project is missing"
    installed = _prepared_demo(wheel, tmp_path_factory)
    stage = installed["stage"]
    result = installed["result"]
    assert not installed["origin"].exists()
    assert stage.is_dir()
    env = _isolated_env(tmp_path)
    proc = _run_demo_tests(stage, env)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    ran = re.search(r"Ran (\d+) tests?", proc.stderr + proc.stdout)
    assert ran and int(ran.group(1)) >= 1
    python = stage / ".venv/bin/python"
    verify = subprocess.run(
        [str(python), "-I", "-B", "-m", "factorlab", "verify"],
        cwd=stage, env=env, capture_output=True, text=True, timeout=60,
        check=False,
    )
    assert verify.returncode == 0, verify.stderr
    summary = json.loads(verify.stdout)
    assert summary["run_id"] == result["run_id"]
    assert summary["fills"] == 28
    for name, content in _source_files(DEMO).items():
        assert (stage / name).read_bytes() == content, name


def test_demo_repeats_without_original_repo_or_user_config(
    wheel, tmp_path_factory, tmp_path
):
    assert DEMO.is_dir(), "demo source project is missing"
    installed = _prepared_demo(wheel, tmp_path_factory)
    stage = installed["stage"]
    result = installed["result"]
    assert not stage.resolve().is_relative_to(ROOT.resolve())
    source_before = _source_files(stage)
    current_before = (stage / "artifacts/current.json").read_bytes()
    env = _isolated_env(
        tmp_path,
        FACTORLAB_ENABLE_MODEL_CALLS="1",
        FACTORLAB_CHANNELS_CATALOG="{not-json",
        FACTORLAB_HTTP_MODELS="{not-json",
        FACTORLAB_LOCAL_BASE_URL="http://198.51.100.1:9/v1",
    )
    for _ in range(2):
        proc = _run_demo_tests(stage, env)
        assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    assert _source_files(stage) == source_before
    assert (stage / "artifacts/current.json").read_bytes() == current_before
    current = json.loads(current_before)
    assert current["run_id"] == result["run_id"]


def test_clean_demo_copy_has_empty_studio_state_and_model_safety_boundary(
    wheel, tmp_path_factory, tmp_path
):
    assert DEMO.is_dir(), "demo source project is missing"
    installed = _prepared_demo(wheel, tmp_path_factory)
    stage = installed["stage"]
    assert not installed["origin"].exists()
    out = _run_studio_script(stage, "clean", tmp_path / "clean")
    for resource in ("profiles", "teams", "templates", "jobs", "books", "records"):
        assert out[resource] == [], resource
    assert out["team"] == {
        "lead": "", "researcher": "", "engineer": "", "reviewer": "", "analyst": "",
    }
    simulation = out["simulation"]
    assert simulation["active"] is True
    assert simulation["state"] == "idle"
    assert simulation["fills"] == []
    assert simulation["positions"] == {}
    channels = out["channels"]
    assert isinstance(channels, list) and channels
    for item in channels:
        assert isinstance(item, dict)
        assert {"provider", "name", "mode", "installed", "auth", "models",
                "revision", "description"} <= set(item)
        assert not {"executable", "args", "spec", "url", "api_key", "path"} & set(item)
        assert item["installed"] is False
        serialized = json.dumps(item)
        assert str(stage) not in serialized
        assert str(tmp_path) not in serialized
        assert "/Users/" not in serialized


def test_demo_regression_passes_with_existing_user_config_and_records(
    wheel, tmp_path_factory, tmp_path
):
    assert DEMO.is_dir(), "demo source project is missing"
    installed = _prepared_demo(wheel, tmp_path_factory)
    clone = _clone_installed(
        installed["stage"], tmp_path / "used", copy_artifacts=True
    )
    seeded = _run_studio_script(clone, "seed", tmp_path / "seed")
    assert seeded["profiles"]
    assert seeded["team"]["lead"] == "manual"
    assert seeded["teams"]
    assert seeded["records"]
    proc = _run_demo_tests(clone, _isolated_env(tmp_path / "used-env"))
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]


def test_demo_tampering_and_failed_regression_fail_nonzero(
    wheel, tmp_path_factory, tmp_path
):
    assert DEMO.is_dir(), "demo source project is missing"
    installed = _prepared_demo(wheel, tmp_path_factory)
    clone = _clone_installed(installed["stage"], tmp_path / "clone")
    python = clone / ".venv/bin/python"
    env = _isolated_env(tmp_path / "env")

    def check():
        return subprocess.run(
            [str(python), "-I", "-B", "-m", "factorlab", "check"],
            cwd=clone, env=env, capture_output=True, text=True, timeout=60,
            check=False,
        )

    good = check()
    assert good.returncode == 0, good.stderr
    assert json.loads(good.stdout)["project_id"] == PROJECT_ID

    wheel_path = clone / ".factorlab" / wheel.name
    wheel_bytes = wheel_path.read_bytes()
    _replace(wheel_path, wheel_bytes + b"tampered")
    corrupted = check()
    assert corrupted.returncode == 1 and corrupted.stdout == ""
    assert json.loads(corrupted.stderr) == {"error": "WHEEL_MISMATCH"}
    _replace(wheel_path, wheel_bytes)
    assert check().returncode == 0

    marker = clone / "framework-wheel.sha256"
    marker_bytes = marker.read_bytes()
    _replace(marker, b"0" * 64 + b"  " + wheel.name.encode() + b"\n")
    mismatch = check()
    assert mismatch.returncode == 1 and mismatch.stdout == ""
    assert json.loads(mismatch.stderr) == {"error": "WHEEL_MISMATCH"}
    _replace(marker, marker_bytes)
    assert check().returncode == 0

    lock = clone / "requirements.lock"
    lock_bytes = lock.read_bytes()
    _replace(lock, b"unlocked\n")
    bad_lock = check()
    assert bad_lock.returncode == 1 and bad_lock.stdout == ""
    assert json.loads(bad_lock.stderr) == {"error": "INVALID_LOCK"}
    _replace(lock, lock_bytes)
    assert check().returncode == 0

    config = clone / "factorlab.toml"
    config_bytes = config.read_bytes()
    mutated = config_bytes.replace(
        b'id = "drift"\nversion = "1.0"', b'id = "drift"\nversion = "9.9"', 1
    )
    assert mutated != config_bytes
    _replace(config, mutated)
    bad_plugin = check()
    assert bad_plugin.returncode == 1 and bad_plugin.stdout == ""
    assert json.loads(bad_plugin.stderr) == {"error": "PLUGIN_MISMATCH"}
    _replace(config, config_bytes)
    assert check().returncode == 0

    prices = clone / "production/prices.py"
    prices_bytes = prices.read_bytes()
    broken = prices_bytes.replace(b'enumerate("ABCD")', b'enumerate("ABC")', 1)
    assert broken != prices_bytes
    _replace(prices, broken)
    failed = _run_demo_tests(clone, env)
    assert failed.returncode == 1, failed.stdout[-2000:] + failed.stderr[-2000:]
    assert "FAILED" in failed.stderr + failed.stdout
    assert not (clone / "factorlab").exists()
