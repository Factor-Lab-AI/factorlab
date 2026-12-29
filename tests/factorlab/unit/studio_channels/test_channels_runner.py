"""Unit tests for the bounded channel subprocess runner."""

from __future__ import annotations

import os
import sys
import time

from factorlab.jobs.channels_runner import RunResult, run


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _script(tmp_path, name: str, body: str) -> str:
    path = tmp_path / name
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def test_run_captures_stdin_stdout_stderr_and_exit(tmp_path, monkeypatch):
    monkeypatch.setenv("CHANNELS_TEST_SECRET", "do-not-pass")
    script = _script(
        tmp_path,
        "echo.py",
        "import os, sys\n"
        "data = sys.stdin.buffer.read()\n"
        "env = sorted(os.environ)\n"
        "sys.stdout.write('cwd=' + os.getcwd() + '\\n')\n"
        "sys.stdout.write('in=' + repr(data) + '\\n')\n"
        "sys.stdout.write('env=' + repr(env) + '\\n')\n"
        "sys.stderr.write('err-text')\n"
        "sys.exit(3)\n",
    )
    work = tmp_path / "work"
    work.mkdir()
    result = run(
        [script],
        input_bytes=b'{"a":1}',
        timeout_s=5,
        cwd=str(work),
        env={"PATH": "/usr/bin:/bin", "MARKER": "yes"},
    )
    assert isinstance(result, RunResult)
    assert result.exit_code == 3
    assert result.timed_out is False
    assert result.overflow is False
    assert result.stderr == b"err-text"
    assert f"cwd={work}".encode() in result.stdout
    assert b"in=b'{\"a\":1}'" in result.stdout
    assert b"'MARKER'" in result.stdout
    assert b"CHANNELS_TEST_SECRET" not in result.stdout


def test_run_timeout_kills_process_group(tmp_path):
    script = _script(
        tmp_path,
        "hang.py",
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3)'])\n"
        "open(sys.argv[1], 'w').write(str(child.pid))\n"
        "time.sleep(3)\n",
    )
    pid_file = tmp_path / "child.pid"
    work = tmp_path / "work"
    work.mkdir()
    started = time.monotonic()
    result = run(
        [script, str(pid_file)],
        input_bytes=None,
        timeout_s=0.4,
        cwd=str(work),
        env={"PATH": "/usr/bin:/bin"},
    )
    assert time.monotonic() - started < 2
    assert result.timed_out is True
    assert result.exit_code != 0
    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 2
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _alive(pid) is False


def test_run_limits_stdout_and_truncates_stderr(tmp_path):
    script = _script(
        tmp_path,
        "flood.py",
        "import sys\n"
        "sys.stdout.buffer.write(b'x' * 5000)\n"
        "sys.stdout.flush()\n"
        "sys.stderr.buffer.write(b'e' * 5000)\n"
        "sys.stderr.flush()\n",
    )
    work = tmp_path / "work"
    work.mkdir()
    result = run(
        [script],
        input_bytes=None,
        timeout_s=5,
        cwd=str(work),
        env={"PATH": "/usr/bin:/bin"},
        stdout_limit=16,
        stderr_limit=8,
    )
    assert result.timed_out is False
    assert result.overflow is True
    assert len(result.stdout) == 16
    assert result.stdout == b"x" * 16
    assert result.stderr == b"e" * 8


def test_run_allows_exact_stdout_limit(tmp_path):
    script = _script(
        tmp_path,
        "exact.py",
        "import sys\nsys.stdout.buffer.write(b'x' * 16)\n",
    )
    work = tmp_path / "work"
    work.mkdir()
    result = run(
        [script],
        input_bytes=None,
        timeout_s=5,
        cwd=str(work),
        env={"PATH": "/usr/bin:/bin"},
        stdout_limit=16,
        stderr_limit=8,
    )
    assert result.exit_code == 0
    assert result.timed_out is False
    assert result.overflow is False
    assert result.stdout == b"x" * 16
