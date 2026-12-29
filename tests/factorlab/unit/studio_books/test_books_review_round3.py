"""Senior technical-review round 3 Must Fix: crash-safe legacy fault table migration."""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from factorlab.io.artifacts import Table, describe, publish
from factorlab.six.books import Books

EVENTS = [
    {"at": "2025-01-06T14:30:00.000000Z", "prices": {"X": 100.0}, "benchmark": 100.0},
    {"at": "2025-01-07T14:30:00.000000Z", "prices": {"X": 110.0}, "benchmark": 110.0},
]
TARGETS = [
    {"at": "2025-01-06T14:00:00.000000Z", "target_id": "t1", "weights": {"X": 0.5}}
]
NOW = datetime(2025, 1, 6, 21, 0, tzinfo=timezone.utc)


def _setup(tmp_path: Path):
    root = tmp_path / "published"
    root.mkdir(parents=True)
    strategy = publish(
        root,
        kind="strategy",
        name="oracle",
        version="v1",
        tables={"example": Table({"id": "text"}, ["id"], [{"id": "S"}])},
    )
    pin = describe(strategy)["release_sha256"]
    key = "strategy/oracle/v1"
    plan = dict(
        initial_cash=1000.0,
        fee_bps=20.0,
        slippage_bps=100.0,
        benchmark="X",
        events=EVENTS,
        targets=TARGETS,
        refs={},
    )
    plans = {key: (pin, plan)}
    state = tmp_path / "private"
    books = Books(root, state, plans, clock=lambda: NOW)
    return books, root, state, plans, key, pin


def _payload(key: str, pin: str, **overrides):
    base = dict(
        name="book",
        mode="replay",
        strategy=key,
        strategy_sha=pin,
        initial_cash=1000,
        symbols=["X"],
        start="2025-01-01",
        end_excl="2025-01-08",
        frequency="1d",
        benchmark="X",
        fee_bps=20,
        slippage_bps=100,
    )
    base.update(overrides)
    return base


def _prepare_legacy_state(tmp_path: Path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    target = books.command("start", _payload(key, pin, name="target"), "open-target")
    healthy = books.command("start", _payload(key, pin, name="healthy"), "open-healthy")
    target_id, healthy_id = target["account_id"], healthy["account_id"]
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute("DROP TABLE IF EXISTS account_faults_legacy")
        db.execute("DROP TABLE account_faults")
        db.execute(
            "CREATE TABLE account_faults (account_id TEXT PRIMARY KEY, code TEXT NOT NULL, "
            "detail TEXT NOT NULL, at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO account_faults VALUES (?, 'DAILY_LEDGER_REGRESSION', 'legacy fault', 't')",
            (target_id,),
        )
    return root, state, plans, key, pin, target_id, healthy_id


def _pk_columns(state: Path) -> set[str]:
    with sqlite3.connect(state / "books.sqlite") as db:
        return {
            row[1]
            for row in db.execute("PRAGMA table_info(account_faults)").fetchall()
            if row[5] > 0
        }


def _tables(state: Path) -> set[str]:
    with sqlite3.connect(state / "books.sqlite") as db:
        return {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'account_faults%'"
            )
        }


def _assert_isolated_after_recovery(root, state, plans, target_id, healthy_id):
    books = Books(root, state, plans, clock=lambda: NOW)
    summaries = {row["account_id"]: row for row in books.list()}
    assert summaries[target_id]["state"] == "error"
    assert summaries[target_id]["fault"]["code"] == "DAILY_LEDGER_REGRESSION"
    assert summaries[healthy_id]["state"] == "running"
    assert _pk_columns(state) == {"account_id", "code"}
    assert _tables(state) == {"account_faults"}
    detail = books.detail(target_id)
    assert detail["state"] == "error"
    assert detail["fault"]["code"] == "DAILY_LEDGER_REGRESSION"
    assert books.command(
        "stop", {"account_id": target_id, "expected_revision": 1}, "blocked-stop"
    ) == {"ok": False, "error": "ACCOUNT_FAULT"}
    books.tick()
    after = {row["account_id"]: row for row in books.list()}
    assert after[target_id]["seq"] == 0
    assert after[healthy_id]["seq"] == 1
    # Repeated startup remains stable and keeps the fault.
    again = Books(root, state, plans, clock=lambda: NOW)
    assert {row["account_id"]: row for row in again.list()}[target_id]["fault"][
        "code"
    ] == ("DAILY_LEDGER_REGRESSION")
    return books


