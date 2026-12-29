"""The rendered ./start.sh launches the project's own Studio and fails clearly."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import signal
import subprocess
import time

import pytest

from factorlab.scaffold import create

PROBE = """#!/bin/sh
log=${PROBE_LOG:?PROBE_LOG is required}
mode=studio
for arg in "$@"; do
    if [ "$arg" = "-c" ]; then
        mode=import
    fi
done
{
    printf 'MODE=%s\\n' "$mode"
    printf 'PID=%s\\n' "$$"
    printf 'CWD=%s\\n' "$(pwd)"
    if [ "${FACTORLAB_ENABLE_MODEL_CALLS+x}" = x ]; then
        printf 'MODEL_SET=1\\n'
        printf 'MODEL_VALUE=%s\\n' "$FACTORLAB_ENABLE_MODEL_CALLS"
    else
        printf 'MODEL_SET=0\\n'
    fi
    if [ "${FACTORLAB_DEMO_AGENT_DIRS+x}" = x ]; then
        printf 'DEMO_SET=1\\n'
        printf 'DEMO_VALUE=%s\\n' "$FACTORLAB_DEMO_AGENT_DIRS"
    else
        printf 'DEMO_SET=0\\n'
    fi
    printf 'ARGC=%s\\n' "$#"
    index=0
    for arg in "$@"; do
        index=$((index + 1))
        printf 'ARG%s=%s\\n' "$index" "$arg"
    done
    printf 'END\\n'
} >> "$log"
if [ "$mode" = import ]; then
    if [ "${PROBE_FAIL_IMPORT:-0}" = 1 ]; then
        printf 'simulated import failure\\n' >&2
        exit 1
    fi
    exit 0
fi
if [ -n "${PROBE_HOLD:-}" ]; then
    trap 'printf "TERM\\n" > "$PROBE_TERM_MARK"; exit 143' TERM
    trap 'printf "INT\\n" > "$PROBE_TERM_MARK"; exit 130' INT
    printf 'READY\\n' > "$PROBE_READY"
    while :; do
        sleep 0.05
    done
