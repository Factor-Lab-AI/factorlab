"""The rendered ./update-framework.sh upgrades through the project interpreter."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import signal
import subprocess
import time

import pytest

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "factorlab/starter/update-framework.sh.in"
STUB = "#!/bin/sh\nexit 1\n"

PROBE = """#!/bin/sh
log=${PROBE_LOG:?PROBE_LOG is required}
mode=update
kind=
prev=
for arg in "$@"; do
    if [ "$prev" = "-c" ]; then
        if [ "$arg" = "import factorlab.update_framework" ]; then
            kind=update
        else
            kind=runtime
        fi
        mode=import
    fi
    prev=$arg
done
{
    printf 'MODE=%s\\n' "$mode"
    printf 'KIND=%s\\n' "$kind"
    printf 'PID=%s\\n' "$$"
    printf 'CWD=%s\\n' "$(pwd)"
    if [ "${FACTORLAB_ENABLE_MODEL_CALLS+x}" = x ]; then
        printf 'MODEL_SET=1\\n'
        printf 'MODEL_VALUE=%s\\n' "$FACTORLAB_ENABLE_MODEL_CALLS"
    else
        printf 'MODEL_SET=0\\n'
    fi
    if [ "${ENTRY_SENTINEL+x}" = x ]; then
        printf 'SENTINEL=%s\\n' "$ENTRY_SENTINEL"
    else
        printf 'SENTINEL=\\n'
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
    if [ "${PROBE_FAIL_IMPORT:-0}" = 1 ] && [ "$kind" = runtime ]; then
        printf 'simulated runtime import failure\\n' >&2
        exit 1
    fi
    if [ "${PROBE_FAIL_UPDATE:-0}" = 1 ] && [ "$kind" = update ]; then
        printf 'simulated update import failure\\n' >&2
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


def make_project(tmp_path: Path, *, probe: bool = True) -> tuple[Path, Path, Path]:
    root = tmp_path / "含 空格 项目"
    root.mkdir(parents=True)
    (root / "factorlab.toml").write_text('protocol = "factorlab.project/1"\n', encoding="utf-8")
    script = root / "update-framework.sh"
    script.write_bytes(TEMPLATE.read_bytes() if TEMPLATE.is_file() else STUB.encode("utf-8"))
    script.chmod(0o755)
    log = tmp_path / "probe.log"
    if probe:
        python = root / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text(PROBE, encoding="utf-8")
        python.chmod(0o755)
    return root, log, script


def fake_tools(case: Path) -> tuple[Path, Path]:
    fake_bin = case / "fakebin"
    fake_bin.mkdir()
    marker = case / "global-tool-called"
    for name in ("python", "python3", "uv", "git", "pip", "pip3"):
        tool = fake_bin / name
        tool.write_text('#!/bin/sh\nprintf "%s\\n" "$0" >> "$GLOBAL_TOOL_MARKER"\nexit 99\n')
        tool.chmod(0o755)
    return fake_bin, marker


def probe_env(log: Path, **extra: str) -> dict[str, str]:
    cleaned = (
        "FACTORLAB_ENABLE_MODEL_CALLS", "ENTRY_SENTINEL",
        "PROBE_LOG", "PROBE_FAIL_IMPORT", "PROBE_FAIL_UPDATE", "PROBE_EXIT",
        "PROBE_HOLD", "PROBE_READY", "PROBE_TERM_MARK", "GLOBAL_TOOL_MARKER",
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


def test_help_works_without_project_or_python(tmp_path):
    root, log, script = make_project(tmp_path, probe=False)
    (root / "factorlab.toml").unlink()
    fake_bin, marker = fake_tools(tmp_path)
    env = probe_env(log, GLOBAL_TOOL_MARKER=str(marker))
    env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    result = launch(script, "--help", cwd=tmp_path, env=env)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert "用法" in result.stdout and "--wheel PATH" in result.stdout
    assert "--offline" in result.stdout and "--help" in result.stdout
    for token in ("停", "Studio", ".sha256", "相同版本", "降级", "模型", "run", "备份", "旧"):
        assert token in result.stdout, token
    assert "FACTORLAB_ENABLE_MODEL_CALLS" not in result.stdout
    assert not marker.exists()
    assert not log.exists()
    assert not (root / ".venv").exists()


def test_rejects_unsupported_or_malformed_arguments(tmp_path):
    root, log, script = make_project(tmp_path)
    bad = [
        ("--wheel=wheels/factor.whl",),
        ("--project", str(root)),
        ("--proj", str(root)),
        ("--wheel", "a.whl", "--wheel", "b.whl"),
        ("--offline", "--offline", "--wheel", "a.whl"),
        ("--wheel", "a.whl", "extra"),
        ("extra",),
        ("--", "--wheel", "a.whl"),
        ("-h",),
        ("--help", "--offline"),
        ("--help", "--wheel", "a.whl"),
        ("--help", "extra"),
        ("--offline",),
        ("--wheel",),
        ("--wheel", ""),
        ("--wheel", "--offline"),
        ("--wheel", "a.whl", "--project", str(root)),
    ]
    results = []
    for args in bad:
        result = launch(script, *args, cwd=tmp_path, env=probe_env(log))
        results.append((args, result.returncode, result.stdout,
                        "错误" in result.stderr, "用法" in result.stderr))
    expected = [(args, 2, "", True, True) for args in bad]
    assert results == expected and not log.exists()


def test_unresolvable_script_directory_fails_cleanly(tmp_path):
    root, log, script = make_project(tmp_path)
    result = subprocess.run(
        ["/bin/sh", "-c", 'script=$1; shift; . "$script"', "/nonexistent 目录/update-framework.sh", str(script),
         "--wheel", "x.whl"],
        cwd=tmp_path, env=probe_env(log), capture_output=True, text=True, timeout=10)
    assert (result.returncode, "错误" in result.stderr, result.stdout, log.exists()) == (1, True, "", False)


def test_project_preconditions_report_recovery_and_zero_writes(tmp_path):
    scenarios = ("missing-config", "missing-python", "not-executable", "directory")
    outcomes = []
    for kind in scenarios:
        case = tmp_path / kind
        case.mkdir()
        root, log, script = make_project(case, probe=kind != "missing-python")
        if kind == "missing-config":
            (root / "factorlab.toml").unlink()
        elif kind == "not-executable":
            (root / ".venv/bin/python").chmod(0o644)
        elif kind == "directory":
            python = root / ".venv/bin/python"
            python.unlink()
            python.mkdir()
        fake_bin, marker = fake_tools(case)
        env = probe_env(log, GLOBAL_TOOL_MARKER=str(marker))
        env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
        before = tree(root)
        result = launch(script, "--wheel", str(case / "x.whl"), cwd=case, env=env)
        outcomes.append((kind, result.returncode, "错误" in result.stderr,
                         "README.md" in result.stderr, "新环境恢复" in result.stderr,
                         result.stdout, marker.exists(), log.exists(), tree(root) == before))
    expected = [(kind, 1, True, True, True, "", False, False, True) for kind in scenarios]
    assert outcomes == expected


def test_runtime_dependency_import_failure_reports_recovery(tmp_path):
    case = tmp_path / "case"
    case.mkdir()
    root, log, script = make_project(case)
    before = tree(root)
    result = launch(script, "--wheel", str(case / "x.whl"), cwd=case,
                    env=probe_env(log, PROBE_FAIL_IMPORT="1"))
    records = probe_records(log)
    modes = [record["MODE"] for record in records]
    kinds = [record["KIND"] for record in records]
    runtime_argv = argv(records[0]) if records else None
    assert (result.returncode, "错误" in result.stderr, "README.md" in result.stderr,
            "新环境恢复" in result.stderr, "factorlab" in result.stderr, result.stdout,
            modes, kinds, runtime_argv, tree(root) == before) == (
        1, True, True, True, True, "", ["import"], ["runtime"],
        ["-I", "-B", "-c", "import factorlab, fastapi, uvicorn"], True)


def test_missing_update_module_reports_unsupported_version_without_writes(tmp_path):
    case = tmp_path / "case"
    case.mkdir()
    root, log, script = make_project(case)
    before = tree(root)
    result = launch(script, "--wheel", str(case / "x.whl"), cwd=case,
                    env=probe_env(log, PROBE_FAIL_UPDATE="1"))
    records = probe_records(log)
    modes = [record["MODE"] for record in records]
    kinds = [record["KIND"] for record in records]
    update_argv = argv(records[1]) if len(records) > 1 else None
    assert (result.returncode, "当前项目环境中的框架版本不支持自动升级" in result.stderr,
            "README.md" in result.stderr, "手动升级" in result.stderr, result.stdout,
            modes, kinds, update_argv, tree(root) == before) == (
        1, True, True, True, "", ["import", "import"], ["runtime", "update"],
        ["-I", "-B", "-c", "import factorlab.update_framework"], True)


def test_execs_update_module_with_exact_argv_environment_and_offline(tmp_path):
    case = tmp_path / "case"
    case.mkdir()
    root, log, script = make_project(case)
    cwd = case / "调用 目录"
    cwd.mkdir()
    wheel = case / "wheels" / "factorlab_framework-0.2.0-py3-none-any.whl"
    wheel.parent.mkdir()
    wheel.write_bytes(b"wheel")
    source = script.read_text(encoding="utf-8")
    before = tree(root)
    fake_bin, marker = fake_tools(case)
    env = probe_env(log, GLOBAL_TOOL_MARKER=str(marker),
                    FACTORLAB_ENABLE_MODEL_CALLS="banana", ENTRY_SENTINEL="keep me")
    env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    result = launch(script, "--wheel", str(wheel), cwd=cwd, env=env)
    records = probe_records(log)
    assert [record["MODE"] for record in records] == ["import", "import", "update"], (result.returncode, result.stderr, records)
    assert result.returncode == 0 and result.stdout == "" and result.stderr == ""
    assert [record["KIND"] for record in records] == ["runtime", "update", ""]
    assert argv(records[0]) == ["-I", "-B", "-c", "import factorlab, fastapi, uvicorn"]
    assert argv(records[1]) == ["-I", "-B", "-c", "import factorlab.update_framework"]
    assert argv(records[2]) == [
        "-I", "-B", "-m", "factorlab.update_framework", "--project", str(root.resolve()),
        "--wheel", str(wheel.resolve())]
    assert records[2]["CWD"] == str(cwd.resolve())
    assert records[2]["MODEL_SET"] == "1" and records[2]["MODEL_VALUE"] == "banana"
    assert records[2]["SENTINEL"] == "keep me"
    assert "FACTORLAB_ENABLE_MODEL_CALLS" not in source
    assert not marker.exists()
    assert tree(root) == before
    offline_log = case / "offline.log"
    offline = launch(script, "--offline", "--wheel", str(wheel), cwd=cwd,
                     env=probe_env(offline_log))
    offline_records = probe_records(offline_log)
    assert offline.returncode == 0, offline.stderr
    assert [record["MODE"] for record in offline_records] == ["import", "import", "update"]
    assert argv(offline_records[2]) == [
        "-I", "-B", "-m", "factorlab.update_framework", "--project", str(root.resolve()),
        "--wheel", str(wheel.resolve()), "--offline"]
    assert offline_records[2]["MODEL_SET"] == "0"
    assert offline_records[2]["SENTINEL"] == ""
    for code in (0, 7, 42):
        code_log = case / f"exit-{code}.log"
        code_result = launch(script, "--wheel", str(wheel), cwd=cwd,
                             env=probe_env(code_log, PROBE_EXIT=str(code)))
        assert code_result.returncode == code and code_result.stdout == "" and code_result.stderr == ""
    ready = case / "ready.txt"
    stopped = case / "signal.txt"
    hold_env = probe_env(case / "hold.log", PROBE_HOLD="1", PROBE_READY=str(ready),
                         PROBE_TERM_MARK=str(stopped))
    proc = subprocess.Popen([str(script), "--wheel", str(wheel)], cwd=cwd, env=hold_env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            assert proc.poll() is None, proc.stderr.read()
            time.sleep(0.02)
        assert ready.exists(), "probe did not start"
        record = probe_records(case / "hold.log")[-1]
        assert int(record["PID"]) == proc.pid
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=5) == 143
        assert stopped.read_text().strip() == "TERM"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_script_paths_absolute_relative_symlink_and_relocated(tmp_path):
    case = tmp_path / "case"
    case.mkdir()
    root, log, script = make_project(case)
    other = case / "其它 目录"
    other.mkdir()
    wheel = case / "wheels" / "factorlab_framework-0.2.0-py3-none-any.whl"
    wheel.parent.mkdir()
    wheel.write_bytes(b"wheel")

    def last_argv(path):
        records = probe_records(path)
        assert records and records[-1]["MODE"] == "update", records
        return argv(records[-1])

    expected = ["-I", "-B", "-m", "factorlab.update_framework", "--project",
                str(root.resolve()), "--wheel", str(wheel.resolve())]
    alias = case / "入口 链接.sh"
    alias.symlink_to(os.path.join("..", case.name, root.name, "update-framework.sh"))
    symlink_log = case / "symlink.log"
    symlink = launch(alias, "--wheel", str(wheel), cwd=other, env=probe_env(symlink_log))
    assert symlink.returncode == 0, symlink.stderr
    assert last_argv(symlink_log) == expected
    abs_log = case / "abs.log"
    absolute = launch(script, "--wheel", str(wheel), cwd=other, env=probe_env(abs_log))
    assert absolute.returncode == 0, absolute.stderr
    assert last_argv(abs_log) == expected
    rel_log = case / "rel.log"
    relative = launch(os.path.relpath(script, other), "--wheel", str(wheel), cwd=other,
                      env=probe_env(rel_log))
    assert relative.returncode == 0, relative.stderr
    assert last_argv(rel_log) == expected
    moved = case / "搬移 后 目录"
    root.rename(moved)
    moved_log = case / "moved.log"
    relocated = launch(moved / "update-framework.sh", "--wheel", str(wheel), cwd=other,
                       env=probe_env(moved_log))
    assert relocated.returncode == 0, relocated.stderr
    assert last_argv(moved_log) == [
        "-I", "-B", "-m", "factorlab.update_framework", "--project",
        str(moved.resolve()), "--wheel", str(wheel.resolve())]


def test_relative_and_absolute_wheel_paths_resolve_from_caller_cwd(tmp_path):
    case = tmp_path / "case"
    case.mkdir()
    root, log, script = make_project(case)
    nested = case / "调用 子目录"
    nested.mkdir()
    wheel = case / "wheel 目录" / "factorlab_framework-0.2.0-py3-none-any.whl"
    wheel.parent.mkdir()
    wheel.write_bytes(b"wheel")
    expected_prefix = ["-I", "-B", "-m", "factorlab.update_framework", "--project",
                       str(root.resolve()), "--wheel"]

    def run(value, cwd, name):
        path = case / name
        result = launch(script, "--wheel", value, cwd=cwd, env=probe_env(path))
        assert result.returncode == 0, result.stderr
        records = probe_records(path)
        assert records and records[-1]["MODE"] == "update"
        return argv(records[-1]), records[-1]["CWD"]

    args, cwd_value = run("wheel 目录/factorlab_framework-0.2.0-py3-none-any.whl", case, "rel1.log")
    assert args == expected_prefix + [str(wheel)], (args, cwd_value)
    assert cwd_value == str(case.resolve())
    args, _ = run("./wheel 目录/factorlab_framework-0.2.0-py3-none-any.whl", case, "rel2.log")
    assert args == expected_prefix + [str(wheel)]
    args, _ = run("../wheel 目录/factorlab_framework-0.2.0-py3-none-any.whl", nested, "rel3.log")
    assert args == expected_prefix + [str(wheel)]
    dotted = os.path.join(str(case), "wheel 目录", "..", "wheel 目录", wheel.name)
    args, _ = run(dotted, nested, "abs.log")
    assert args == expected_prefix + [str(wheel)]
    args, _ = run(str(wheel), nested, "plain-abs.log")
    assert args == expected_prefix + [str(wheel)]