def _spawn_migration_kill(tmp_path, root, state, plans, key, pin, stage, marker):
    cfg = tmp_path / f"migration-{stage}.json"
    cfg.write_text(
        json.dumps(
            {
                "root": str(root),
                "state": str(state),
                "key": key,
                "pin": pin,
                "plan": plans[key][1],
                "stage": stage,
                "marker": str(marker),
            }
        )
    )
    script = """
import json, sys, time
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
marker = Path(cfg["marker"])
def checkpoint(self, stage):
    if stage == cfg["stage"]:
        marker.write_text(stage)
        time.sleep(3600)
b.Books._migration_checkpoint = checkpoint
b.Books(Path(cfg["root"]), Path(cfg["state"]), plans)
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[4])}
    proc = subprocess.Popen(
        [sys.executable, "-c", script, str(cfg)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.time() + 20
    while time.time() < deadline and not marker.exists() and proc.poll() is None:
        time.sleep(0.02)
    if not marker.exists():
        out, err = proc.communicate(timeout=5)
        raise AssertionError(
            f"child exited before marker {marker.name}: rc={proc.returncode} {out} {err}"
        )
    os.kill(proc.pid, signal.SIGKILL)
    proc.communicate(timeout=10)
    assert proc.returncode == -signal.SIGKILL


def test_r3_migration_sigkill_at_each_stage_preserves_fault_and_isolation(tmp_path):
    for index, stage in enumerate(
        ("after_rename", "after_create", "before_copy", "after_copy", "after_commit")
    ):
        root, state, plans, key, pin, target_id, healthy_id = _prepare_legacy_state(
            tmp_path / f"stage-{index}"
        )
        marker = tmp_path / f"kill-{stage}.marker"
        _spawn_migration_kill(
            tmp_path / f"stage-{index}", root, state, plans, key, pin, stage, marker
        )
        _assert_isolated_after_recovery(root, state, plans, target_id, healthy_id)


def test_r3_normal_migration_and_repeated_startup(tmp_path):
    root, state, plans, _key, _pin, target_id, healthy_id = _prepare_legacy_state(
        tmp_path
    )
    _assert_isolated_after_recovery(root, state, plans, target_id, healthy_id)
    # Reopen twice after migration: no drift, same schema and fault.
    Books(root, state, plans, clock=lambda: NOW)
    Books(root, state, plans, clock=lambda: NOW)
    assert _pk_columns(state) == {"account_id", "code"}
    assert _tables(state) == {"account_faults"}


def test_r3_leftover_legacy_only_after_rename_crash_is_repaired(tmp_path):
    root, state, plans, _key, _pin, target_id, healthy_id = _prepare_legacy_state(
        tmp_path
    )
    # Simulate crash after RENAME and before CREATE left by the previous buggy version.
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute("ALTER TABLE account_faults RENAME TO account_faults_legacy")
    _assert_isolated_after_recovery(root, state, plans, target_id, healthy_id)


def test_r3_leftover_legacy_and_new_table_coexist_merges_both_faults(tmp_path):
    root, state, plans, _key, _pin, target_id, healthy_id = _prepare_legacy_state(
        tmp_path
    )
    # Simulate crash after CREATE new composite table (empty) with legacy table left behind.
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute("ALTER TABLE account_faults RENAME TO account_faults_legacy")
        db.execute(
            "CREATE TABLE account_faults (account_id TEXT NOT NULL, code TEXT NOT NULL, "
            "detail TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (account_id, code))"
        )
        db.execute(
            "INSERT INTO account_faults VALUES (?, 'CONTROL_RECEIPT_MISMATCH', 'partial', 't')",
            (target_id,),
        )
    books = Books(root, state, plans, clock=lambda: NOW)
    with sqlite3.connect(state / "books.sqlite") as db:
        codes = {
            row[0]
            for row in db.execute(
                "SELECT code FROM account_faults WHERE account_id = ?", (target_id,)
            )
        }
    assert codes == {"DAILY_LEDGER_REGRESSION", "CONTROL_RECEIPT_MISMATCH"}
    assert _tables(state) == {"account_faults"}
    summaries = {row["account_id"]: row for row in books.list()}
    assert summaries[target_id]["state"] == "error"
    assert {item["code"] for item in summaries[target_id]["faults"]} == codes
    assert summaries[healthy_id]["state"] == "running"
    assert books.command(
        "stop", {"account_id": target_id, "expected_revision": 1}, "blocked-stop"
    ) == {"ok": False, "error": "ACCOUNT_FAULT"}
    books.tick()
    assert {row["account_id"]: row for row in books.list()}[healthy_id]["seq"] == 1
    # Second startup does not duplicate or drop rows.
    Books(root, state, plans, clock=lambda: NOW)
    with sqlite3.connect(state / "books.sqlite") as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM account_faults WHERE account_id = ?", (target_id,)
            ).fetchone()[0]
            == 2
        )
