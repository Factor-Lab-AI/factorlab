"""A tab with a live event stream must not hold up the next verified demo."""

from contextlib import ExitStack
import http.client
import json
import socket
import subprocess
import time


def _subscribe(port, cursor, stack):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    stack.callback(client.close)
    client.request("GET", "/api/session")
    session = client.getresponse()
    assert session.status == 200
    cookie = session.getheader("Set-Cookie").split(";", 1)[0]
    session.read()
    headers = {"Cookie": cookie}
    if cursor:
        headers["Last-Event-ID"] = cursor
    client.request("GET", "/api/studio/events", headers=headers)
    response = client.getresponse()
    stack.callback(response.close)
    assert response.status == 200
    assert response.readline().startswith(b"retry:")
    return response


def test_tabs_release_the_listener_and_studio_owner_on_shutdown(wheel, tmp_path):
    store = wheel.parents[1] / "var/demo"
    record = json.loads((store / "current.json").read_bytes())
    project = store / "releases" / record["release"]
    env = dict(PATH="/usr/bin:/bin", HOME=str(tmp_path), CODEX_HOME=str(tmp_path / "codex"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    args = [project / ".venv/bin/python", "-I", "-B", "-m", "factorlab", "studio", "--port", str(port)]
    # Reopening the same project and port also proves the single writer lock was released.
    for _ in range(2):
        server = subprocess.Popen(args, cwd=project, env=env)
        try:
            for _ in range(240):
                assert server.poll() is None
                with socket.socket() as conn:
                    if not conn.connect_ex(("127.0.0.1", port)):
                        break
                time.sleep(0.05)
            with ExitStack() as stack:
                streams = [_subscribe(port, cursor, stack) for cursor in ("", "1")]
                server.terminate()
                try:
                    server.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    pass
                assert server.poll() is not None, "open EventSource kept the demo alive"
                for stream in streams:
                    # A normal end of the chunked response, without a client-side disconnect.
                    stream.read()
                    assert stream.isclosed()
        finally:
            if server.poll() is None:
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)
