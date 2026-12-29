"""Senior technical-review round 1 Must Fix 1-5 regression tests."""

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


import factorlab.six.books as books_module
from factorlab.io.artifacts import Table, describe, publish
from factorlab.simulation import SimulationAccount
from factorlab.simulation.model import canonical_json
from factorlab.six.books import Books

EVENTS = [
    {"at": "2025-01-06T14:30:00.000000Z", "prices": {"X": 100.0}, "benchmark": 100.0},
    {"at": "2025-01-07T14:30:00.000000Z", "prices": {"X": 110.0}, "benchmark": 110.0},
]
TARGETS = [
    {"at": "2025-01-06T14:00:00.000000Z", "target_id": "t1", "weights": {"X": 0.5}}
]
NOW = datetime(2025, 1, 6, 21, 0, tzinfo=timezone.utc)


def _setup(tmp_path: Path, clock=None):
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
    books = Books(root, state, plans, clock=clock or (lambda: NOW))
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


def _pending_control(state: Path, account_id: str) -> list[tuple]:
    with sqlite3.connect(state / "books.sqlite") as db:
        return db.execute(
            "SELECT command_id, action, account_id FROM pending_commands WHERE action != 'start'"
        ).fetchall()


def _faults(state: Path) -> dict[str, str]:
    with sqlite3.connect(state / "books.sqlite") as db:
        return {
            row[0]: row[1]
            for row in db.execute("SELECT account_id, code FROM account_faults")
        }


def _pending_daily(state: Path) -> list[tuple]:
    with sqlite3.connect(state / "books.sqlite") as db:
        return db.execute(
            "SELECT account_id, seq, local_day FROM daily_pending"
        ).fetchall()


def _crash_after_controller(
    books: Books, action: str, payload: dict, command_id: str
) -> dict:
    def crash(*args, **kwargs):
        raise RuntimeError("simulated crash after controller commit")

    original = books._finalize_control
    books._finalize_control = crash
    try:
        try:
            books.command(action, payload, command_id)
        except RuntimeError:
            pass
        else:
            raise AssertionError("expected simulated crash")
    finally:
        books._finalize_control = original
    return {}


def test_m1_committed_control_survives_later_stop_and_original_key_replays(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    observer = Books(root, state, plans, clock=lambda: NOW)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    _crash_after_controller(books, "pause", pause_payload, "pause-A")
    assert books._meta(account_id)["daily_last_day"] is None
    by_id = {row["account_id"]: row for row in observer.list()}
    assert by_id[account_id]["state"] == "paused" and by_id[account_id]["revision"] == 2

    stopped = observer.command(
        "stop", {"account_id": account_id, "expected_revision": 2}, "stop-B"
    )
    assert stopped == {
        "ok": True,
        "account_id": account_id,
        "state": "stopped",
        "revision": 3,
    }
    replay_pause = observer.command("pause", pause_payload, "pause-A")
    assert replay_pause == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }
    assert observer.command("pause", pause_payload, "pause-A") == replay_pause
    assert (
        observer.command(
            "stop", {"account_id": account_id, "expected_revision": 2}, "stop-B"
        )
        == stopped
    )
    assert _faults(state) == {}
    assert _pending_control(state, account_id) == []
    restarted = Books(root, state, plans, clock=lambda: NOW)
    assert restarted.command("pause", pause_payload, "pause-A") == replay_pause
    assert (
        restarted.command(
            "stop", {"account_id": account_id, "expected_revision": 2}, "stop-B"
        )
        == stopped
    )
    assert {row["account_id"]: row for row in restarted.list()}[account_id][
        "state"
    ] == "stopped"


