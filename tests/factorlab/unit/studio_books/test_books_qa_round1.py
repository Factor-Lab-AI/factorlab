"""QA round 1 blockers: existing-instance handoff and clear daily anomaly diagnosis."""

from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


from factorlab.io.artifacts import Table, describe, publish
from factorlab.simulation import SimulationAccount
from factorlab.simulation.model import canonical_json
from factorlab.six.books import Books

EVENTS = [
    {"at": "2025-01-06T14:30:00.000000Z", "prices": {"X": 100.0}, "benchmark": 100.0},
    {"at": "2025-01-07T14:30:00.000000Z", "prices": {"X": 110.0}, "benchmark": 110.0},
]
TARGETS = [
    {"at": "2025-01-06T14:00:00.000000Z", "target_id": "t1", "weights": {"X": 0.5}},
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
        mode="daily",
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


def _ledger_path(state: Path, account_id: str) -> Path:
    return [
        p
        for p in (state / "accounts" / account_id).glob("*.sqlite")
        if p.name != "tasks.sqlite"
    ][0]


def _pending_rows(state: Path) -> list[tuple]:
    with sqlite3.connect(state / "books.sqlite") as db:
        return db.execute(
            "SELECT account_id, seq, local_day FROM daily_pending"
        ).fetchall()


def _faults(state: Path) -> dict[str, tuple]:
    with sqlite3.connect(state / "books.sqlite") as db:
        return {
            row[0]: (row[1], row[2])
            for row in db.execute("SELECT account_id, code, detail FROM account_faults")
        }


def test_existing_process_handoff_preserves_daily_quota(tmp_path):
    original, root, state, plans, key, pin = _setup(tmp_path)
    healthy = original.command(
        "start", _payload(key, pin, name="replay", mode="replay"), "open-replay"
    )
    daily = original.command("start", _payload(key, pin), "open-daily")
    assert healthy["ok"] and daily["ok"]
    observer = Books(root, state, plans, clock=lambda: NOW)
    cfg = tmp_path / "handoff.json"
    cfg.write_text(
        json.dumps(
            {
                "root": str(root),
                "state": str(state),
                "key": key,
                "pin": pin,
                "plan": plans[key][1],
                "now": NOW.isoformat(),
            }
        )
    )
    script = """
import json, os, signal, sys
from datetime import datetime
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
now = datetime.fromisoformat(cfg["now"])
writer = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans, clock=lambda: now)
def die(*args, **kwargs):
    os.kill(os.getpid(), signal.SIGKILL)
writer._finalize_daily_advance = die
writer.tick()
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[4])}
    child = subprocess.run(
        [sys.executable, "-c", script, str(cfg)],
        env=env,
        timeout=60,
        capture_output=True,
        text=True,
    )
    assert child.returncode == -signal.SIGKILL, child.stderr
    by_id = {row["account_id"]: row for row in observer.list()}
    assert by_id[daily["account_id"]]["seq"] == 1
    assert by_id[healthy["account_id"]]["seq"] == 1
    observer.tick()
    after = {row["account_id"]: row for row in observer.list()}
    assert after[daily["account_id"]]["seq"] == 1
    assert after[daily["account_id"]]["state"] == "running"
    assert after[healthy["account_id"]]["seq"] == 2
    assert _pending_rows(state) == []


def test_same_instance_after_commit_exception_next_tick_preserves_quota(tmp_path):
    books, _root, state, _plans, key, pin = _setup(tmp_path)
    healthy = books.command(
        "start", _payload(key, pin, name="replay", mode="replay"), "open-replay"
    )
    daily = books.command("start", _payload(key, pin), "open-daily")
    assert healthy["ok"] and daily["ok"]
    original_finish = books._finalize_daily_advance

    def boom(account_id, day):
        raise RuntimeError("after ledger commit")

    books._finalize_daily_advance = boom
    books.tick()
    by_id = {row["account_id"]: row for row in books.list()}
    assert by_id[daily["account_id"]]["seq"] == 1
    assert by_id[healthy["account_id"]]["seq"] == 1
    assert len(_pending_rows(state)) == 1

    books._finalize_daily_advance = original_finish
    books.tick()
    after = {row["account_id"]: row for row in books.list()}
    assert after[daily["account_id"]]["seq"] == 1
    assert after[healthy["account_id"]]["seq"] == 2
    assert _pending_rows(state) == []
    assert books._meta(daily["account_id"])["daily_last_day"] == "2025-01-06"


def test_pending_ahead_of_ledger_retains_intent_faults_and_blocks_only_account(
    tmp_path,
):
    books, root, state, plans, key, pin = _setup(tmp_path)
    healthy = books.command(
        "start", _payload(key, pin, name="replay", mode="replay"), "open-replay"
    )
    daily = books.command("start", _payload(key, pin), "open-daily")
    account_id = daily["account_id"]
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, ?, ?)", (account_id, 1, "2025-01-06")
        )
    restarted = Books(root, state, plans, clock=lambda: NOW)
    assert _pending_rows(state) == [(account_id, 1, "2025-01-06")]
    faults = _faults(state)
    assert faults[account_id][0] == "DAILY_LEDGER_REGRESSION"
    summaries = {row["account_id"]: row for row in restarted.list()}
    assert summaries[account_id]["state"] == "error"
    assert summaries[account_id]["fault"]["code"] == "DAILY_LEDGER_REGRESSION"
    restarted.tick()
    after = {row["account_id"]: row for row in restarted.list()}
    assert after[account_id]["seq"] == 0
    assert after[healthy["account_id"]]["seq"] == 1
    assert _pending_rows(state) == [(account_id, 1, "2025-01-06")]


def test_pending_ahead_by_more_than_one_and_diverged_delta(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path / "ahead")
    daily = books.command("start", _payload(key, pin), "open-daily")
    account_id = daily["account_id"]
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, ?, ?)", (account_id, 3, "2025-01-06")
        )
    restarted = Books(root, state, plans, clock=lambda: NOW)
    assert _faults(state)[account_id][0] == "DAILY_LEDGER_REGRESSION"
    restarted.tick()
    assert restarted.list()[0]["seq"] == 0
    assert _pending_rows(state) == [(account_id, 3, "2025-01-06")]

    books2, root2, state2, plans2, key2, pin2 = _setup(tmp_path / "behind")
    day = [NOW]
    live = Books(root2, state2, plans2, clock=lambda: day[0])
    daily2 = live.command("start", _payload(key2, pin2), "open-daily")
    account2 = daily2["account_id"]
    live.tick()
    day[0] = datetime(2025, 1, 7, 21, 0, tzinfo=timezone.utc)
    live.tick()
    assert live.list()[0]["seq"] == 2
    with sqlite3.connect(state2 / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, ?, ?)", (account2, 0, "2025-01-06")
        )
    reopened = Books(root2, state2, plans2, clock=lambda: day[0])
    assert _faults(state2)[account2][0] == "DAILY_PENDING_DIVERGED"
    assert _pending_rows(state2) == [(account2, 0, "2025-01-06")]
    assert reopened.list()[0]["state"] == "error"
    reopened.tick()
    assert reopened.list()[0]["seq"] == 2
    assert _pending_rows(state2) == [(account2, 0, "2025-01-06")]


def test_checkpoint_rollback_diagnosed_and_blocks_damaged_account(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    day = [NOW]
    live = Books(root, state, plans, clock=lambda: day[0])
    healthy = live.command(
        "start", _payload(key, pin, name="replay", mode="replay"), "open-replay"
    )
    daily = live.command("start", _payload(key, pin), "open-daily")
    account_id = daily["account_id"]
    ledger = _ledger_path(state, account_id)
    live.tick()  # seq=1
    backup = tmp_path / "checkpoint-seq1.sqlite"
    shutil.copy2(ledger, backup)
    day[0] = datetime(2025, 1, 7, 21, 0, tzinfo=timezone.utc)
    live.tick()  # seq=2
    assert SimulationAccount(str(ledger)).status()["seq"] == 2
    shutil.copy2(backup, ledger)  # rollback ledger to older checkpoint
    assert SimulationAccount(str(ledger)).status()["seq"] == 1
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, ?, ?)", (account_id, 2, "2025-01-07")
        )
    reopened = Books(root, state, plans, clock=lambda: day[0])
    assert _faults(state)[account_id][0] == "DAILY_LEDGER_REGRESSION"
    assert _pending_rows(state) == [(account_id, 2, "2025-01-07")]
    reopened.tick()
    by_id = {row["account_id"]: row for row in reopened.list()}
    assert by_id[account_id]["seq"] == 1
    assert by_id[account_id]["state"] == "error"
    assert by_id[healthy["account_id"]]["seq"] == 2


def test_control_receipt_revision_mismatch_diagnosed_and_blocked(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    target = books.command("start", _payload(key, pin, name="target"), "open-target")
    other = books.command("start", _payload(key, pin, name="other"), "open-other")
    account_id = target["account_id"]
    payload = {"account_id": account_id, "expected_revision": 1}
    with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
        db.execute(
            "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
            (
                "ctl-mismatch",
                canonical_json(["pause", payload]),
                json.dumps({"ok": True, "state": "paused", "revision": 99}),
            ),
        )
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO pending_commands VALUES (?, ?, ?, ?, ?)",
            (
                "ctl-mismatch",
                canonical_json(["pause", payload]),
                "pause",
                account_id,
                canonical_json(payload),
            ),
        )
    restarted = Books(root, state, plans, clock=lambda: NOW)
    assert _faults(state)[account_id][0] == "CONTROL_RECEIPT_MISMATCH"
    assert _pending_rows(state) == []
    summaries = {row["account_id"]: row for row in restarted.list()}
    assert summaries[account_id]["state"] == "error"
    assert summaries[account_id]["fault"]["code"] == "CONTROL_RECEIPT_MISMATCH"
    assert summaries[other["account_id"]]["state"] == "running"
    assert restarted.command("pause", payload, "ctl-mismatch") == {
        "ok": False,
        "error": "RECEIPT_MISMATCH",
    }
    restarted.tick()
    after = {row["account_id"]: row for row in restarted.list()}
    assert after[account_id]["seq"] == 0
    assert after[other["account_id"]]["seq"] == 1
    assert after[other["account_id"]]["state"] == "running"


def test_control_failure_receipt_revision_mismatch_also_diagnosed(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    started = books.command("start", _payload(key, pin, name="target"), "open-target")
    account_id = started["account_id"]
    payload = {"account_id": account_id, "expected_revision": 1}
    with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
        db.execute(
            "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
            (
                "ctl-fail-mismatch",
                canonical_json(["pause", payload]),
                json.dumps(
                    {
                        "ok": False,
                        "error": "STALE_REVISION",
                        "state": "running",
                        "revision": 9,
                    }
                ),
            ),
        )
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO pending_commands VALUES (?, ?, ?, ?, ?)",
            (
                "ctl-fail-mismatch",
                canonical_json(["pause", payload]),
                "pause",
                account_id,
                canonical_json(payload),
            ),
        )
    Books(root, state, plans, clock=lambda: NOW)
    assert _faults(state)[account_id][0] == "CONTROL_RECEIPT_MISMATCH"
    with sqlite3.connect(state / "books.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM pending_commands").fetchone()[0] == 1


def test_control_receipt_ledger_unreadable_diagnosed_and_blocked(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    started = books.command("start", _payload(key, pin, name="target"), "open-target")
    account_id = started["account_id"]
    payload = {"account_id": account_id, "expected_revision": 1}
    with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
        db.execute(
            "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
            (
                "ctl-unreadable",
                canonical_json(["pause", payload]),
                json.dumps({"ok": True, "state": "paused", "revision": 2}),
            ),
        )
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO pending_commands VALUES (?, ?, ?, ?, ?)",
            (
                "ctl-unreadable",
                canonical_json(["pause", payload]),
                "pause",
                account_id,
                canonical_json(payload),
            ),
        )
    _ledger_path(state, account_id).unlink()
    restarted = Books(root, state, plans, clock=lambda: NOW)
    faults = _faults(state)
    assert faults[account_id][0] == "CONTROL_RECEIPT_MISMATCH"
    assert "unreadable" in faults[account_id][1]
    assert restarted.command("pause", payload, "ctl-unreadable") == {
        "ok": False,
        "error": "RECEIPT_MISMATCH",
    }
    with sqlite3.connect(state / "books.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM pending_commands").fetchone()[0] == 1
    detail = restarted.detail(account_id)
    assert detail["state"] == "error"
    assert detail["fault"]["code"] == "CONTROL_RECEIPT_MISMATCH"
    assert detail["fills"] == []


def test_direct_tick_one_on_faulted_account_does_not_advance(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    daily = books.command("start", _payload(key, pin), "open-daily")
    account_id = daily["account_id"]
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, ?, ?)", (account_id, 1, "2025-01-06")
        )
    restarted = Books(root, state, plans, clock=lambda: NOW)
    meta = restarted._meta(account_id)
    restarted._tick_one(meta)
    assert restarted.list()[0]["seq"] == 0
    assert _pending_rows(state) == [(account_id, 1, "2025-01-06")]
