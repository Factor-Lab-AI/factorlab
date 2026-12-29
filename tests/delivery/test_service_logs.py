"""The Studio process must flush its stop event before handing signals back to the OS."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack

from .conftest import ROOT
from .test_demo_events import _subscribe


def test_installed_studio_stop_log_survives_term_and_interrupt(wheel, tmp_path):
    project = tmp_path / "shutdown"
    created = subprocess.run(
        [
            sys.executable,
            "-I",
            ROOT / "skills/factorlab-init/scripts/create.py",
            project,
            "--wheel",
            wheel,
            "--offline",
        ],
        capture_output=True,
        cwd=tmp_path,
        check=True,
        timeout=180,
    )
    receipt = json.loads(created.stdout)
    env = dict(
        PATH="/usr/bin:/bin",
        HOME=str(tmp_path),
        CODEX_HOME=str(tmp_path / "codex"),
        LANG="en_US.UTF-8",
        FACTORLAB_ENABLE_MODEL_CALLS="0",
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    def service_events():
        events = subprocess.run(
            [
                project / ".venv/bin/factorlab",
                "logs",
                "--component",
                "server",
                "--run-id",
                receipt["run_id"],
            ],
            cwd=project,
            env=env,
            capture_output=True,
            check=True,
            timeout=8,
        )
        result = json.loads(events.stdout)
        assert not result["partial"]
        return list(reversed(result["result"]["items"]))

    seen = service_events()
    for sig in (signal.SIGTERM, signal.SIGINT):
        process = subprocess.Popen(
            [project / "start.sh", "--port", str(port)],
            cwd=tmp_path,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            for _ in range(240):
                assert process.poll() is None
                with socket.socket() as connection:
                    if connection.connect_ex(("127.0.0.1", port)) == 0:
                        break
                time.sleep(0.05)
            with ExitStack() as stack:
                tabs = [_subscribe(port, cursor, stack) for cursor in ("", "1")]
                process.send_signal(sig)
                result = process.wait(timeout=5)
                for stream in tabs:
                    stream.read()
                    assert stream.isclosed()
            assert result in (-sig, 128 + sig, 0)
            if sig == signal.SIGTERM and os.name == "posix":
                assert result == -signal.SIGTERM
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
            process.stderr.close()
        current = service_events()
        assert current[: len(seen)] == seen
        pair = current[len(seen) :]
        print(sig.name, result, [event["event"] for event in pair])
        assert [event["event"] for event in pair] == ["server.start", "server.stop"]
        started, stopped = pair
        assert started["trace_id"] == stopped["trace_id"]
        assert started["run_id"] == stopped["run_id"] == receipt["run_id"]
        assert stopped["status"] == "stopped" and stopped["duration_ms"] >= 0
        seen = current
