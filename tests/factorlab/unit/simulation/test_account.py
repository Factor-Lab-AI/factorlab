"""Unit tests for the L5 SQLite-backed rolling account, commands, recovery and idempotency."""
from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import time

import pytest

from factorlab.simulation.account import SimulationAccount
from factorlab.simulation.errors import SimulationError

T0 = "2026-01-02T21:00:00Z"
T1 = "2026-01-05T14:30:00Z"
T2 = "2026-01-06T14:30:00Z"
T3 = "2026-01-07T14:30:00Z"
T4 = "2026-01-08T14:30:00Z"


class Boom(RuntimeError):
    pass


def _start(account, *, initial_cash=1000.0, command_id="cmd-start", **extra):
    payload = {"initial_cash": initial_cash, "fee_bps": 0.0, "slippage_bps": 0.0}
    payload.update(extra)
    return account.command("start", payload, command_id)


def _connect(path):
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def test_create_status_start_and_ledger_tables(tmp_path):
    path = tmp_path / "ledger.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-1")
    status = acct.status()
    assert status["account_id"] == "acc-1"
    assert status["state"] == "created"
    assert status["revision"] == 0
    assert status["seq"] == 0
    assert status["cash"] is None
    assert status["initial_cash"] is None
    assert status["positions"] == {}
    assert status["pending_targets"] == []

    receipt = _start(
        acct,
        initial_cash=1000.0,
        fee_bps=20.0,
        benchmark="DEMO",
        start="2026-01-01",
        end_excl="2026-02-01",
        frequency="1d",
        strategy="/secret/path/strategy.py",
    )
    assert receipt["ok"] is True
    assert receipt["command_id"] == "cmd-start"
    assert receipt["action"] == "start"
    assert receipt["state"] == "running"
    assert receipt["revision"] == 1
    assert receipt["status"]["state"] == "running"
    assert receipt["status"]["revision"] == 1

    status = acct.status()
    assert status["state"] == "running"
    assert status["revision"] == 1
    assert status["seq"] == 0
    assert status["initial_cash"] == pytest.approx(1000.0)
    assert status["cash"] == pytest.approx(1000.0)
    assert status["nav"] == pytest.approx(1000.0)
    assert status["total_return"] == pytest.approx(0.0)
    assert status["config"]["fee_bps"] == pytest.approx(20.0)
    assert status["config"]["benchmark"] == "DEMO"
    assert "strategy" not in status["config"]
    assert "/secret" not in json.dumps(status)
    assert status["checkpoint_seq"] == 0

    conn = _connect(path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        required = {
            "account",
            "event",
            "orders",
            "fill",
            "cash_flow",
            "position",
            "nav",
            "benchmark",
            "checkpoint",
        }
        assert required.issubset(tables)
        checkpoints = conn.execute("SELECT seq, status FROM checkpoint ORDER BY seq").fetchall()
        assert checkpoints == [(0, "running")]
    finally:
        conn.close()


def test_state_machine_transitions_and_invalid_transitions(tmp_path):
    path = tmp_path / "ledger.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-1")
    assert acct.command("pause", {}, "cmd-pause-early")["ok"] is False
    assert acct.command("pause", {}, "cmd-pause-early")["error"] == "INVALID_TRANSITION"
    assert acct.status()["revision"] == 0
    assert _start(acct)["state"] == "running"

    paused = acct.command("pause", {}, "cmd-pause", expected_revision=1)
    assert paused["ok"] is True
    assert paused["state"] == "paused"
    assert paused["revision"] == 2

    stale = acct.command("resume", {}, "cmd-resume-stale", expected_revision=1)
    assert stale == {
        "ok": False,
        "error": "STALE_REVISION",
        "command_id": "cmd-resume-stale",
        "action": "resume",
        "state": "paused",
        "revision": 2,
        "detail": "expected_revision does not match current revision",
    }
    assert acct.status()["state"] == "paused"
    assert acct.status()["revision"] == 2

    resumed = acct.command("resume", {}, "cmd-resume", expected_revision=2)
    assert resumed["ok"] is True
    assert resumed["state"] == "running"
    assert resumed["revision"] == 3

    invalid = acct.command("resume", {}, "cmd-resume-again")
    assert invalid["ok"] is False
    assert invalid["error"] == "INVALID_TRANSITION"
    assert acct.status()["revision"] == 3

    # Repeating an accepted command id returns its stored original receipt and changes nothing.
    repeat_paused = acct.command("pause", {}, "cmd-pause", expected_revision=1)
    assert repeat_paused == paused
    assert acct.status()["state"] == "running"
    assert acct.status()["revision"] == 3

    stopped = acct.command("stop", {}, "cmd-stop", expected_revision=3)
    assert stopped["ok"] is True
    assert stopped["state"] == "stopped"
    assert stopped["revision"] == 4
    for command_id, action in [("cmd-stop-2", "stop"), ("cmd-pause-2", "pause"), ("cmd-start-2", "start")]:
        result = acct.command(action, {}, command_id)
        assert result["ok"] is False
        assert result["error"] == "INVALID_TRANSITION"
    assert acct.status()["state"] == "stopped"
    assert acct.status()["revision"] == 4
    assert acct.status()["cash"] == pytest.approx(1000.0)

    unknown = acct.command("explode", {}, "cmd-unknown")
    assert unknown["ok"] is False
    assert unknown["error"] == "INVALID_ACTION"
    assert acct.status()["revision"] == 4


