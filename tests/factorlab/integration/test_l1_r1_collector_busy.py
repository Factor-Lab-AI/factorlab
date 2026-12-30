"""Real exclusive SQLite locking projects controlled HTTP and CLI errors."""

import json
import sqlite3
import subprocess
import sys
from contextlib import contextmanager

from test_l1_collector_cli import CODE
from test_l1_inference import channel as channel, original as original, workspace as workspace
from test_l1_r1_collector_transaction import _collector_draft
from test_l1_legacy_yfinance_transfer import _direct


def test_exclusive_writer_returns_public_busy_without_publishing(channel, monkeypatch):
    app, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    runtime = app.state.studio
    existing = _collector_draft(client, output, body, "busy-existing", CODE)
    saved = _direct(client, "save_collector", existing, "busy-existing-save")
    assert saved.status_code == 200, saved.text
    pending = _collector_draft(client, output, body, "busy-pending", CODE.replace("1.5", "1.25"))
    original_db = runtime.production.db

    @contextmanager
    def immediate_timeout():
        with original_db() as db:
            db.execute("PRAGMA busy_timeout=0")
            yield db

    monkeypatch.setattr(runtime.production, "db", immediate_timeout)
    with runtime.registry._db() as writer:
        writer.execute("BEGIN EXCLUSIVE")
        locked = _direct(client, "save_collector", pending, "busy-pending-save")
        read = client.get("/api/studio/collectors/" + existing["pin"])
        cli = subprocess.run(
            [sys.executable, "-B", "-m", "factorlab", "collect", existing["pin"],
             "--project", str(runtime.project.root)],
            capture_output=True, text=True, timeout=15,
        )
    listed = client.get("/api/studio/collectors").json()["collectors"]
    retry = _direct(client, "save_collector", pending, "busy-pending-save")
    assert (locked.status_code, locked.json(), read.status_code, read.json(),
            cli.returncode, cli.stdout, json.loads(cli.stderr), [item["pin"] for item in listed],
            retry.status_code) == (
        422, {"code": "STATE_LOCKED", "message": "状态正由其他操作使用。请稍后重新确认启动。"},
        422, {"code": "STATE_LOCKED", "message": "状态正由其他操作使用。请稍后重新确认启动。"},
        1, "", {"error": "COLLECTION_BUSY"}, [existing["pin"]], 200
    )
