"""Closing event streams must not cancel active HTTP work or the durable cursor."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
from threading import Event, Thread
from time import monotonic, sleep

import uvicorn

from factorlab.six import studio
from test_studio_ownership import free_port, project


def test_stream_closes_while_inflight_requests_complete_and_replay(project, monkeypatch):
    port = free_port()
    entered_read, committed, finish = Event(), Event(), Event()
    captured = []
    run = uvicorn.Server.run

    def ready(server, sockets):
        rt = server.config.app.state.studio
        read, dispatch = rt.team, rt.registry.dispatch

        def waiting_read():
            result = read()
            entered_read.set()
            assert finish.wait(15)
            return result

        def waiting_write(*args, **kwargs):
            result = dispatch(*args, **kwargs)
            if kwargs.get("command_id") == "second":
                committed.set()
                assert finish.wait(15)
            return result

        rt.team, rt.registry.dispatch = waiting_read, waiting_write
        captured.append(server)
        run(server, sockets=sockets)

    monkeypatch.setattr(uvicorn.Server, "run", ready)

    def request(resource, key=None):
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=15)) as conn:
            conn.request("GET", "/api/session")
            auth = conn.getresponse()
            cookie = auth.getheader("Set-Cookie").split(";", 1)[0]
            token = json.loads(auth.read())
            headers = {"Cookie": cookie, "Origin": f"http://127.0.0.1:{port}",
                       token["csrf_header"]: token["csrf_token"], "Content-Type": "application/json"}
            body = None
            if key:
                body = json.dumps(dict(action="save", command_id=key, payload={
                    "provider": "LOCAL", "model": "custom", "mode": "manual", "name": key,
                }))
            conn.request("POST" if key else "GET", "/api/studio/" + resource, body, headers)
            result = conn.getresponse()
            assert result.status == 200
            return json.loads(result.read())

    def events(client, cursor):
        client.request("GET", "/api/session")
        session = client.getresponse()
        cookie = session.getheader("Set-Cookie").split(";", 1)[0]
        session.read()
        client.request("GET", "/api/studio/events",
                       headers={"Cookie": cookie, "Last-Event-ID": str(cursor)})
        stream = client.getresponse()
        assert stream.status == 200 and stream.readline().startswith(b"retry:")
        assert stream.readline().strip() == b""
        return stream

    def start():
        index = len(captured)
        thread = Thread(target=studio.serve, args=(project, port, 60), daemon=True)
        thread.start()
        deadline = monotonic() + 10
        while len(captured) == index or not captured[index].started:
            assert thread.is_alive() and monotonic() < deadline
            sleep(.02)
        return captured[index], thread

    server, thread = start()
    with ThreadPoolExecutor(max_workers=2) as pool, closing(
        http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    ) as conn:
        try:
            stream = events(conn, 0)
            request("profiles", "first")
            assert stream.readline().strip() == b"id: 1"
            assert stream.readline().strip() == b"data: profiles"
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as dropped:
                events(dropped, 1).close()

            reader = pool.submit(request, "team")
            writer = pool.submit(request, "profiles", "second")
            assert entered_read.wait(5) and committed.wait(5)
            server.should_exit = True
            stream.read()
            assert stream.isclosed()
            assert not reader.done() and not writer.done()
            finish.set()
            assert reader.result(5)["lead"] == ""
            receipt = writer.result(5)
            assert receipt["ok"]
        finally:
            finish.set()
            server.should_exit = True
            thread.join(7)
        assert not thread.is_alive()

    restarted, thread = start()
    try:
        assert request("profiles", "second") == receipt
        assert len(request("profiles")) == len(request("records")) == 2
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
            replay = events(conn, 1)
            assert replay.readline().strip() == b"id: 2"
            assert replay.readline().strip() == b"data: profiles"
            replay.close()
    finally:
        restarted.should_exit = True
        thread.join(7)
    assert not thread.is_alive()