def test_command_idempotency_conflict_and_invalid_payloads(tmp_path):
    path = tmp_path / "ledger.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-1")
    missing = acct.command("start", {"fee_bps": 1.0}, "cmd-bad-1")
    assert missing["ok"] is False
    assert missing["error"] == "INVALID_PAYLOAD"
    negative = acct.command("start", {"initial_cash": 1000.0, "fee_bps": -1.0}, "cmd-bad-2")
    assert negative["ok"] is False
    assert negative["error"] == "INVALID_PAYLOAD"
    no_key = acct.command("start", {"initial_cash": 1000.0}, "")
    assert no_key["ok"] is False
    assert no_key["error"] == "INVALID_PAYLOAD"
    assert acct.status()["state"] == "created"
    assert acct.status()["revision"] == 0

    first = _start(acct, initial_cash=1000.0)
    replay = _start(acct, initial_cash=1000.0)
    assert replay == first
    assert acct.status()["revision"] == 1

    conflict_payload = _start(acct, initial_cash=2000.0)
    assert conflict_payload["ok"] is False
    assert conflict_payload["error"] == "IDEMPOTENCY_CONFLICT"
    conflict_action = acct.command("pause", {"initial_cash": 1000.0}, "cmd-start")
    assert conflict_action["ok"] is False
    assert conflict_action["error"] == "IDEMPOTENCY_CONFLICT"
    assert acct.status()["state"] == "running"
    assert acct.status()["revision"] == 1
    assert acct.status()["initial_cash"] == pytest.approx(1000.0)


def test_submit_target_idempotency_conflict_and_validation(tmp_path):
    path = tmp_path / "ledger.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-1")
    assert acct.submit_target({"at": T0, "weights": {"A": 0.5}})["ok"] is False
    _start(acct)

    target = {"at": T0, "weights": {"A": 0.5}, "target_id": "tg-1"}
    first = acct.submit_target(target)
    assert first["ok"] is True
    assert first["target_id"] == "tg-1"
    assert first["revision"] == 2
    assert len(acct.status()["pending_targets"]) == 1

    again = acct.submit_target(target)
    assert again == first
    assert acct.status()["revision"] == 2
    assert len(acct.status()["pending_targets"]) == 1

    same_id_diff = acct.submit_target(
        {"at": T0, "weights": {"A": 0.4}, "target_id": "tg-1"}
    )
    assert same_id_diff["ok"] is False
    assert same_id_diff["error"] == "TARGET_CONFLICT"
    same_at_diff = acct.submit_target(
        {"at": T0, "weights": {"A": 0.4}, "target_id": "tg-2"}
    )
    assert same_at_diff["ok"] is False
    assert same_at_diff["error"] == "TARGET_CONFLICT"
    invalid = acct.submit_target({"at": T0, "weights": {"A": 1.5}, "target_id": "tg-3"})
    assert invalid["ok"] is False
    assert invalid["error"] == "INVALID_TARGET"
    assert acct.status()["revision"] == 2
    assert len(acct.status()["pending_targets"]) == 1


def test_process_event_ledger_rows_idempotency_and_conflicts(tmp_path):
    path = tmp_path / "ledger.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-1")
    _start(acct, initial_cash=1000.0, fee_bps=20.0, benchmark="DEMO")
    acct.submit_target({"at": T0, "weights": {"A": 0.5}, "target_id": "tg-1"})

    event1 = {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0}
    out1 = acct.process_event(event1)
    assert out1["ok"] is True
    assert out1["seq"] == 1
    assert out1["at"] == T1
    assert out1["event_id"] == T1
    assert out1["revision"] == 3
    assert out1["cash"] == pytest.approx(499.0)
    assert out1["nav"]["nav"] == pytest.approx(999.0)
    assert len(out1["fills"]) == 1
    fill = out1["fills"][0]
    assert fill["sid"] == "A"
    assert fill["side"] == "buy"
    assert fill["quantity"] == pytest.approx(5.0)
    assert fill["price"] == pytest.approx(100.0)
    assert fill["fee"] == pytest.approx(1.0)
    assert fill["target_id"] == "tg-1"
    assert fill["order_id"] == out1["orders"][0]["order_id"]
    assert out1["orders"][0]["status"] == "filled"

    duplicate = acct.process_event(dict(event1))
    assert duplicate == out1
    assert acct.status()["revision"] == 3
    assert len(acct.fills()) == 1
    assert len(acct.events()) == 1

    with pytest.raises(SimulationError) as excinfo:
        acct.process_event({"at": T1, "prices": {"A": 100.0}, "benchmark": 101.0})
    assert excinfo.value.code == "EVENT_CONFLICT"

    with pytest.raises(SimulationError) as excinfo:
        acct.process_event({"at": T0, "prices": {"A": 100.0}})
    assert excinfo.value.code == "EVENTS_NOT_ASCENDING"

    with pytest.raises(SimulationError) as excinfo:
        acct.process_event({"at": T2, "prices": {"A": -1.0}})
    assert excinfo.value.code == "INVALID_EVENT"
    with pytest.raises(SimulationError) as excinfo:
        acct.process_event({"at": T2})
    assert excinfo.value.code == "INVALID_EVENT"

    event2 = {"at": T2, "prices": {"A": 110.0}, "benchmark": 105.0}
    out2 = acct.process_event(event2)
    assert out2["seq"] == 2
    assert out2["revision"] == 4
    assert out2["cash"] == pytest.approx(499.0)
    assert out2["nav"]["nav"] == pytest.approx(1049.0)

    status = acct.status()
    assert status["seq"] == 2
    assert status["revision"] == 4
    assert status["cash"] == pytest.approx(499.0)
    assert status["nav"] == pytest.approx(1049.0)
    assert status["total_return"] == pytest.approx(0.049)
    assert status["positions"]["A"]["quantity"] == pytest.approx(5.0)
    assert status["positions"]["A"]["last_price"] == pytest.approx(110.0)
    assert status["positions"]["A"]["market_value"] == pytest.approx(550.0)
    assert status["positions"]["A"]["stale"] is False

    fills = acct.fills()
    assert len(fills) == 1
    assert fills[0]["sid"] == "A" and fills[0]["fee"] == pytest.approx(1.0)
    orders = acct.orders()
    assert len(orders) == 1 and orders[0]["status"] == "filled"
    flows = acct.cash_flows()
    assert [(row["kind"], row["amount"]) for row in flows] == [
        ("trade", pytest.approx(-500.0)),
        ("fee", pytest.approx(-1.0)),
    ]
    assert 1000.0 + sum(row["amount"] for row in flows) == pytest.approx(status["cash"])
    nav_rows = acct.nav()
    assert [row["seq"] for row in nav_rows] == [1, 2]
    assert [row["nav"] for row in nav_rows] == pytest.approx([999.0, 1049.0])
    assert nav_rows[0]["stale"] == []
    benchmark_rows = acct.benchmark()
    assert [(row["seq"], row["value"]) for row in benchmark_rows] == [
        (1, pytest.approx(100.0)),
        (2, pytest.approx(105.0)),
    ]
    assert acct.events()[1]["result"]["nav"]["nav"] == pytest.approx(1049.0)

    conn = _connect(path)
    try:
        checkpoints = conn.execute("SELECT seq, status, revision FROM checkpoint ORDER BY seq").fetchall()
        assert checkpoints == [(0, "running", 2), (1, "running", 3), (2, "running", 4)]
    finally:
        conn.close()


