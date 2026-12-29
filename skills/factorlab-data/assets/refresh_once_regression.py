"""Copy into tests/test_refresh_snapshot.py before adding production/refresh_once.py to a csv_daily project."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

PRODUCTION = Path(__file__).resolve().parents[1] / "production"
OPEN = "2025-03-06T09:30:00Z"
CLOSE = "2025-03-06T16:00:00Z"
DUE = "2025-03-06T16:20:00Z"
HEADER = "sid,bar_end,available_at,open_at,open_available_at,open,close,volume,execution_open,split_ratio\n"
ORIGINAL = HEADER + f"0041,{CLOSE},{CLOSE},{OPEN},{OPEN},20,20.5,700,10,2\n"
NEW = ORIGINAL + f"0041,{CLOSE},2025-03-06T16:05:00Z,{OPEN},{OPEN},20,21,701,10,2\n"


class RefreshSnapshotTest(unittest.TestCase):
    def test_retry_preserves_the_only_successful_update(self):
        with tempfile.TemporaryDirectory() as folder:
            lab = Path(folder).resolve()
            prod, data, config = lab / "production", lab / "data", lab / "configs"
            for path in (prod, data, config):
                path.mkdir()
            for name in ("csv_daily.py", "refresh_once.py", "snapshot.py"):
                if (PRODUCTION / name).is_file():
                    shutil.copyfile(PRODUCTION / name, prod / name)
            (data / "sessions.csv").write_text(f"open_at,bar_end,available_at\n{OPEN},{CLOSE},{OPEN}\n")
            (data / "membership.csv").write_text(f"sid,start,end_excl,available_at\n0041,{OPEN},,{OPEN}\n")
            target, incoming = data / "bars.csv", data / "incoming.csv"
            target.write_text(ORIGINAL)
            incoming.write_text(NEW)
            (data / "bad.csv").write_text(NEW.replace(",701,", ",-1,"))
            build = runpy.run_path(str(prod / "csv_daily.py"))["build"]
            self.assertEqual([r["close"] for r in build().bars], [20.5])
            script = prod / "refresh_once.py"

            def tick(clock: str, status: str, *, enabled: bool = True, batch: str = "incoming.csv") -> dict:
                value = dict(enabled=enabled, session_close=CLOSE, refresh="session_close+20m",
                             input="data/" + batch, output="data/bars.csv")
                (config / "refresh.json").write_text(json.dumps(value))
                old = target.read_bytes(), target.stat().st_mtime_ns
                call = subprocess.run(
                    [sys.executable, "-I", "-B", script, "--config", "configs/refresh.json", "--now", clock],
                    cwd=lab, env={**os.environ, "TMPDIR": str(lab)}, capture_output=True, timeout=15,
                )
                if status != "updated":
                    self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), old)
                if status == "rejected":
                    self.assertEqual(call.returncode, 1)
                    self.assertFalse(call.stdout)
                    self.assertEqual(json.loads(call.stderr), {"error": "INVALID_VOLUME"})
                    return {}
                self.assertEqual(call.returncode, 0, call.stderr)
                receipt = json.loads(call.stdout)
                self.assertEqual(receipt["status"], status)
                return receipt

            # Run the existing CSV path even before installing the refresh entry point.
            if script.is_file():
                tick(DUE, "disabled", enabled=False)
                tick("2025-03-06T16:19:59.999999Z", "pending")
                tick(DUE, "rejected", batch="bad.csv")
                self.assertFalse((lab / "var/refresh/bars.json").exists())
                result = tick(DUE, "updated")
                self.assertEqual(result["rows"], 2)
                self.assertEqual(result["sha256"], sha256(incoming.read_bytes()).hexdigest())
            bars = build().bars
            self.assertEqual([r["close"] for r in bars], [20.5, 21], "revised close did not reach DailyData")
            self.assertEqual([(r["sid"], r["volume"]) for r in bars], [("0041", 700), ("0041", 701)])
            self.assertEqual(target.read_bytes(), NEW.encode())
            incoming.write_text(NEW.replace(",701,", ",702,"))
            tick("2025-03-07T00:20:00+08:00", "duplicate")
            self.assertEqual(target.read_bytes(), NEW.encode())