fi
exit "${PROBE_EXIT:-0}"
"""


def make_project(tmp_path: Path, *, probe: bool = True) -> tuple[Path, Path]:
    root = tmp_path / "含 空格 项目"
    create(root, "sample")
    launcher = root / "start.sh"
    assert launcher.is_file(), "scaffold.create must render start.sh"
    assert launcher.stat().st_mode & 0o777 == 0o755
    log = tmp_path / "probe.log"
    if probe:
        python = root / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text(PROBE)
        python.chmod(0o755)
    return root, log


def case_project(tmp_path: Path, *, probe: bool = True) -> tuple[Path, Path, Path]:
    case = tmp_path / "case"
    case.mkdir()
    root, log = make_project(case, probe=probe)
    return case, root, log


def probe_env(log: Path, **extra: str) -> dict[str, str]:
    cleaned = (
        "FACTORLAB_ENABLE_MODEL_CALLS", "FACTORLAB_DEMO_AGENT_DIRS",
        "PROBE_LOG", "PROBE_FAIL_IMPORT", "PROBE_EXIT", "PROBE_HOLD",
        "PROBE_READY", "PROBE_TERM_MARK",
    )
    env = {key: value for key, value in os.environ.items() if key not in cleaned}
    env["PROBE_LOG"] = str(log)
    env.update(extra)
    return env


def launch(script: str | Path, *args: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run([os.fspath(script), *args], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=10)


def probe_records(log: Path) -> list[dict[str, str]]:
    if not log.exists():
        return []
    records = []
    for block in log.read_text().split("END\n"):
        if not block.strip():
            continue
        record = {}
        for line in block.strip("\n").splitlines():
            key, _, value = line.partition("=")
            record[key] = value
        records.append(record)
    return records


def argv(record: dict[str, str]) -> list[str]:
    return [record[f"ARG{i}"] for i in range(1, int(record["ARGC"]) + 1)]


def studio_record(log: Path) -> dict[str, str]:
    records = probe_records(log)
    studio = [record for record in records if record["MODE"] == "studio"]
    assert len(studio) == 1, records
    return studio[0]


def tree(root: Path) -> dict[str, tuple[str, int, str | None]]:
    result = {}
    for path in sorted(root.rglob("*")):
        relative = str(path.relative_to(root))
        if path.is_symlink():
            result[relative] = ("link", 0, os.readlink(path))
        elif path.is_dir():
            result[relative] = ("dir", path.stat().st_mode & 0o7777, None)
        else:
            result[relative] = ("file", path.stat().st_mode & 0o7777,
                                hashlib.sha256(path.read_bytes()).hexdigest())
    return result


@pytest.mark.parametrize("args, extra", [
    ((), []),
    (("--port", "8140"), ["--port", "8140"]),
    (("--port=8141",), ["--port", "8141"]),
    (("--port", "1"), ["--port", "1"]),
    (("--port=65535",), ["--port", "65535"]),
])
def test_default_and_port_arguments(tmp_path, args, extra):
    case, root, log = case_project(tmp_path)
    result = launch(root / "start.sh", *args, cwd=case, env=probe_env(log))
    assert result.returncode == 0, result.stderr
    assert result.stdout == "" and result.stderr == ""
    records = probe_records(log)
    assert [record["MODE"] for record in records] == ["import", "studio"]
    record = records[1]
    assert argv(record) == ["-I", "-m", "factorlab", "studio", "--project",
                            str(root.resolve()), *extra]
    assert record["CWD"] == str(case.resolve())


def test_absolute_relative_and_relocated_paths_from_other_cwd(tmp_path):
    case, root, log = case_project(tmp_path)
    other = case / "其它 目录"
    other.mkdir()
    absolute = launch(root / "start.sh", "--port=8142", cwd=other, env=probe_env(log))
    assert absolute.returncode == 0, absolute.stderr
    assert argv(studio_record(log)) == [
        "-I", "-m", "factorlab", "studio", "--project", str(root.resolve()), "--port", "8142"]
    assert studio_record(log)["CWD"] == str(other.resolve())

    relative_log = case / "relative.log"
    relative_script = os.path.relpath(root / "start.sh", other)
    relative = launch(relative_script, "--port", "8143", cwd=other, env=probe_env(relative_log))
    assert relative.returncode == 0, relative.stderr
    assert argv(studio_record(relative_log)) == [
        "-I", "-m", "factorlab", "studio", "--project", str(root.resolve()), "--port", "8143"]

    moved = case / "搬移 后 目录"
    root.rename(moved)
    moved_log = case / "moved.log"
    relocated = launch(moved / "start.sh", cwd=other, env=probe_env(moved_log))
    assert relocated.returncode == 0, relocated.stderr
    assert argv(studio_record(moved_log)) == [
        "-I", "-m", "factorlab", "studio", "--project", str(moved.resolve())]


def test_symlinked_launcher_resolves_project_root(tmp_path):
    case, root, log = case_project(tmp_path)
    alias = case / "入口 链接.sh"
    alias.symlink_to(os.path.join("..", case.name, root.name, "start.sh"))
    result = launch(alias, cwd=case, env=probe_env(log))
    assert result.returncode == 0, result.stderr
    assert argv(studio_record(log)) == [
        "-I", "-m", "factorlab", "studio", "--project", str(root.resolve())]


@pytest.mark.parametrize("args", [
    ("--project", "/elsewhere"),
    ("--project=/elsewhere",),
    ("--proj", "/elsewhere"),
    ("--project",),
    ("--seconds", "1"),
    ("--seconds",),
    ("--help",),
    ("-h",),
    ("--",),
    ("positional",),
    ("--port", "8140", "--project", "/elsewhere"),
    ("--port=8140", "--seconds", "1"),
    ("--port", "8140", "extra"),
])
def test_rejects_project_override_unknown_and_positional_arguments(tmp_path, args):
    case, root, log = case_project(tmp_path)
    result = launch(root / "start.sh", *args, cwd=case, env=probe_env(log))
    assert result.returncode != 0
    assert "错误" in result.stderr
    assert "用法" in result.stderr
    assert result.stdout == ""
    assert not log.exists()


@pytest.mark.parametrize("args", [
    ("--port", "0"),
    ("--port", "65536"),
    ("--port", "abc"),
    ("--port", "-1"),
    ("--port", ""),
    ("--port=",),
    ("--port",),
    ("--port=0",),
    ("--port=65536",),
    ("--port=abc",),
    ("--port=-1",),
    ("--port=1.5",),
    ("--port=+1",),
    ("--port=999999999999999999999999999999",),
    ("--port", "0x10"),
    ("--port", "8131", "--port", "8132"),
])
def test_rejects_invalid_ports_without_starting(tmp_path, args):
    case, root, log = case_project(tmp_path)
    result = launch(root / "start.sh", *args, cwd=case, env=probe_env(log))
    assert result.returncode != 0
    assert "错误" in result.stderr and "端口" in result.stderr
    assert result.stdout == ""
    assert not log.exists()


@pytest.mark.parametrize("extra, model_set, model_value, demo_set, demo_value", [
    ({}, "0", None, "0", None),
    ({"FACTORLAB_ENABLE_MODEL_CALLS": "0"}, "1", "0", "0", None),
    ({"FACTORLAB_ENABLE_MODEL_CALLS": "1"}, "1", "1", "0", None),
    ({"FACTORLAB_ENABLE_MODEL_CALLS": "banana"}, "1", "banana", "0", None),
    ({"FACTORLAB_DEMO_AGENT_DIRS": '["/synthetic/demo"]'}, "0", None, "1",
     '["/synthetic/demo"]'),
    ({"FACTORLAB_DEMO_AGENT_DIRS": '["含 空格 路径"]', "FACTORLAB_ENABLE_MODEL_CALLS": "1"},
     "1", "1", "1", '["含 空格 路径"]'),
])
def test_environment_is_passed_through_unchanged(tmp_path, extra, model_set, model_value,
                                                 demo_set, demo_value):
    case, root, log = case_project(tmp_path)
    result = launch(root / "start.sh", cwd=case, env=probe_env(log, **extra))
    assert result.returncode == 0, result.stderr
    record = studio_record(log)
    assert record["MODEL_SET"] == model_set
    assert record.get("MODEL_VALUE") == model_value
    assert record["DEMO_SET"] == demo_set
    assert record.get("DEMO_VALUE") == demo_value


@pytest.mark.parametrize("code", [0, 7, 42])
def test_exit_code_is_passed_through(tmp_path, code):
    case, root, log = case_project(tmp_path)
    result = launch(root / "start.sh", cwd=case, env=probe_env(log, PROBE_EXIT=str(code)))
    assert result.returncode == code
    assert result.stdout == "" and result.stderr == ""


@pytest.mark.parametrize("sig, marker, code", [
    (signal.SIGTERM, "TERM", 143),
    (signal.SIGINT, "INT", 130),
])
def test_exec_replaces_shell_and_signal_reaches_probe(tmp_path, sig, marker, code):
    case, root, log = case_project(tmp_path)
    ready = case / "ready.txt"
    stopped = case / "signal.txt"
    env = probe_env(log, PROBE_HOLD="1", PROBE_READY=str(ready), PROBE_TERM_MARK=str(stopped))
    proc = subprocess.Popen([str(root / "start.sh")], cwd=case, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            assert proc.poll() is None, proc.stderr.read()
            time.sleep(0.02)
        assert ready.exists(), "probe did not start"
        record = studio_record(log)
        assert int(record["PID"]) == proc.pid
        proc.send_signal(sig)
        assert proc.wait(timeout=5) == code
        assert stopped.read_text().strip() == marker
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.parametrize("kind", ["missing", "not-executable", "directory"])
def test_missing_or_unusable_project_python_reports_recovery(tmp_path, kind):
    case, root, log = case_project(tmp_path, probe=False)
    python = root / ".venv/bin/python"
    if kind == "not-executable":
        python.parent.mkdir(parents=True)
        python.write_text(PROBE)
        python.chmod(0o644)
    elif kind == "directory":
        python.mkdir(parents=True)
    fake_bin = case / "fakebin"
    fake_bin.mkdir()
    marker = case / "global-python-called"
    for name in ("python", "python3", "uv", "pip", "pip3"):
        tool = fake_bin / name
        tool.write_text('#!/bin/sh\nprintf "%s\\n" "$0" >> "$GLOBAL_PYTHON_MARKER"\nexit 99\n')
        tool.chmod(0o755)
    env = probe_env(log, GLOBAL_PYTHON_MARKER=str(marker))
    env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    result = launch(root / "start.sh", cwd=case, env=env)
    assert result.returncode != 0
    assert "错误" in result.stderr
    assert "README.md" in result.stderr and "新环境恢复" in result.stderr
    assert result.stdout == ""
    assert not marker.exists()
    assert not log.exists()


def test_missing_runtime_dependency_reports_recovery_before_studio(tmp_path):
    case, root, log = case_project(tmp_path)
    result = launch(root / "start.sh", cwd=case, env=probe_env(log, PROBE_FAIL_IMPORT="1"))
    assert result.returncode != 0
    assert "错误" in result.stderr
    assert "README.md" in result.stderr and "新环境恢复" in result.stderr
    assert "factorlab" in result.stderr
    assert result.stdout == ""
    records = probe_records(log)
    assert [record["MODE"] for record in records] == ["import"]


def test_missing_project_configuration_fails_before_python(tmp_path):
    case, root, log = case_project(tmp_path)
    (root / "factorlab.toml").unlink()
    result = launch(root / "start.sh", cwd=case, env=probe_env(log))
    assert result.returncode != 0
    assert "错误" in result.stderr and "factorlab.toml" in result.stderr
    assert result.stdout == ""
    assert not log.exists()


def test_launcher_does_not_modify_project_or_install_or_run(tmp_path):
    case, root, log = case_project(tmp_path)
    before = tree(root)
    result = launch(root / "start.sh", "--port=8140", cwd=case, env=probe_env(log))
    assert result.returncode == 0, result.stderr
    assert tree(root) == before
    records = probe_records(log)
    assert [record["MODE"] for record in records] == ["import", "studio"]
    launched = argv(records[1])
    assert launched[:4] == ["-I", "-m", "factorlab", "studio"]
    assert "run" not in launched
    assert not {"install", "pip", "uv"} & set(launched)