def test_pause_blocks_events_and_resume_continues(tmp_path):
    path = tmp_path / "ledger.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-1")
    _start(acct)
    acct.submit_target({"at": T0, "weights": {"A": 0.5}})
    acct.process_event({"at": T1, "prices": {"A": 100.0}})
    paused = acct.command("pause", {}, "cmd-pause")
    assert paused["state"] == "paused"
    with pytest.raises(SimulationError) as excinfo:
        acct.process_event({"at": T2, "prices": {"A": 110.0}})
    assert excinfo.value.code == "INVALID_STATE"
    assert acct.status()["seq"] == 1
    assert acct.status()["state"] == "paused"
    resumed = acct.command("resume", {}, "cmd-resume")
    assert resumed["state"] == "running"
    out = acct.process_event({"at": T2, "prices": {"A": 110.0}})
    assert out["seq"] == 2
    assert out["nav"]["nav"] == pytest.approx(1050.0)


def test_event_time_range_enforced_when_configured(tmp_path):
    path = tmp_path / "ledger.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-1")
    _start(acct, start="2026-01-05", end_excl="2026-01-07")
    for bad_at in ("2026-01-04T14:30:00Z", "2026-01-07T00:00:00Z", "2026-01-07T14:30:00Z"):
        with pytest.raises(SimulationError) as excinfo:
            acct.process_event({"at": bad_at, "prices": {"A": 100.0}})
        assert excinfo.value.code == "EVENT_OUT_OF_RANGE"
    out = acct.process_event({"at": T2, "prices": {"A": 100.0}})
    assert out["seq"] == 1
    with pytest.raises(SimulationError) as excinfo:
        acct.process_event({"at": T3, "prices": {"A": 100.0}})
    assert excinfo.value.code == "EVENT_OUT_OF_RANGE"


def test_open_reopen_continues_identically_to_uninterrupted(tmp_path):
    events = [
        {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0},
        {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0},
        {"at": T3, "prices": {"A": 105.0}, "benchmark": 101.0},
    ]
    path_a = tmp_path / "a.sqlite"
    acct_a = SimulationAccount.create(path_a, account_id="acc-same")
    _start(acct_a, initial_cash=1000.0, fee_bps=20.0)
    acct_a.submit_target({"at": T0, "weights": {"A": 0.5}, "target_id": "t0"})
    acct_a.process_event(events[0])
    acct_a.submit_target({"at": T1, "weights": {}, "target_id": "t1"})
    acct_a.process_event(events[1])
    acct_a.process_event(events[2])

    path_b = tmp_path / "b.sqlite"
    acct_b = SimulationAccount.create(path_b, account_id="acc-same")
    _start(acct_b, initial_cash=1000.0, fee_bps=20.0)
    acct_b.submit_target({"at": T0, "weights": {"A": 0.5}, "target_id": "t0"})
    acct_b.process_event(events[0])
    reopened = SimulationAccount.open(path_b)
    assert reopened.status() == acct_b.status()
    reopened.submit_target({"at": T1, "weights": {}, "target_id": "t1"})
    reopened.process_event(events[1])
    reopened.process_event(events[2])

    assert reopened.status() == acct_a.status()
    assert reopened.events() == acct_a.events()
    assert reopened.orders() == acct_a.orders()
    assert reopened.fills() == acct_a.fills()
    assert reopened.cash_flows() == acct_a.cash_flows()
    assert reopened.nav() == acct_a.nav()
    assert reopened.benchmark() == acct_a.benchmark()
    assert reopened.positions() == acct_a.positions()


