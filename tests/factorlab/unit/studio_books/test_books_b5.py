"""B5 crash consistency, recovery and cross-process single-writer tests (real subprocesses)."""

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

import pytest

from factorlab.io.artifacts import Table, describe, publish
from factorlab.simulation.errors import SimulationError
from factorlab.six.books import Books

ROOT = Path(__file__).resolve().parents[4]
EVENTS = [
    {
        "at": "2025-01-02T14:30:00.000000Z",
        "prices": {"A": 100.0, "B": 50.0},
        "benchmark": 100.0,
    },
    {
        "at": "2025-01-03T14:30:00.000000Z",
        "prices": {"A": 110.0, "B": 50.0},
        "benchmark": 102.0,
    },
]
TARGETS = [
    {
        "at": "2025-01-01T21:00:00.000000Z",
        "target_id": "t1",
        "weights": {"A": 0.4, "B": 0.4},
    },
]


def _setup(tmp_path: Path, *, clock=None):
    root = tmp_path / "published"
    root.mkdir(parents=True)
    strategy = publish(
        root,
        kind="strategy",
        name="alpha",
        version="v1",
        tables={"example": Table({"id": "text"}, ["id"], [{"id": "S"}])},
    )
    pin = describe(strategy)["release_sha256"]
    key = "strategy/alpha/v1"
    plan = dict(
        initial_cash=100000.0,
        fee_bps=3.0,
        slippage_bps=2.0,
        benchmark="index",
        events=EVENTS,
        targets=TARGETS,
        refs={},
    )
    plans = {key: (pin, plan)}
    state = tmp_path / "private"
    books = (
        Books(root, state, plans)
        if clock is None
        else Books(root, state, plans, clock=clock)
    )
    return books, root, state, plans, key, pin


def _payload(key: str, pin: str, **overrides):
    base = dict(
        name="book-one",
        mode="replay",
        strategy=key,
        strategy_sha=pin,
        initial_cash=100000,
        symbols=["A", "B"],
        start="2025-01-01",
        end_excl="2025-01-08",
        frequency="1d",
        benchmark="index",
        fee_bps=30,
        slippage_bps=5,
    )
    base.update(overrides)
    return base


def _cfg(root: Path, state: Path, plans: dict, key: str, pin: str, **extra) -> dict:
    return {
        "root": str(root),
        "state": str(state),
        "key": key,
        "pin": pin,
        "plan": plans[key][1],
        **extra,
    }