def test_m1_stale_failure_pending_does_not_poison_later_stop_or_tick(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    observer = Books(root, state, plans, clock=lambda: NOW)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    stale_payload = {"account_id": account_id, "expected_revision": 0}
    _crash_after_controller(books, "pause", stale_payload, "stale-A")

    # Existing observer B ticks: must converge stale failure first and stay healthy.
    observer.tick()
    assert _faults(state) == {}
    assert _pending_control(state, account_id) == []
    assert {row["account_id"]: row for row in observer.list()}[account_id]["seq"] == 1
    assert observer.command("pause", stale_payload, "stale-A") == {
        "ok": False,
        "error": "STALE_REVISION",
    }
    rev = {row["account_id"]: row for row in observer.list()}[account_id]["revision"]
    stopped = observer.command(
        "stop", {"account_id": account_id, "expected_revision": rev}, "stop-B"
    )
    assert stopped["ok"] is True and stopped["state"] == "stopped"
    assert _faults(state) == {}
    restarted = Books(root, state, plans, clock=lambda: NOW)
    assert restarted.command("pause", stale_payload, "stale-A") == {
        "ok": False,
        "error": "STALE_REVISION",
    }


def test_m1_uncertain_pending_control_freezes_only_account_until_original_retry(
    tmp_path,
):
    books, root, state, plans, key, pin = _setup(tmp_path)
    observer = Books(root, state, plans, clock=lambda: NOW)
    target = books.command("start", _payload(key, pin, name="target"), "open-target")
    healthy = books.command("start", _payload(key, pin, name="healthy"), "open-healthy")
    account_id = target["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO pending_commands VALUES (?, ?, ?, ?, ?)",
            (
                "pause-uncertain",
                canonical_json(["pause", pause_payload]),
                "pause",
                account_id,
                canonical_json(pause_payload),
            ),
        )
    frozen = observer.command(
        "stop", {"account_id": account_id, "expected_revision": 1}, "stop-new"
    )
    assert frozen == {"ok": False, "error": "ACCOUNT_FROZEN"}
    by_id = {row["account_id"]: row for row in observer.list()}
    assert (
        by_id[account_id]["state"] == "running" and by_id[account_id]["revision"] == 1
    )
    observer.tick()
    after = {row["account_id"]: row for row in observer.list()}
    assert after[account_id]["seq"] == 0
    assert after[healthy["account_id"]]["seq"] == 1
    resolved = observer.command("pause", pause_payload, "pause-uncertain")
    assert resolved == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }
    assert _pending_control(state, account_id) == []
    assert (
        observer.command(
            "stop", {"account_id": account_id, "expected_revision": 2}, "stop-new"
        )["state"]
        == "stopped"
    )


def test_m2_daily_fault_clears_atomically_when_ledger_restored(tmp_path):
    now = [NOW]
    books, root, state, plans, key, pin = _setup(
        tmp_path / "daily", clock=lambda: now[0]
    )
    healthy = books.command(
        "start", _payload(key, pin, name="healthy", mode="replay"), "open-healthy"
    )
    daily = books.command(
        "start", _payload(key, pin, name="daily", mode="daily"), "open-daily"
    )
    account_id = daily["account_id"]

    original_finish = books._finalize_daily_advance

    def crash(account_id, day):
        raise RuntimeError("after ledger commit")

    books._finalize_daily_advance = crash
    books.tick()
    books._finalize_daily_advance = original_finish
    ledger_name = books._meta(account_id)["ledger"]
    ledger = state / "accounts" / account_id / ledger_name
    backup = tmp_path / "ledger.backup"
    ledger.rename(backup)
    books.tick()
    summaries = {row["account_id"]: row for row in books.list()}
    assert summaries[account_id]["state"] == "error"
    assert summaries[account_id]["fault"]["code"] == "DAILY_LEDGER_UNREADABLE"
    assert _pending_daily(state) == [(account_id, 0, "2025-01-06")]
    ledger.write_bytes(backup.read_bytes())

    restarted = Books(root, state, plans, clock=lambda: now[0])
    summaries = {row["account_id"]: row for row in restarted.list()}
    assert summaries[account_id]["state"] == "running"
    assert "fault" not in summaries[account_id]
    assert restarted.detail(account_id)["state"] == "running"
    assert _pending_daily(state) == []
    assert _faults(state) == {}
    now[0] = datetime(2025, 1, 7, 21, 0, tzinfo=timezone.utc)
    restarted.tick()
    after = {row["account_id"]: row for row in restarted.list()}
    assert after[account_id]["seq"] == 2
    assert after[healthy["account_id"]]["seq"] == 2