def test_stop_keeps_ledger_and_optional_liquidation(tmp_path):
    path = tmp_path / "ledger.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-1")
    _start(acct, initial_cash=1000.0, fee_bps=20.0, liquidate_on_stop=True)
    acct.submit_target({"at": T0, "weights": {"A": 0.5}})
    acct.process_event({"at": T1, "prices": {"A": 100.0}})
    assert acct.status()["positions"]["A"]["quantity"] == pytest.approx(5.0)
    stopped = acct.command("stop", {}, "cmd-stop")
    assert stopped["ok"] is True
    status = acct.status()
    assert status["state"] == "stopped"
    assert status["positions"] == {}
    assert status["seq"] == 2
    assert status["cash"] == pytest.approx(499.0 + 500.0 - 1.0)
    assert status["nav"] == pytest.approx(998.0)
    fills = acct.fills()
    assert len(fills) == 2
    assert fills[1]["side"] == "sell"
    assert fills[1]["quantity"] == pytest.approx(5.0)
    assert fills[1]["fee"] == pytest.approx(1.0)
    flows = acct.cash_flows()
    assert 1000.0 + sum(row["amount"] for row in flows) == pytest.approx(status["cash"])
    events = acct.events()
    assert len(events) == 2
    assert events[1]["event_id"] == "stop:2"
    assert acct.nav()[-1]["nav"] == pytest.approx(998.0)
    # Stopped account cannot accept events or targets.
    with pytest.raises(SimulationError) as excinfo:
        acct.process_event({"at": T2, "prices": {"A": 100.0}})
    assert excinfo.value.code == "INVALID_STATE"
    target_after = acct.submit_target({"at": T2, "weights": {}, "target_id": "late"})
    assert target_after["ok"] is False
    reopened = SimulationAccount.open(path)
    assert reopened.status() == status
    assert reopened.fills() == fills

    path2 = tmp_path / "keep.sqlite"
    keep = SimulationAccount.create(path2, account_id="acc-2")
    _start(keep, initial_cash=1000.0, liquidate_on_stop=False)
    keep.submit_target({"at": T0, "weights": {"A": 0.5}})
    keep.process_event({"at": T1, "prices": {"A": 100.0}})
    keep.command("stop", {}, "cmd-stop")
    keep_status = keep.status()
    assert keep_status["state"] == "stopped"
    assert keep_status["positions"]["A"]["quantity"] == pytest.approx(5.0)
    assert len(keep.fills()) == 1
    assert keep_status["seq"] == 1


def _sequence_setup(path, *, fault_hook=None):
    acct = SimulationAccount.create(path, account_id="acc-fault", fault_hook=fault_hook)
    assert _start(acct, initial_cash=1000.0, fee_bps=20.0, command_id="s1")["ok"] is True
    assert acct.submit_target({"at": T0, "weights": {"A": 0.5}, "target_id": "t0"})["ok"] is True
    e1 = {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0}
    e2 = {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0}
    e3 = {"at": T3, "prices": {"A": 105.0}, "benchmark": 101.0}
    acct.process_event(e1)
    assert acct.submit_target({"at": T1, "weights": {}, "target_id": "t1"})["ok"] is True
    return acct, [e1, e2, e3]


def _assert_same_ledger(left: SimulationAccount, right: SimulationAccount):
    assert left.status() == right.status()
    assert left.events() == right.events()
    assert left.orders() == right.orders()
    assert left.fills() == right.fills()
    assert left.cash_flows() == right.cash_flows()
    assert left.nav() == right.nav()
    assert left.benchmark() == right.benchmark()
    assert left.positions() == right.positions()


@pytest.mark.parametrize(
    "stage",
    ["before_match", "after_match", "before_checkpoint", "before_commit"],
)
def test_crash_before_commit_rolls_back_and_retry_matches_uninterrupted(tmp_path, stage):
    path_good = tmp_path / "good.sqlite"
    good, events = _sequence_setup(path_good)
    good.process_event(events[1])
    good.process_event(events[2])

    path = tmp_path / f"fault-{stage}.sqlite"
    acct, _ = _sequence_setup(path)
    fired = {"count": 0}

    def hook(name):
        if name == stage and fired["count"] == 0:
            fired["count"] += 1
            raise Boom(name)

    hooked = SimulationAccount.open(path, fault_hook=hook)
    with pytest.raises(Boom):
        hooked.process_event(events[1])
    assert fired["count"] == 1

    reopened = SimulationAccount.open(path)
    assert reopened.status()["seq"] == 1
    assert reopened.status()["state"] == "running"
    assert len(reopened.fills()) == 1
    result2 = reopened.process_event(events[1])
    assert result2["seq"] == 2
    reopened.process_event(events[2])
    _assert_same_ledger(reopened, good)


def test_crash_after_commit_persists_and_retry_deduplicates(tmp_path):
    path_good = tmp_path / "good.sqlite"
    good, events = _sequence_setup(path_good)
    good.process_event(events[1])
    good.process_event(events[2])

    path = tmp_path / "fault-after-commit.sqlite"
    acct, _ = _sequence_setup(path)
    fired = {"count": 0}

    def hook(name):
        if name == "after_commit" and fired["count"] == 0:
            fired["count"] += 1
            raise Boom(name)

    hooked = SimulationAccount.open(path, fault_hook=hook)
    with pytest.raises(Boom):
        hooked.process_event(events[1])
    assert fired["count"] == 1

    reopened = SimulationAccount.open(path)
    assert reopened.status()["seq"] == 2
    assert len(reopened.fills()) == 2
    replay = reopened.process_event(events[1])
    assert replay["seq"] == 2
    assert len(reopened.fills()) == 2
    reopened.process_event(events[2])
    _assert_same_ledger(reopened, good)


