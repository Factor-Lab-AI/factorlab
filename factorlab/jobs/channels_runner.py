"""Bounded, isolated subprocess runner for Studio model channels."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass

MAX_STDOUT_BYTES = 256 * 1024
MAX_STDERR_BYTES = 16 * 1024


@dataclass(frozen=True, slots=True)
class RunResult:
    exit_code: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool
    overflow: bool


def run(
    argv: list[str],
    *,
    input_bytes: bytes | None,
    timeout_s: float,
    cwd: str,
    env: dict[str, str],
    stdout_limit: int = MAX_STDOUT_BYTES,
    stderr_limit: int = MAX_STDERR_BYTES,
) -> RunResult:
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=env,
        shell=False,
        close_fds=True,
        start_new_session=True,
    )
    stdout_buf = bytearray()
    stderr_buf = bytearray()
    overflow = threading.Event()

    def read_limited(stream, limit: int, buffer: bytearray, track: bool) -> None:
        try:
            while True:
                chunk = os.read(stream.fileno(), 8192)
                if not chunk:
                    break
                room = limit - len(buffer)
                if room > 0:
                    buffer.extend(chunk[:room])
                    dropped = len(chunk) > room
                else:
                    dropped = True
                if dropped and track:
                    overflow.set()
        except OSError:
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    def write_stdin() -> None:
        try:
            if input_bytes:
                proc.stdin.write(input_bytes)
        except (OSError, ValueError):
            pass
        finally:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass

    threads = [
        threading.Thread(
            target=read_limited,
            args=(proc.stdout, stdout_limit, stdout_buf, True),
            daemon=True,
        ),
        threading.Thread(
            target=read_limited,
            args=(proc.stderr, stderr_limit, stderr_buf, False),
            daemon=True,
        ),
        threading.Thread(target=write_stdin, daemon=True),
    ]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + timeout_s
    timed_out = False
    while proc.poll() is None:
        if overflow.is_set():
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            timed_out = True
            break
        try:
            proc.wait(timeout=min(0.02, remaining))
        except subprocess.TimeoutExpired:
            continue
    if proc.poll() is None:
        _kill_group(proc)
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    else:
        _kill_group(proc)
    for thread in threads:
        thread.join(timeout=2)
    return RunResult(
        exit_code=proc.poll(),
        stdout=bytes(stdout_buf),
        stderr=bytes(stderr_buf),
        timed_out=timed_out,
        overflow=overflow.is_set(),
    )


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