def test_m2_control_fault_clears_atomically_when_ledger_restored(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    _crash_after_controller(books, "pause", pause_payload, "pause-A")
    ledger_name = books._meta(account_id)["ledger"]
    ledger = state / "accounts" / account_id / ledger_name
    backup = tmp_path / "ledger.backup"
    ledger.rename(backup)

    with_missing = Books(root, state, plans, clock=lambda: NOW)
    specs = {row["account_id"]: row for row in with_missing.list()}
    assert specs[account_id]["state"] == "error"
    assert specs[account_id]["fault"]["code"] == "CONTROL_RECEIPT_MISMATCH"
    assert _pending_control(state, account_id) == [("pause-A", "pause", account_id)]
    ledger.write_bytes(backup.read_bytes())

    restored = Books(root, state, plans, clock=lambda: NOW)
    specs = {row["account_id"]: row for row in restored.list()}
    assert specs[account_id]["state"] == "paused"
    assert "fault" not in specs[account_id]
    assert _pending_control(state, account_id) == []
    assert restored.command("pause", pause_payload, "pause-A") == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }


def test_m3_tick_tail_unreadable_and_overshoot_keep_pending_and_diagnose(
    tmp_path, monkeypatch
):
    books, root, state, plans, key, pin = _setup(
        tmp_path / "unreadable", clock=lambda: NOW
    )
    daily = books.command("start", _payload(key, pin, mode="daily"), "open-daily")
    account_id = daily["account_id"]
    original_status = SimulationAccount.status
    calls = []

    def stat(self):
        calls.append(1)
        if len(calls) >= 3:
            raise RuntimeError("ledger unreadable after tick")
        return original_status(self)

    with monkeypatch.context() as patch:
        patch.setattr(SimulationAccount, "status", stat)
        books.tick()
    assert len(calls) >= 3
    assert _faults(state)[account_id] == "DAILY_LEDGER_UNREADABLE"
    assert _pending_daily(state) == [(account_id, 0, "2025-01-06")]
    assert books._meta(account_id)["daily_last_day"] is None
    assert books.list()[0]["seq"] == 1
    books.tick()
    assert _pending_daily(state) == []
    assert _faults(state) == {}
    assert books._meta(account_id)["daily_last_day"] == "2025-01-06"
    books.tick()
    assert books.list()[0]["seq"] == 1

    books2, root2, state2, plans2, key2, pin2 = _setup(
        tmp_path / "overshoot", clock=lambda: NOW
    )
    daily2 = books2.command(
        "start", _payload(key2, pin2, name="d2", mode="daily"), "open-d2"
    )
    account2 = daily2["account_id"]
    original_tick = books_module.Controller.tick

    def double_tick(self):
        original_tick(self)
        original_tick(self)

    with monkeypatch.context() as patch:
        patch.setattr(books_module.Controller, "tick", double_tick)
        books2.tick()
    assert _faults(state2)[account2] == "DAILY_PENDING_DIVERGED"
    assert _pending_daily(state2) == [(account2, 0, "2025-01-06")]
    assert books2._meta(account2)["daily_last_day"] is None
    summaries = books2.list()
    assert summaries[0]["state"] == "error"
    assert summaries[0]["fault"]["code"] == "DAILY_PENDING_DIVERGED"
    books2.tick()
    assert books2.list()[0]["seq"] == 2


def test_m3_tick_tail_rollback_keeps_pending_and_diagnoses(tmp_path, monkeypatch):
    now = [NOW]
    books, root, state, plans, key, pin = _setup(tmp_path, clock=lambda: now[0])
    daily = books.command("start", _payload(key, pin, mode="daily"), "open-daily")
    account_id = daily["account_id"]
    books.tick()
    assert books.list()[0]["seq"] == 1
    now[0] = datetime(2025, 1, 7, 21, 0, tzinfo=timezone.utc)
    original_status = SimulationAccount.status
    calls = []

    def stat(self):
        calls.append(1)
        if len(calls) == 1:
            return original_status(self)
        if len(calls) == 2:
            return original_status(self)
        return {"state": "running", "seq": 0}

    with monkeypatch.context() as patch:
        patch.setattr(SimulationAccount, "status", stat)
        books._tick_one(books._meta(account_id))
    assert _faults(state)[account_id] == "DAILY_LEDGER_REGRESSION"
    assert _pending_daily(state) == [(account_id, 1, "2025-01-07")]
    assert books._meta(account_id)["daily_last_day"] == "2025-01-06"
    assert books.list()[0]["state"] == "error"