def test_crash_around_command_commit_is_idempotent(tmp_path):
    path = tmp_path / "cmd-before.sqlite"
    fired = {"count": 0}

    def hook_before(name):
        if name == "before_commit" and fired["count"] == 0:
            fired["count"] += 1
            raise Boom(name)

    acct = SimulationAccount.create(path, account_id="acc-cmd", fault_hook=hook_before)
    with pytest.raises(Boom):
        _start(acct, command_id="cmd-start")
    reopened = SimulationAccount.open(path)
    assert reopened.status()["state"] == "created"
    assert reopened.status()["revision"] == 0
    assert _start(reopened, command_id="cmd-start")["state"] == "running"
    assert reopened.status()["revision"] == 1

    path2 = tmp_path / "cmd-after.sqlite"
    fired2 = {"count": 0}
    armed = {"value": False}

    def hook_after(name):
        if name == "after_commit" and armed["value"] and fired2["count"] == 0:
            fired2["count"] += 1
            raise Boom(name)

    acct2 = SimulationAccount.create(path2, account_id="acc-cmd2", fault_hook=hook_after)
    assert _start(acct2, command_id="cmd-start")["ok"] is True
    armed["value"] = True
    with pytest.raises(Boom):
        acct2.command("pause", {}, "cmd-pause")
    reopened2 = SimulationAccount.open(path2)
    assert reopened2.status()["state"] == "paused"
    assert reopened2.status()["revision"] == 2
    receipt = reopened2.command("pause", {}, "cmd-pause")
    assert receipt["ok"] is True
    assert receipt["state"] == "paused"
    assert reopened2.status()["revision"] == 2


def test_failed_checkpoint_validation_does_not_overwrite_valid_checkpoint(tmp_path):
    path = tmp_path / "checkpoint.sqlite"
    acct, events = _sequence_setup(path)
    acct.process_event(events[1])

    conn = _connect(path)
    try:
        before = conn.execute(
            "SELECT seq, state_json, state_sha256, revision, status FROM checkpoint ORDER BY seq"
        ).fetchall()
    finally:
        conn.close()
    assert [row[0] for row in before] == [0, 1, 2]

    fired = {"count": 0}

    def hook(name):
        if name == "before_checkpoint" and fired["count"] == 0:
            fired["count"] += 1
            raise Boom(name)

    hooked = SimulationAccount.open(path, fault_hook=hook)
    with pytest.raises(Boom):
        hooked.process_event(events[2])

    conn = _connect(path)
    try:
        after = conn.execute(
            "SELECT seq, state_json, state_sha256, revision, status FROM checkpoint ORDER BY seq"
        ).fetchall()
        event_count = conn.execute("SELECT COUNT(*) FROM event").fetchone()[0]
    finally:
        conn.close()
    assert after == before
    assert event_count == 2
    reopened = SimulationAccount.open(path)
    assert reopened.status()["seq"] == 2
    assert reopened.status()["state"] == "running"
    assert reopened.process_event(events[2])["seq"] == 3


def test_corrupt_account_state_recovers_from_valid_checkpoint_as_paused(tmp_path):
    path = tmp_path / "corrupt-state.sqlite"
    acct, events = _sequence_setup(path)
    acct.process_event(events[1])
    expected_nav = acct.status()["nav"]
    expected_revision = acct.status()["revision"]
    conn = _connect(path)
    try:
        conn.execute(
            "UPDATE account SET kernel_json = ?, kernel_sha256 = ?",
            ('{"cash":999999}', "0" * 64),
        )
        conn.commit()
    finally:
        conn.close()

    recovered = SimulationAccount.open(path)
    status = recovered.status()
    assert status["state"] == "paused"
    assert status["seq"] == 2
    assert status["nav"] == pytest.approx(expected_nav)
    assert status["revision"] == expected_revision + 1
    assert len(recovered.fills()) == 2
    resumed = recovered.command("resume", {}, "cmd-resume", expected_revision=status["revision"])
    assert resumed["state"] == "running"
    out = recovered.process_event(events[2])
    assert out["seq"] == 3
    conn = _connect(path)
    try:
        flows = conn.execute("SELECT COALESCE(SUM(amount),0) FROM cash_flow").fetchone()[0]
        cash = json.loads(
            conn.execute("SELECT kernel_json FROM account").fetchone()[0]
        )["cash"]
    finally:
        conn.close()
    assert 1000.0 + flows == pytest.approx(cash)


def test_corrupt_account_and_checkpoint_raises_checkpoint_invalid(tmp_path):
    path = tmp_path / "invalid.sqlite"
    acct, events = _sequence_setup(path)
    acct.process_event(events[1])
    conn = _connect(path)
    try:
        conn.execute("UPDATE account SET kernel_json = '{\"broken\":1}'")
        conn.execute("UPDATE checkpoint SET state_sha256 = 'bad' WHERE seq = 2")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(SimulationError) as excinfo:
        SimulationAccount.open(path)
    assert excinfo.value.code == "CHECKPOINT_INVALID"


