"""CLI argument configuration, identity validation and ProjectError mapping."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from factorlab import diagnostics
from factorlab.diagnostics import cli
from factorlab.scaffold import ProjectError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="factorlab")
    commands = parser.add_subparsers(dest="command", required=True)
    logs = commands.add_parser("logs", help="query project diagnostics logs")
    cli.configure(logs)
    return parser


def test_configure_adds_arguments_defaults_and_help(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    parser = _parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    logs_parser = sub.choices["logs"]
    options = logs_parser.format_help()
    for flag in ("--project", "--trace-id", "--code", "--level", "--component", "--run-id",
                 "--since", "--limit", "--offset", "--layer", "--status"):
        assert flag in options
    assert "1..200" in options and "read-only" in options.lower()
    args = parser.parse_args(["logs"])
    assert args.command == "logs"
    assert args.project == Path.cwd()
    assert args.trace_id == "" and args.code == "" and args.level == "" and args.component == ""
    assert args.run_id == "" and args.since == "" and args.layer == "" and args.status == ""
    assert str(args.limit) == "50" and str(args.offset) == "0"


def test_execute_matches_query_with_all_filters(root, clock, write_project, monkeypatch):
    write_project(root)
    with diagnostics.bind(root, run_id="a" * 64, trace_id="1" * 32):
        diagnostics.emit("api.request", level="ERROR", code="MODEL_FAILED",
                         component="api", layer="L2", status="failed")
        clock.advance(milliseconds=10)
        diagnostics.emit("api.request", level="INFO", layer="L3", status="success")
    parser = _parser()
    args = parser.parse_args([
        "logs", "--project", str(root), "--level", "ERROR", "--component", "api",
        "--code", "MODEL_FAILED", "--trace-id", "1" * 32, "--run-id", "a" * 64,
        "--since", "24h", "--limit", "10", "--offset", "0", "--layer", "L2",
        "--status", "failed",
    ])
    result = cli.execute(args)
    direct = diagnostics.query(root, level="ERROR", component="api", code="MODEL_FAILED",
                               trace_id="1" * 32, run_id="a" * 64, since="24h",
                               limit=10, offset=0, layer="L2", status="failed")
    assert result == direct
    assert result["result"]["total"] == 1
    assert result["filters"]["limit"] == 10 and result["filters"]["offset"] == 0
    json.dumps(result, ensure_ascii=False)
    # Default invocation works with cwd project root and no filters.
    monkeypatch.chdir(root)
    defaults = _parser().parse_args(["logs"])
    assert defaults.project == root
    assert cli.execute(defaults)["result"]["total"] == 2


def test_execute_validates_project_identity_without_loading_plugins(root, write_project, tmp_path, monkeypatch):
    write_project(root)
    monkeypatch.setattr("factorlab.project.load_project",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("plugins must not load")))
    args = _parser().parse_args(["logs", "--project", str(root)])
    result = cli.execute(args)
    assert result["v"] == 1 and result["result"]["total"] == 0

    missing = tmp_path / "missing"
    missing.mkdir()
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(missing)]))
    assert str(exc.value) == "PROJECT_NOT_FOUND"

    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "factorlab.toml").write_text("not = [valid\n", encoding="utf-8")
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(bad)]))
    assert str(exc.value) == "INVALID_CONFIG"

    protocol = tmp_path / "protocol"
    protocol.mkdir()
    write_project(protocol, protocol="factorlab.project/2")
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(protocol)]))
    assert str(exc.value) == "UNSUPPORTED_PROTOCOL"

    linked = tmp_path / "linked"
    os.symlink(root, linked)
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(linked)]))
    assert str(exc.value) == "UNSAFE_PROJECT_PATH"

    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "factorlab.toml").write_text("not = [valid", encoding="utf-8")
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(broken)]))
    assert str(exc.value) == "INVALID_CONFIG"


def test_execute_maps_filter_path_and_unavailable_errors(root, write_project, monkeypatch):
    write_project(root)
    for argv in (["--level", "DEBUG"], ["--limit", "0"], ["--limit", "201"],
                 ["--offset", "-1"], ["--since", "1m"], ["--trace-id", "XYZ"],
                 ["--layer", "L9"], ["--status", "Bad Status"], ["--code", "bad"]):
        with pytest.raises(ProjectError) as exc:
            cli.execute(_parser().parse_args(["logs", "--project", str(root), *argv]))
        assert str(exc.value) == "LOG_FILTER_INVALID", argv
    # Unsafe symlinked logs directory.
    (root / "artifacts").mkdir()
    outside = root.parent / "outside-logs"
    outside.mkdir()
    os.symlink(outside, root / "artifacts" / "logs")
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(root)]))
    assert str(exc.value) == "LOG_PATH_UNSAFE"
    os.unlink(root / "artifacts" / "logs")
    os.rmdir(outside)
    # Permission errors map to LOG_UNAVAILABLE.
    if os.geteuid() != 0:
        logs = root / "artifacts" / "logs"
        logs.mkdir(mode=0o700)
        os.chmod(logs, 0o000)
        try:
            with pytest.raises(ProjectError) as exc:
                cli.execute(_parser().parse_args(["logs", "--project", str(root)]))
            assert str(exc.value) == "LOG_UNAVAILABLE"
        finally:
            os.chmod(logs, 0o700)
    # Any unexpected failure is converted to a safe ProjectError without leaking text.
    def boom(*args, **kwargs):
        raise RuntimeError("raw secret /private/path")

    monkeypatch.setattr(cli, "query", boom, raising=False)
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(root)]))
    assert str(exc.value) == "LOG_UNAVAILABLE"
    assert "secret" not in str(exc.value) and "private" not in str(exc.value)


def test_execute_is_read_only_and_never_uses_network(root, clock, write_project, monkeypatch):
    write_project(root)
    with diagnostics.bind(root, run_id="a" * 64, trace_id="2" * 32):
        diagnostics.emit("cli.start", operation="generate")
    logs = root / "artifacts" / "logs"
    before = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in logs.iterdir())

    def forbidden(*args, **kwargs):
        raise AssertionError("network forbidden")

    monkeypatch.setattr(socket, "socket", forbidden)
    result = cli.execute(_parser().parse_args(["logs", "--project", str(root), "--limit", "5"]))
    after = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in logs.iterdir())
    assert before == after
    assert result["result"]["total"] == 1
    assert result["result"]["items"][0]["operation"] == "generate"


def test_cli_identity_is_stdlib_only_and_does_not_load_project_or_numpy(root, write_project, tmp_path):
    write_project(root)
    linked_config = tmp_path / "linked-config"
    linked_config.mkdir()
    (linked_config / "factorlab.toml").symlink_to(root / "factorlab.toml")
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(linked_config)]))
    assert str(exc.value) == "UNSAFE_PROJECT_PATH"
    wrong_keys = tmp_path / "wrong-keys"
    wrong_keys.mkdir()
    (wrong_keys / "factorlab.toml").write_text(
        'protocol = "factorlab.project/1"\nname = "demo"\nproject_id = "' + "a" * 32 + '"\n',
        encoding="utf-8")
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(wrong_keys)]))
    assert str(exc.value) == "INVALID_CONFIG"
    script = (
        "import sys\n"
        "BLOCK = {'numpy', 'pandas', 'factorlab.project', 'factorlab.api', 'factorlab.io'}\n"
        "class Block:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name.split('.')[0] in BLOCK or name.startswith('factorlab.project'):\n"
        "            raise RuntimeError('blocked import ' + name)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Block())\n"
        "import argparse\n"
        "from factorlab.diagnostics import cli\n"
        "parser = argparse.ArgumentParser()\n"
        "sub = parser.add_subparsers(dest='command', required=True)\n"
        "logs = sub.add_parser('logs')\n"
        "cli.configure(logs)\n"
        "args = parser.parse_args(['logs', '--project', sys.argv[1]])\n"
        "result = cli.execute(args)\n"
        "assert result['v'] == 1 and result['result']['total'] == 0\n"
        "assert 'factorlab.project' not in sys.modules\n"
        "print('ok')\n"
    )
    env = {**os.environ}
    repo = Path(__file__).resolve().parents[4]
    env["PYTHONPATH"] = str(repo)
    proc = subprocess.run([sys.executable, "-B", "-c", script, str(root)], cwd=repo, env=env,
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert proc.stdout.strip() == "ok"


def test_package_exposes_cli_submodule():
    assert diagnostics.cli is cli
    assert callable(cli.configure) and callable(cli.execute)