def test_m4_faulted_account_rejects_new_control_keys_but_replays_original(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    healthy = books.command("start", _payload(key, pin, name="healthy"), "open-healthy")
    Books(root, state, plans, clock=lambda: NOW)
    target = books.command("start", _payload(key, pin, name="target"), "open-target")
    account_id = target["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    _crash_after_controller(books, "pause", pause_payload, "pause-A")
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, 5, '2025-01-06')", (account_id,)
        )

    restarted = Books(root, state, plans, clock=lambda: NOW)
    assert _faults(state)[account_id] == "DAILY_LEDGER_REGRESSION"
    assert restarted.command("pause", pause_payload, "pause-A") == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }
    rejected = restarted.command(
        "stop", {"account_id": account_id, "expected_revision": 2}, "stop-new"
    )
    assert rejected == {"ok": False, "error": "ACCOUNT_FAULT"}
    by_id = {row["account_id"]: row for row in restarted.list()}
    assert by_id[account_id]["state"] == "error"
    assert by_id[account_id]["revision"] == 2
    assert _pending_daily(state) == [(account_id, 5, "2025-01-06")]
    restarted.tick()
    after = {row["account_id"]: row for row in restarted.list()}
    assert after[account_id]["seq"] == 0
    assert after[healthy["account_id"]]["seq"] == 1


def test_m5_caller_end_key_does_not_collide_with_auto_stop_and_replays(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    ledger = books._meta(account_id)["ledger"]
    end_key = "end-" + ledger
    paused = books.command(
        "pause", {"account_id": account_id, "expected_revision": 1}, end_key
    )
    assert paused == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }
    resumed = books.command(
        "resume", {"account_id": account_id, "expected_revision": 2}, "resume-1"
    )
    assert resumed["ok"] is True
    books.tick()
    books.tick()
    summary = {row["account_id"]: row for row in books.list()}[account_id]
    assert summary["state"] == "stopped" and summary["seq"] == 2
    assert (
        books.command(
            "pause", {"account_id": account_id, "expected_revision": 1}, end_key
        )
        == paused
    )

    reserved = books.command(
        "pause",
        {"account_id": account_id, "expected_revision": summary["revision"]},
        "books-internal:end:" + ledger,
    )
    assert reserved == {"ok": False, "error": "INVALID_COMMAND"}

    # Recovery of a final event that committed before the internal stop.
    daily_books, root2, state2, plans2, key2, pin2 = _setup(tmp_path / "daily")
    daily = daily_books.command(
        "start", _payload(key2, pin2, name="daily", mode="daily"), "open-daily"
    )
    ledger2 = daily_books._meta(daily["account_id"])["ledger"]
    end_key2 = "end-" + ledger2
    assert daily_books.command(
        "pause", {"account_id": daily["account_id"], "expected_revision": 1}, end_key2
    )["ok"]
    assert daily_books.command(
        "resume",
        {"account_id": daily["account_id"], "expected_revision": 2},
        "resume-d",
    )["ok"]
    now = [NOW]
    daily_reader = Books(root2, state2, plans2, clock=lambda: now[0])
    daily_reader.tick()
    assert daily_reader.list()[0]["seq"] == 1
    now[0] = datetime(2025, 1, 7, 21, 0, tzinfo=timezone.utc)
    daily_reader.tick()
    assert daily_reader.list()[0]["state"] == "stopped"
    assert daily_reader.list()[0]["seq"] == 2
    assert daily_reader.command(
        "pause", {"account_id": daily["account_id"], "expected_revision": 1}, end_key2
    ) == {
        "ok": True,
        "account_id": daily["account_id"],
        "state": "paused",
        "revision": 2,
    }