def test_corrupt_checkpoint_repaired_from_valid_account_state(tmp_path):
    path = tmp_path / "repair.sqlite"
    acct, events = _sequence_setup(path)
    acct.process_event(events[1])
    conn = _connect(path)
    try:
        good_sha = conn.execute("SELECT state_sha256 FROM checkpoint WHERE seq = 2").fetchone()[0]
        conn.execute("UPDATE checkpoint SET state_sha256 = 'bad' WHERE seq = 2")
        conn.commit()
    finally:
        conn.close()
    reopened = SimulationAccount.open(path)
    assert reopened.status()["seq"] == 2
    assert reopened.status()["state"] == "running"
    conn = _connect(path)
    try:
        repaired = conn.execute("SELECT state_sha256 FROM checkpoint WHERE seq = 2").fetchone()[0]
    finally:
        conn.close()
    assert repaired == good_sha


def test_backup_copy_to_new_directory_is_independent_and_resumable(tmp_path):
    path = tmp_path / "original.sqlite"
    acct, events = _sequence_setup(path)
    acct.process_event(events[1])
    backup_dir = tmp_path / "backup"
    backup_dir.mkdir()
    backup_path = backup_dir / "copy.sqlite"
    shutil.copyfile(path, backup_path)

    restored = SimulationAccount.open(backup_path)
    assert restored.status() == acct.status()
    assert restored.fills() == acct.fills()
    assert restored.nav() == acct.nav()

    out_original = acct.process_event(events[2])
    out_restored = restored.process_event(events[2])
    assert out_restored == out_original
    _assert_same_ledger(restored, acct)


def test_create_open_errors(tmp_path):
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(SimulationError) as excinfo:
        SimulationAccount.open(missing)
    assert excinfo.value.code == "ACCOUNT_NOT_FOUND"
    assert not missing.exists()

    path = tmp_path / "exists.sqlite"
    SimulationAccount.create(path, account_id="acc-1")
    with pytest.raises(SimulationError) as excinfo:
        SimulationAccount.create(path, account_id="acc-2")
    assert excinfo.value.code == "ACCOUNT_EXISTS"


def test_concurrent_reader_sees_only_complete_snapshots(tmp_path):
    path = tmp_path / "concurrent.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-concurrent")
    _start(acct, initial_cash=1000.0, fee_bps=10.0, command_id="s")
    event_count = 40
    for index in range(1, event_count + 1):
        weights = {"A": 0.5} if index % 2 else {"A": 0.3, "B": 0.2}
        receipt = acct.submit_target(
            {
                "at": f"2026-03-{index:02d}T09:00:00Z",
                "weights": weights,
                "target_id": f"tg-{index}",
            }
        )
        assert receipt["ok"] is True
    events = [
        {
            "at": f"2026-03-{index:02d}T10:00:00Z",
            "prices": {"A": 100.0 + index, "B": 50.0 + index},
            "benchmark": 100.0 + index,
        }
        for index in range(1, event_count + 1)
    ]
    violations: list[tuple] = []
    writer_errors: list[BaseException] = []
    observations = {"count": 0}
    done = threading.Event()

    def writer():
        try:
            for event in events:
                acct.process_event(event)
                time.sleep(0.002)
        except BaseException as exc:  # pragma: no cover - surfaced via assertion
            writer_errors.append(exc)
        finally:
            done.set()

    def reader():
        conn = sqlite3.connect(
            f"file:{path}?mode=ro", uri=True, timeout=5.0, isolation_level=None
        )
        conn.execute("PRAGMA busy_timeout = 5000")
        try:
            while not done.is_set():
                try:
                    conn.execute("BEGIN")
                    row = conn.execute(
                        "SELECT status, revision, seq, kernel_json FROM account"
                    ).fetchone()
                    ev_count = conn.execute("SELECT COUNT(*) FROM event").fetchone()[0]
                    nav_count = conn.execute("SELECT COUNT(*) FROM nav").fetchone()[0]
                    flow_sum = conn.execute(
                        "SELECT COALESCE(SUM(amount),0) FROM cash_flow"
                    ).fetchone()[0]
                    conn.execute("COMMIT")
                except sqlite3.OperationalError:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.OperationalError:
                        pass
                    continue
                observations["count"] += 1
                if row[2] != ev_count or row[2] != nav_count:
                    violations.append(("counts", row[2], ev_count, nav_count))
                kernel = json.loads(row[3])
                if abs(kernel["cash"] - (1000.0 + flow_sum)) > 1e-6:
                    violations.append(("cash", kernel["cash"], flow_sum))
                time.sleep(0.0005)
        finally:
            conn.close()

    writer_thread = threading.Thread(target=writer)
    reader_thread = threading.Thread(target=reader)
    writer_thread.start()
    reader_thread.start()
    writer_thread.join(timeout=30)
    done.set()
    reader_thread.join(timeout=10)
    assert writer_errors == []
    assert violations == []
    assert observations["count"] > 0
    final = acct.status()
    assert final["seq"] == event_count
    flows = acct.cash_flows()
    assert 1000.0 + sum(row["amount"] for row in flows) == pytest.approx(final["cash"])