def _spawn(cfg: dict, script: str, name: str) -> subprocess.Popen:
    path = cfg["state"] + f".{name}.json"
    Path(path).write_text(json.dumps(cfg))
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    return subprocess.Popen(
        [sys.executable, "-c", script, path],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _wait_for(path: Path, proc: subprocess.Popen, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.exists():
            return
        if proc.poll() is not None:
            break
        time.sleep(0.02)
    out, err = proc.communicate(timeout=5)
    pytest.fail(
        f"child exited before marker {path.name}: rc={proc.returncode} out={out} err={err}"
    )


def _kill_at_marker(proc: subprocess.Popen, marker: Path) -> None:
    _wait_for(marker, proc)
    os.kill(proc.pid, signal.SIGKILL)
    proc.communicate(timeout=10)
    assert proc.returncode == -signal.SIGKILL


def _table_count(state: Path, table: str) -> int:
    with sqlite3.connect(state / "books.sqlite") as db:
        return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _account_dirs(state: Path) -> list[Path]:
    return sorted(p for p in (state / "accounts").iterdir() if p.is_dir())


def test_start_sigkill_after_controller_commit_recovers_without_duplicate(tmp_path):
    _books, root, state, plans, key, pin = _setup(tmp_path)
    payload = _payload(key, pin, name="crash-start")
    marker = tmp_path / "finalize.marker"
    cfg = _cfg(root, state, plans, key, pin, payload=payload, marker=str(marker))
    script = """
import json, sys, time
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
marker = Path(cfg["marker"])
def crash(self, *args, **kwargs):
    marker.write_text("finalize")
    time.sleep(3600)
b.Books._finalize_start = crash
books = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans)
books.command("start", cfg["payload"], "cmd-start-crash")
"""
    child = _spawn(cfg, script, "start-after")
    _kill_at_marker(child, marker)
    assert _table_count(state, "pending_commands") == 1
    assert _table_count(state, "accounts") == 0
    assert _table_count(state, "commands") == 0
    (orphan_dir,) = _account_dirs(state)

    recovered = Books(root, state, plans)
    assert _table_count(state, "pending_commands") == 0
    assert _table_count(state, "accounts") == 1
    assert _table_count(state, "commands") == 1
    summaries = recovered.list()
    assert len(summaries) == 1
    account_id = summaries[0]["account_id"]
    assert account_id == orphan_dir.name
    assert summaries[0]["state"] == "running" and summaries[0]["revision"] == 1
    assert summaries[0]["seq"] == 0 and summaries[0]["event_count"] == len(EVENTS)
    assert [p.name for p in _account_dirs(state)] == [account_id]
    replay = recovered.command("start", payload, "cmd-start-crash")
    assert replay == {
        "ok": True,
        "account_id": account_id,
        "state": "running",
        "revision": 1,
    }
    assert len(recovered.list()) == 1
    assert recovered.command(
        "start", _payload(key, pin, name="other"), "cmd-start-crash"
    ) == {"ok": False, "error": "IDEMPOTENCY_CONFLICT"}
    assert recovered.detail(account_id)["fills"] == []


def test_start_sigkill_before_controller_commit_cleans_orphan_and_retry_succeeds(
    tmp_path,
):
    _books, root, state, plans, key, pin = _setup(tmp_path)
    payload = _payload(key, pin, name="partial-start")
    marker = tmp_path / "partial.marker"
    cfg = _cfg(root, state, plans, key, pin, payload=payload, marker=str(marker))
    script = """
import json, sys, time
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
marker = Path(cfg["marker"])
def crash(self, account_id, payload, command_id):
    d = self._accounts_dir / account_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "tasks.sqlite").write_bytes(b"partial")
    marker.write_text(account_id)
    time.sleep(3600)
b.Books._ensure_started = crash
books = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans)
books.command("start", cfg["payload"], "cmd-partial-crash")
"""
    child = _spawn(cfg, script, "start-before")
    _kill_at_marker(child, marker)
    partial_id = marker.read_text()
    assert [p.name for p in _account_dirs(state)] == [partial_id]
    assert _table_count(state, "pending_commands") == 1
    recovered = Books(root, state, plans)
    assert recovered.list() == []
    assert _account_dirs(state) == []
    assert _table_count(state, "pending_commands") == 0
    assert _table_count(state, "accounts") == 0
    orphan = state / "accounts" / "acct-orphan"
    orphan.mkdir()
    (orphan / "junk").write_text("x")
    Books(root, state, plans)
    assert _account_dirs(state) == []
    retry = recovered.command("start", payload, "cmd-partial-crash")
    assert retry["ok"] is True
    assert len(recovered.list()) == 1
    assert [p.name for p in _account_dirs(state)] == [retry["account_id"]]


def test_daily_sigkill_after_ledger_commit_does_not_advance_twice_same_day(tmp_path):
    _books, root, state, plans, key, pin = _setup(tmp_path)
    payload = _payload(key, pin, name="daily-crash", mode="daily")
    marker = tmp_path / "daily.marker"
    cfg = _cfg(
        root,
        state,
        plans,
        key,
        pin,
        payload=payload,
        marker=str(marker),
        now="2025-01-02T15:00:00+00:00",
    )
    script = """
import json, sys, time
from datetime import datetime
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
now = datetime.fromisoformat(cfg["now"])
marker = Path(cfg["marker"])
books = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans, clock=lambda: now)
assert books.command("start", cfg["payload"], "daily-start")["ok"]
def crash(self, account_id, day):
    marker.write_text(json.dumps({"account_id": account_id, "day": day}))
    time.sleep(3600)
b.Books._finalize_daily_advance = crash
books.tick()
"""
    child = _spawn(cfg, script, "daily-after")
    _kill_at_marker(child, marker)
    info = json.loads(marker.read_text())
    assert info["day"] == "2025-01-02"
    assert _table_count(state, "daily_pending") == 1
    now = [datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)]
    restarted = Books(root, state, plans, clock=lambda: now[0])
    assert _table_count(state, "daily_pending") == 0
    assert restarted.list()[0]["seq"] == 1
    assert restarted.list()[0]["state"] == "running"
    restarted.tick()
    assert restarted.list()[0]["seq"] == 1
    now[0] = datetime(2025, 1, 3, 15, 0, tzinfo=timezone.utc)
    restarted.tick()
    summary = restarted.list()[0]
    assert summary["seq"] == 2 and summary["state"] == "stopped"


def test_daily_sigkill_before_ledger_commit_does_not_consume_day_quota(tmp_path):
    _books, root, state, plans, key, pin = _setup(tmp_path)
    payload = _payload(key, pin, name="daily-pre-crash", mode="daily")
    marker = tmp_path / "daily-before.marker"
    cfg = _cfg(
        root,
        state,
        plans,
        key,
        pin,
        payload=payload,
        marker=str(marker),
        now="2025-01-02T15:00:00+00:00",
    )
    script = """
import json, sys, time
from datetime import datetime
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
now = datetime.fromisoformat(cfg["now"])
marker = Path(cfg["marker"])
books = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans, clock=lambda: now)
assert books.command("start", cfg["payload"], "daily-start")["ok"]
def crash(self):
    marker.write_text("tick")
    time.sleep(3600)
b.Controller.tick = crash
books.tick()
"""
    child = _spawn(cfg, script, "daily-before")
    _kill_at_marker(child, marker)
    assert _table_count(state, "daily_pending") == 1
    now = datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)
    restarted = Books(root, state, plans, clock=lambda: now)
    assert _table_count(state, "daily_pending") == 0
    account_id = restarted.list()[0]["account_id"]
    assert restarted._meta(account_id)["daily_last_day"] is None
    assert restarted.list()[0]["seq"] == 0
    restarted.tick()
    assert restarted.list()[0]["seq"] == 1