def _spawn_and_kill_control(
    tmp_path, root, state, plans, key, pin, payload, command_id, marker
):
    cfg = tmp_path / f"{command_id}.cfg.json"
    cfg.write_text(
        json.dumps(
            {
                "root": str(root),
                "state": str(state),
                "key": key,
                "pin": pin,
                "plan": plans[key][1],
                "payload": payload,
                "command_id": command_id,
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
writer = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans)
def crash(*args, **kwargs):
    marker.write_text("ready")
    time.sleep(3600)
writer._finalize_control = crash
writer.command("pause", cfg["payload"], cfg["command_id"])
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
            f"child did not reach marker: rc={proc.returncode} out={out} err={err}"
        )
    os.kill(proc.pid, signal.SIGKILL)
    proc.communicate(timeout=10)
    assert proc.returncode == -signal.SIGKILL


def test_m1_real_sigkill_pending_control_with_existing_observer(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path / "success")
    observer = Books(root, state, plans, clock=lambda: NOW)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    marker = tmp_path / "success.marker"
    _spawn_and_kill_control(
        tmp_path, root, state, plans, key, pin, pause_payload, "pause-A", marker
    )
    stopped = observer.command(
        "stop", {"account_id": account_id, "expected_revision": 2}, "stop-B"
    )
    assert stopped == {
        "ok": True,
        "account_id": account_id,
        "state": "stopped",
        "revision": 3,
    }
    assert observer.command("pause", pause_payload, "pause-A") == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }
    assert _faults(state) == {}
    assert _pending_control(state, account_id) == []

    books2, root2, state2, plans2, key2, pin2 = _setup(tmp_path / "stale")
    observer2 = Books(root2, state2, plans2, clock=lambda: NOW)
    started2 = books2.command("start", _payload(key2, pin2, name="stale"), "open")
    account2 = started2["account_id"]
    stale_payload = {"account_id": account2, "expected_revision": 0}
    marker2 = tmp_path / "stale.marker"
    _spawn_and_kill_control(
        tmp_path, root2, state2, plans2, key2, pin2, stale_payload, "stale-A", marker2
    )
    observer2.tick()
    assert _faults(state2) == {}
    assert _pending_control(state2, account2) == []
    assert {row["account_id"]: row for row in observer2.list()}[account2]["seq"] == 1
    assert observer2.command("pause", stale_payload, "stale-A") == {
        "ok": False,
        "error": "STALE_REVISION",
    }


def test_m1_pending_retry_convergence_and_faulted_detail_paths(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path / "retry")
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    _crash_after_controller(books, "pause", pause_payload, "pause-A")
    assert books.command("pause", pause_payload, "pause-A") == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }
    assert _pending_control(state, account_id) == []

    books2, root2, state2, plans2, key2, pin2 = _setup(tmp_path / "blocked")
    started2 = books2.command("start", _payload(key2, pin2, name="blocked"), "open")
    account2 = started2["account_id"]
    payload2 = {"account_id": account2, "expected_revision": 1}
    with sqlite3.connect(state2 / "books.sqlite") as db:
        db.execute("INSERT INTO daily_pending VALUES (?, 5, '2025-01-06')", (account2,))
        db.execute(
            "INSERT INTO pending_commands VALUES (?, ?, ?, ?, ?)",
            (
                "pause-blocked",
                canonical_json(["pause", payload2]),
                "pause",
                account2,
                canonical_json(payload2),
            ),
        )
    restarted = Books(root2, state2, plans2, clock=lambda: NOW)
    assert _faults(state2)[account2] == "DAILY_LEDGER_REGRESSION"
    assert restarted.command("pause", payload2, "pause-blocked") == {
        "ok": False,
        "error": "ACCOUNT_FAULT",
    }
    assert _pending_control(state2, account2) == [("pause-blocked", "pause", account2)]
    detail = restarted.detail(account2)
    assert detail["state"] == "error"
    assert detail["fault"]["code"] == "DAILY_LEDGER_REGRESSION"
    assert "positions" in detail and "nav_history" in detail