def test_account_corporate_actions_and_pending_settlement_persist(tmp_path):
    path = tmp_path / "corp.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-corp")
    _start(acct, initial_cash=1000.0)
    acct.submit_target({"at": T0, "weights": {"A": 0.5}})
    out1 = acct.process_event({"at": T1, "prices": {"A": 100.0}})
    assert out1["fills"][0]["quantity"] == pytest.approx(5.0)
    out2 = acct.process_event(
        {"at": T2, "prices": {"A": 55.0}, "splits": {"A": 2.0}, "dividends": {"A": 1.0}}
    )
    kinds = [action["kind"] for action in out2["corporate_actions"]]
    assert kinds == ["split", "dividend"]
    assert out2["nav"]["nav"] == pytest.approx(510.0 + 10.0 * 55.0)
    out3 = acct.process_event(
        {"at": T3, "prices": {}, "delistings": {"A": {"pending": True, "pending_per_share": 50.0}}}
    )
    assert out3["pending_settlement"]["A"]["amount"] == pytest.approx(500.0)
    status = acct.status()
    assert status["positions"] == {}
    assert status["pending_settlement"]["A"]["quantity"] == pytest.approx(10.0)
    assert status["nav"] == pytest.approx(510.0 + 500.0)
    out4 = acct.process_event({"at": T4, "prices": {}, "settlements": {"A": 505.0}})
    assert out4["cash_flows"][0]["kind"] == "settlement"
    final = acct.status()
    assert final["pending_settlement"] == {}
    assert final["cash"] == pytest.approx(1015.0)
    assert final["nav"] == pytest.approx(1015.0)
    flows = acct.cash_flows()
    assert 1000.0 + sum(row["amount"] for row in flows) == pytest.approx(final["cash"])
    assert len(acct.events()[1]["event"]["splits"]) == 1
    reopened = SimulationAccount.open(path)
    assert reopened.status() == final


def test_event_retry_after_pause_returns_stored_result_without_mutation(tmp_path):
    path = tmp_path / "paused-retry.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-paused-retry")
    _start(acct)
    acct.submit_target({"at": T0, "weights": {"A": 0.5}})
    event1 = {"at": T1, "prices": {"A": 100.0}}
    out1 = acct.process_event(event1)
    acct.command("pause", {}, "cmd-pause")
    revision = acct.status()["revision"]
    assert revision == 4
    duplicate = acct.process_event(dict(event1))
    assert duplicate == out1
    status = acct.status()
    assert status["state"] == "paused"
    assert status["revision"] == revision
    assert status["seq"] == 1
    assert len(acct.fills()) == 1
    with pytest.raises(SimulationError) as excinfo:
        acct.process_event({"at": T1, "prices": {"A": 101.0}})
    assert excinfo.value.code == "EVENT_CONFLICT"
    with pytest.raises(SimulationError) as excinfo:
        acct.process_event({"at": T2, "prices": {"A": 110.0}})
    assert excinfo.value.code == "INVALID_STATE"


def test_target_retry_after_stop_returns_original_receipt(tmp_path):
    path = tmp_path / "stopped-target.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-stopped-target")
    _start(acct)
    target = {"at": T0, "weights": {"A": 0.5}, "target_id": "tg-1"}
    first = acct.submit_target(target)
    assert first["ok"] is True
    stopped = acct.command("stop", {}, "cmd-stop")
    assert stopped["state"] == "stopped"
    revision = acct.status()["revision"]
    again = acct.submit_target(target)
    assert again == first
    assert acct.status()["revision"] == revision
    conflict = acct.submit_target({"at": T0, "weights": {"A": 0.4}, "target_id": "tg-1"})
    assert conflict["ok"] is False
    assert conflict["error"] == "TARGET_CONFLICT"
    new_target = acct.submit_target({"at": T1, "weights": {"A": 0.5}, "target_id": "tg-2"})
    assert new_target["ok"] is False
    assert new_target["error"] == "INVALID_STATE"
    assert acct.status()["revision"] == revision


def test_account_start_symbols_restrict_trading_and_record_reason(tmp_path):
    path = tmp_path / "symbols.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-symbols")
    _start(acct, initial_cash=1000.0, symbols=["A"], command_id="cmd-start-symbols")
    assert acct.status()["config"]["symbols"] == ["A"]
    receipt = acct.submit_target({"at": T0, "weights": {"A": 0.5, "B": 0.5}, "target_id": "tg-sym"})
    assert receipt["ok"] is True
    out = acct.process_event({"at": T1, "prices": {"A": 100.0, "B": 50.0}})
    assert len(out["fills"]) == 1
    assert out["fills"][0]["sid"] == "A"
    assert out["fills"][0]["quantity"] == pytest.approx(5.0)
    assert {"code": "TARGET_SYMBOL_NOT_ALLOWED", "sid": "B"} in out["reasons"]
    assert "B" not in acct.status()["positions"]
    assert acct.status()["positions"]["A"]["quantity"] == pytest.approx(5.0)


def test_account_stale_valuation_marked_and_missing_price_rejected(tmp_path):
    path = tmp_path / "stale.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-stale")
    _start(acct, initial_cash=1000.0, fee_bps=20.0)
    acct.submit_target({"at": T0, "weights": {"A": 0.5}, "target_id": "t0"})
    acct.process_event({"at": T1, "prices": {"A": 100.0}})
    acct.process_event({"at": T2, "prices": {}})
    status = acct.status()
    assert status["nav"] == pytest.approx(999.0)
    assert status["positions"]["A"]["stale"] is True
    assert status["positions"]["A"]["last_price"] == pytest.approx(100.0)
    assert status["positions"]["A"]["last_price_at"] == T1
    nav_row = acct.nav()[-1]
    assert nav_row["stale"] == ["A"]
    assert nav_row["nav"] == pytest.approx(999.0)
    position_row = acct.positions()[0]
    assert position_row["stale"] is True

    acct.submit_target({"at": T2, "weights": {}, "target_id": "t1"})
    out = acct.process_event({"at": T3, "prices": {}})
    assert out["fills"] == []
    assert out["orders"][0]["status"] == "rejected"
    assert out["orders"][0]["reason"] == "MISSING_PRICE"
    assert acct.status()["positions"]["A"]["quantity"] == pytest.approx(5.0)