def test_daily_sigkill_before_final_auto_stop_does_not_stay_running(tmp_path):
    _books, root, state, plans, key, pin = _setup(tmp_path)
    payload = _payload(key, pin, name="daily-stop-crash", mode="daily")
    marker = tmp_path / "stop.marker"
    cfg = _cfg(root, state, plans, key, pin, payload=payload, marker=str(marker))
    script = """
import json, sys, time
from datetime import datetime, timezone
from pathlib import Path
import factorlab.six.books as b
from factorlab.simulation import SimulationAccount
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
marker = Path(cfg["marker"])
now = [datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)]
books = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans, clock=lambda: now[0])
assert books.command("start", cfg["payload"], "daily-start")["ok"]
books.tick()
now[0] = datetime(2025, 1, 3, 15, 0, tzinfo=timezone.utc)
orig = SimulationAccount.command
def crash_command(self, action, payload=None, command_id=None, **kw):
    if action == "stop" and isinstance(command_id, str) and (
        command_id.startswith("end-") or command_id.startswith("books-internal:end:")
    ):
        marker.write_text("stop")
        time.sleep(3600)
    return orig(self, action, payload, command_id, **kw)
SimulationAccount.command = crash_command
books.tick()
"""
    child = _spawn(cfg, script, "daily-stop")
    _kill_at_marker(child, marker)
    now = datetime(2025, 1, 3, 15, 0, tzinfo=timezone.utc)
    restarted = Books(root, state, plans, clock=lambda: now)
    summary = restarted.list()[0]
    assert summary["seq"] == 2 and summary["state"] == "running"
    assert _table_count(state, "daily_pending") == 0
    restarted.tick()
    final = restarted.list()[0]
    assert final["seq"] == 2 and final["state"] == "stopped"


