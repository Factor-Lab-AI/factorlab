"""Check packaged Studio assets and the API on a temporary loopback port."""

from __future__ import annotations

import http.client
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import socket
import sys
import threading
import time

import uvicorn

from factorlab.six.studio import project_app


class Bundle(HTMLParser):
    """Accept the local entry scripts and stylesheets emitted by Vite."""

    def __init__(self):
        super().__init__()
        self.assets: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list) -> None:
        fields = dict(attrs)
        if tag == "script" or (tag == "link" and fields.get("rel") == "stylesheet"):
            path = fields.get("src" if tag == "script" else "href")
            if not path or not re.fullmatch(r"/studio/assets/[A-Za-z0-9_.-]+\.(js|css)", path):
                raise RuntimeError("INVALID_ASSETS")
            self.assets.add(path)


def _assets(client: http.client.HTTPConnection) -> None:
    client.request("GET", "/studio/")
    home = client.getresponse()
    bundle = Bundle()
    bundle.feed(home.read().decode("utf-8"))
    bundle.close()
    if home.status != 200 or {Path(p).suffix for p in bundle.assets} != {".js", ".css"}:
        raise RuntimeError("INVALID_ASSETS")
    for path in sorted(bundle.assets):
        client.request("GET", path)
        asset = client.getresponse()
        if asset.status != 200 or not asset.read():
            raise RuntimeError("INVALID_ASSETS")


def check(run_id: str) -> None:
    app = project_app(Path.cwd())
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        config = uvicorn.Config(app, access_log=False, log_level="error", proxy_headers=False)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        client = http.client.HTTPConnection(*sock.getsockname(), timeout=5)
        try:
            limit = time.monotonic() + 10
            while not server.started:
                if not thread.is_alive() or time.monotonic() > limit:
                    raise RuntimeError("START_FAILED")
                time.sleep(0.02)
            _assets(client)
            client.request("GET", "/api/session")
            session = client.getresponse()
            session.read()
            cookie = session.getheader("Set-Cookie").split(";", 1)[0]
            client.request("GET", "/api/studio/options", headers={"Cookie": cookie})
            options = client.getresponse()
            if options.status != 200 or json.loads(options.read())["run_id"] != run_id:
                raise RuntimeError("INVALID_PROJECT")
        finally:
            client.close()
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    check(sys.argv[1])
