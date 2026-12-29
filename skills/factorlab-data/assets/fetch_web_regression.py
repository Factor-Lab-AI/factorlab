"""Copy into tests/test_web_snapshot.py before adding production/fetch_web.py to a csv_daily project."""
from __future__ import annotations

import csv
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

PRODUCTION = Path(__file__).resolve().parents[1] / "production"
OPEN = "2025-03-06T09:30:00Z"
CLOSE = "2025-03-06T16:00:00Z"
LATER = "2025-03-06T16:05:00Z"
HEADER = ("sid", "bar_end", "available_at", "open_at", "open_available_at",
          "open", "close", "volume", "execution_open", "split_ratio")
ORIGINAL = ("0041", CLOSE, CLOSE, OPEN, OPEN, 20, 20.5, 700, 10, 2)


def page(price: float, volume: str) -> bytes:
    revision = ("&#48;041", CLOSE, LATER, OPEN, OPEN, 20, price, volume, 10, 2)

    def tr(tag: str, values: tuple) -> str:
        return "<tr>" + "".join(f"<{tag}>{x}</{tag}>" for x in values) + "</tr>"

    return (
        '<table id="notes"><tr><td>ignore</td></tr></table>'
        '<table id="quotes"><thead>' + tr("th", HEADER) + '</thead><tbody>'
        + tr("td", ORIGINAL) + tr("td", revision) + "</tbody></table>"
    ).encode()


class WebSnapshotTest(unittest.TestCase):
    def test_revisions_are_available_without_the_original_site(self):
        with tempfile.TemporaryDirectory() as folder:
            lab = Path(folder).resolve()
            prod, data = lab / "production", lab / "data"
            prod.mkdir()
            data.mkdir()
            (data / "sessions.csv").write_text(f"open_at,bar_end,available_at\n{OPEN},{CLOSE},{OPEN}\n")
            (data / "membership.csv").write_text(f"sid,start,end_excl,available_at\n0041,{OPEN},,{OPEN}\n")
            target = data / "bars.csv"
            with target.open("w", newline="") as stream:
                csv.writer(stream).writerows((HEADER, ORIGINAL))
            for name in ("csv_daily.py", "fetch_web.py", "snapshot.py"):
                if (PRODUCTION / name).is_file():
                    shutil.copyfile(PRODUCTION / name, prod / name)
            build = runpy.run_path(str(prod / "csv_daily.py"))["build"]
            self.assertEqual([r["close"] for r in build().bars], [20.5])

            hits = []

            class LocalPage(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_GET(self):
                    hits.append(self.path)
                    payload = page(22 if self.path == "/later" else 21, "-1" if self.path == "/bad" else "701")
                    self.send_response(302 if self.path == "/redirect" else 200)
                    if self.path == "/redirect":
                        self.send_header("Location", "/unexpected")
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

            with HTTPServer(("127.0.0.1", 0), LocalPage) as server:
                worker = threading.Thread(target=server.serve_forever, args=(0.03,))
                worker.start()
                script = prod / "fetch_web.py"

                def collect(path: str, table_id: str = "quotes") -> subprocess.CompletedProcess:
                    url = f"http://127.0.0.1:{server.server_port}/{path}"
                    (data / "web.json").write_text(json.dumps(dict(url=url, table_id=table_id)))
                    return subprocess.run(
                        [sys.executable, "-I", "-B", script, "--config", "data/web.json", "--output", "data/bars.csv"],
                        cwd=lab, env={**os.environ, "TMPDIR": str(lab)}, capture_output=True, timeout=15,
                    )

                try:
                    # The existing CSV plugin can read the old quote before any collection tool is installed.
                    if script.is_file():
                        result = collect("initial")
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(json.loads(result.stdout)["sha256"], sha256(target.read_bytes()).hexdigest())
                    bars = build().bars
                    self.assertEqual([r["close"] for r in bars], [20.5, 21], "revised close did not reach DailyData")
                    self.assertEqual([(r["sid"], r["bar_end"], r["available_at"]) for r in bars],
                                     [("0041", CLOSE, CLOSE), ("0041", CLOSE, LATER)])
                    self.assertEqual({(r["open_at"], r["open"], r["execution_open"], r["split_ratio"])
                                      for r in bars}, {(OPEN, 20, 10, 2)})
                    self.assertEqual([r["volume"] for r in bars], [700, 701])
                    self.assertEqual(collect("later").returncode, 0)
                    self.assertEqual([r["close"] for r in build().bars], [20.5, 22])
                    original = target.read_bytes(), target.stat().st_mtime_ns
                    for path, table in (("bad", "quotes"), ("redirect", "quotes"), ("absent", "wrong")):
                        error = collect(path, table)
                        self.assertEqual(error.returncode, 1)
                        self.assertFalse(error.stdout)
                        self.assertIn("error", json.loads(error.stderr))
                        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), original)
                    target.unlink()
                    self.assertEqual(collect("bad").returncode, 1)
                    self.assertFalse(target.exists())
                    self.assertEqual(hits, ["/initial", "/later", "/bad", "/redirect", "/absent", "/bad"])
                finally:
                    server.shutdown()
                    worker.join()