def test_control_sigkill_after_controller_commit_keeps_global_binding_and_receipt(
    tmp_path,
):
    books, root, state, plans, key, pin = _setup(tmp_path)
    started = books.command("start", _payload(key, pin, name="ctl-book"), "start-ctl")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    marker = tmp_path / "control-after.marker"
    cfg = _cfg(
        root,
        state,
        plans,
        key,
        pin,
        payload=pause_payload,
        account_id=account_id,
        marker=str(marker),
    )
    cfg["plan"] = plans[key][1]
    script = """
import json, sys, time
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
marker = Path(cfg["marker"])
def crash(self, *args, **kwargs):
    marker.write_text("control")
    time.sleep(3600)
b.Books._finalize_control = crash
books = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans)
books.command("pause", cfg["payload"], "pause-crash")
"""
    child = _spawn(cfg, script, "control-after")
    _kill_at_marker(child, marker)
    assert books.list()[0]["state"] == "paused"
    assert books.list()[0]["revision"] == 2
    assert _table_count(state, "pending_commands") == 1
    assert books.command("start", _payload(key, pin, name="hijack"), "pause-crash") == {
        "ok": False,
        "error": "IDEMPOTENCY_CONFLICT",
    }
    assert books.command(
        "resume",
        {"account_id": account_id, "expected_revision": 2},
        "pause-crash",
    ) == {"ok": False, "error": "IDEMPOTENCY_CONFLICT"}

    recovered = Books(root, state, plans)
    assert _table_count(state, "pending_commands") == 0
    assert recovered.list()[0]["state"] == "paused"
    assert recovered.list()[0]["revision"] == 2
    expected = {"ok": True, "account_id": account_id, "state": "paused", "revision": 2}
    assert recovered.command("pause", pause_payload, "pause-crash") == expected
    assert recovered.list()[0]["revision"] == 2
    assert recovered.command("pause", pause_payload, "pause-crash") == expected


def test_control_sigkill_before_controller_commit_replays_after_restart(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    started = books.command("start", _payload(key, pin, name="ctl-book"), "start-ctl")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    marker = tmp_path / "control-before.marker"
    cfg = _cfg(
        root,
        state,
        plans,
        key,
        pin,
        payload=pause_payload,
        account_id=account_id,
        marker=str(marker),
    )
    script = """
import json, sys, time
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
marker = Path(cfg["marker"])
def crash(self, *args, **kwargs):
    marker.write_text("before")
    time.sleep(3600)
b.Controller.command = crash
books = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans)
books.command("pause", cfg["payload"], "pause-pre")
"""
    child = _spawn(cfg, script, "control-before")
    _kill_at_marker(child, marker)
    assert _table_count(state, "pending_commands") == 1
    assert books.list()[0]["state"] == "running"
    assert books.command("start", _payload(key, pin, name="hijack"), "pause-pre") == {
        "ok": False,
        "error": "IDEMPOTENCY_CONFLICT",
    }
    restarted = Books(root, state, plans)
    assert restarted.list()[0]["state"] == "running"
    assert restarted.command("pause", pause_payload, "pause-pre") == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }
    assert _table_count(state, "pending_commands") == 0
    assert restarted.list()[0]["state"] == "paused"
    assert restarted.list()[0]["revision"] == 2