def test_account_preserves_optional_input_refs_in_event_ledger(tmp_path):
    path = tmp_path / "refs.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-refs")
    _start(acct)
    refs = {"D": "sha256:" + "a" * 64, "F1": "release-f1", "M1": "release-m1", "S0": "release-s0"}
    acct.process_event({"at": T1, "prices": {"A": 100.0}, "input_refs": refs})
    rows = acct.events()
    assert len(rows) == 1
    assert rows[0]["event"]["input_refs"] == refs
    reopened = SimulationAccount.open(path)
    assert reopened.events()[0]["event"]["input_refs"] == refs


@pytest.mark.parametrize("stage", ["before_commit", "after_commit"])
def test_crash_around_target_commit_is_idempotent(tmp_path, stage):
    path = tmp_path / f"target-{stage}.sqlite"
    fired = {"count": 0}
    armed = {"value": False}

    def hook(name):
        if name == stage and armed["value"] and fired["count"] == 0:
            fired["count"] += 1
            raise Boom(name)

    acct = SimulationAccount.create(path, account_id="acc-tgt-crash", fault_hook=hook)
    assert _start(acct, command_id="cmd-start")["ok"] is True
    armed["value"] = True
    target = {"at": T0, "weights": {"A": 0.5}, "target_id": "tg-1"}
    with pytest.raises(Boom):
        acct.submit_target(target)
    assert fired["count"] == 1
    reopened = SimulationAccount.open(path)
    if stage == "before_commit":
        assert reopened.status()["pending_targets"] == []
        assert reopened.status()["revision"] == 1
        receipt = reopened.submit_target(target)
        assert receipt["ok"] is True
        assert receipt["revision"] == 2
    else:
        assert len(reopened.status()["pending_targets"]) == 1
        assert reopened.status()["revision"] == 2
        receipt = reopened.submit_target(target)
        assert receipt["ok"] is True
        assert receipt["revision"] == 2
    assert len(reopened.status()["pending_targets"]) == 1
    assert reopened.status()["revision"] == 2


def test_stop_from_created_and_open_roundtrip(tmp_path):
    path = tmp_path / "stopped-created.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-stopped-created")
    stopped = acct.command("stop", {}, "cmd-stop")
    assert stopped["ok"] is True
    assert stopped["state"] == "stopped"
    assert stopped["revision"] == 1
    status = acct.status()
    assert status["state"] == "stopped"
    assert status["cash"] is None
    assert status["initial_cash"] is None
    assert status["config"] == {}
    reopened = SimulationAccount.open(path)
    assert reopened.status() == status
    assert reopened.command("start", {"initial_cash": 1000.0}, "cmd-start")["error"] == "INVALID_TRANSITION"
    assert reopened.status() == status


def test_account_window_and_identity_rejections_leave_ledger_unchanged(tmp_path):
    path = tmp_path / "reject-unchanged.sqlite"
    acct = SimulationAccount.create(path, account_id="acc-reject")
    _start(acct, start="2026-01-05", end_excl="2026-01-07")
    acct.submit_target({"at": T0, "weights": {"A": 0.5}, "target_id": "t0"})
    first = {"at": T1, "prices": {"A": 100.0}, "benchmark": 100.0, "event_id": "evt-1"}
    acct.process_event(first)

    conn = _connect(path)
    try:
        checkpoints_before = conn.execute(
            "SELECT seq, state_json, state_sha256, revision, status FROM checkpoint ORDER BY seq"
        ).fetchall()
    finally:
        conn.close()
    snapshot = (
        acct.status(),
        acct.events(),
        acct.orders(),
        acct.fills(),
        acct.cash_flows(),
        acct.nav(),
        acct.benchmark(),
        acct.positions(),
        checkpoints_before,
    )

    rejected = [
        ({"at": T3, "prices": {"A": 110.0}}, "EVENT_OUT_OF_RANGE"),
        ({"at": "2026-01-04T14:30:00Z", "prices": {"A": 100.0}}, "EVENT_OUT_OF_RANGE"),
        (
            {"at": T2, "prices": {"A": 110.0}, "benchmark": 102.0, "event_id": "evt-1"},
            "EVENT_CONFLICT",
        ),
        ({"at": "2026-01-05T10:00:00Z", "prices": {"A": 100.0}}, "EVENTS_NOT_ASCENDING"),
    ]
    for event, code in rejected:
        with pytest.raises(SimulationError) as excinfo:
            acct.process_event(event)
        assert excinfo.value.code == code

    conn = _connect(path)
    try:
        checkpoints_after = conn.execute(
            "SELECT seq, state_json, state_sha256, revision, status FROM checkpoint ORDER BY seq"
        ).fetchall()
    finally:
        conn.close()
    after = (
        acct.status(),
        acct.events(),
        acct.orders(),
        acct.fills(),
        acct.cash_flows(),
        acct.nav(),
        acct.benchmark(),
        acct.positions(),
        checkpoints_after,
    )
    assert after == snapshot