def test_two_process_tick_barrier_allows_only_one_advance_and_same_day_quota(tmp_path):
    _books, root, state, plans, key, pin = _setup(tmp_path)
    daily = _payload(key, pin, name="race", mode="daily")
    seed = Books(root, state, plans)
    assert seed.command("start", daily, "race-start")["ok"]
    go = tmp_path / "go"
    inside = tmp_path / "inside"
    ready_a, ready_b = tmp_path / "ready_a", tmp_path / "ready_b"
    res_a, res_b = tmp_path / "res_a", tmp_path / "res_b"
    common = _cfg(
        root,
        state,
        plans,
        key,
        pin,
        go=str(go),
        inside=str(inside),
        delay=0.8,
    )
    script_a = """
import json, sys, time
from datetime import datetime, timezone
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
inside, go, ready, res = (Path(cfg[k]) for k in ("inside", "go", "ready", "result"))
orig = b.Books._finalize_daily_advance
def slow(self, account_id, day):
    inside.write_text("1")
    time.sleep(float(cfg["delay"]))
    return orig(self, account_id, day)
b.Books._finalize_daily_advance = slow
now = datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)
books = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans, clock=lambda: now)
ready.write_text("1")
while not go.exists():
    time.sleep(0.005)
try:
    books.tick()
    res.write_text("ok")
except b.SimulationError as exc:
    res.write_text(exc.code)
except Exception as exc:
    res.write_text(type(exc).__name__ + ":" + str(exc))
"""
    script_b = """
import json, sys, time
from datetime import datetime, timezone
from pathlib import Path
import factorlab.six.books as b
cfg = json.loads(Path(sys.argv[1]).read_text())
plans = {cfg["key"]: (cfg["pin"], cfg["plan"])}
inside, go, ready, res = (Path(cfg[k]) for k in ("inside", "go", "ready", "result"))
now = datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)
books = b.Books(Path(cfg["root"]), Path(cfg["state"]), plans, clock=lambda: now)
ready.write_text("1")
while not go.exists():
    time.sleep(0.005)
deadline = time.time() + 5.0
while not inside.exists() and time.time() < deadline:
    time.sleep(0.005)
try:
    books.tick()
    res.write_text("ok")
except b.SimulationError as exc:
    res.write_text(exc.code)
except Exception as exc:
    res.write_text(type(exc).__name__ + ":" + str(exc))
"""
    proc_a = _spawn(
        {**common, "ready": str(ready_a), "result": str(res_a)}, script_a, "race-a"
    )
    _wait_for(ready_a, proc_a)
    proc_b = _spawn(
        {**common, "ready": str(ready_b), "result": str(res_b)}, script_b, "race-b"
    )
    _wait_for(ready_b, proc_b)
    go.write_text("1")
    out_a, err_a = proc_a.communicate(timeout=30)
    out_b, err_b = proc_b.communicate(timeout=30)
    assert proc_a.returncode == 0, (out_a, err_a)
    assert proc_b.returncode == 0, (out_b, err_b)
    assert res_a.read_text() == "ok"
    assert res_b.read_text() == "STATE_LOCKED"
    summaries = {row["account_id"]: row for row in seed.list()}
    assert len(summaries) == 1
    summary = next(iter(summaries.values()))
    assert summary["seq"] == 1 and summary["state"] == "running"
    # Event 2 is tomorrow; same-day quota and due check both block it.
    now = [datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)]
    check = Books(root, state, plans, clock=lambda: now[0])
    check.tick()
    assert check.list()[0]["seq"] == 1
    now[0] = datetime(2025, 1, 3, 15, 0, tzinfo=timezone.utc)
    check.tick()
    assert check.list()[0]["seq"] == 2


def test_cross_process_writer_is_rejected_with_state_locked(tmp_path):
    books, _root, state, _plans, key, pin = _setup(tmp_path)
    lock_path = state / "books.lock"
    script = """
import fcntl, sys
fd = open(sys.argv[1], "a+")
fcntl.flock(fd, fcntl.LOCK_EX)
print("ready", flush=True)
sys.stdin.readline()
fcntl.flock(fd, fcntl.LOCK_UN)
"""
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(lock_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline().strip() == "ready"
        assert books.command("start", _payload(key, pin), "locked") == {
            "ok": False,
            "error": "STATE_LOCKED",
        }
        for call in (
            lambda: books.list(),
            lambda: books.tick(),
            lambda: books.detail("x"),
        ):
            with pytest.raises(SimulationError) as excinfo:
                call()
            assert excinfo.value.code == "STATE_LOCKED"
    finally:
        if child.stdin:
            child.stdin.write("\n")
            child.stdin.flush()
        child.wait(timeout=10)
    assert books.command("start", _payload(key, pin), "unlocked")["ok"] is True
