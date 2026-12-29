"""Senior technical-review round 2 Must Fix 1-4 regression tests."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from factorlab.io.artifacts import Table, describe, publish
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
    return books, root, state, plans, key, pin, strategy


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


def _crash_after_controller(
    books: Books, action: str, payload: dict, command_id: str
) -> None:
    def crash(*args, **kwargs):
        raise RuntimeError("crash after controller commit")

    original = books._finalize_control
    books._finalize_control = crash
    try:
        try:
            books.command(action, payload, command_id)
        except RuntimeError:
            pass
        else:
            raise AssertionError("expected crash")
    finally:
        books._finalize_control = original


def _fault_codes(state: Path, account_id: str) -> set[str]:
    with sqlite3.connect(state / "books.sqlite") as db:
        return {
            row[0]
            for row in db.execute(
                "SELECT code FROM account_faults WHERE account_id = ?", (account_id,)
            )
        }


def _pending_controls(state: Path, account_id: str) -> list[str]:
    with sqlite3.connect(state / "books.sqlite") as db:
        return [
            row[0]
            for row in db.execute(
                "SELECT command_id FROM pending_commands WHERE account_id = ? AND action != 'start'",
                (account_id,),
            )
        ]


def test_r2_m1_conflicting_failure_reply_does_not_override_ledger_success(tmp_path):
    books, root, state, plans, key, pin, _strategy = _setup(tmp_path)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    _crash_after_controller(books, "pause", pause_payload, "pause-A")
    # Inject a contradictory tasks failure reply while ledger still proves success.
    with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
        db.execute(
            "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
            (
                "pause-A",
                canonical_json(["pause", pause_payload]),
                json.dumps(
                    {
                        "ok": False,
                        "error": "STALE_REVISION",
                        "state": "running",
                        "revision": 1,
                    }
                ),
            ),
        )
    restarted = Books(root, state, plans, clock=lambda: NOW)
    assert _fault_codes(state, account_id) == {"CONTROL_RECEIPT_MISMATCH"}
    assert _pending_controls(state, account_id) == ["pause-A"]
    with sqlite3.connect(state / "books.sqlite") as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM commands WHERE command_id = 'pause-A'"
            ).fetchone()[0]
            == 0
        )
    summary = restarted.list()[0]
    assert summary["state"] == "error"
    assert summary["fault"]["code"] == "CONTROL_RECEIPT_MISMATCH"
    assert restarted.command("pause", pause_payload, "pause-A") == {
        "ok": False,
        "error": "RECEIPT_MISMATCH",
    }
    assert restarted.command(
        "stop", {"account_id": account_id, "expected_revision": 2}, "stop-new"
    ) == {"ok": False, "error": "ACCOUNT_FAULT"}
    assert {row["account_id"]: row for row in restarted.list()}[account_id][
        "state"
    ] == "error"


def test_r2_m2_disappearing_evidence_keeps_diagnosed_mismatch_frozen(tmp_path):
    books, root, state, plans, key, pin, _strategy = _setup(tmp_path)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
        db.execute(
            "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
            (
                "pause-A",
                canonical_json(["pause", pause_payload]),
                json.dumps({"ok": True, "state": "paused", "revision": 2}),
            ),
        )
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO pending_commands VALUES (?, ?, ?, ?, ?)",
            (
                "pause-A",
                canonical_json(["pause", pause_payload]),
                "pause",
                account_id,
                canonical_json(pause_payload),
            ),
        )
    diagnosed = Books(root, state, plans, clock=lambda: NOW)
    assert _fault_codes(state, account_id) == {"CONTROL_RECEIPT_MISMATCH"}
    assert _pending_controls(state, account_id) == ["pause-A"]
    # Evidence disappears after diagnosis; fault and pending must stay.
    with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
        db.execute("DELETE FROM commands WHERE id = 'pause-A'")
    assert diagnosed.command("pause", pause_payload, "pause-A") == {
        "ok": False,
        "error": "RECEIPT_MISMATCH",
    }
    assert _fault_codes(state, account_id) == {"CONTROL_RECEIPT_MISMATCH"}
    assert _pending_controls(state, account_id) == ["pause-A"]
    summaries = {row["account_id"]: row for row in diagnosed.list()}
    assert summaries[account_id]["state"] == "error"
    assert summaries[account_id]["revision"] == 1
    assert diagnosed.command(
        "stop", {"account_id": account_id, "expected_revision": 1}, "stop-new"
    ) == {"ok": False, "error": "ACCOUNT_FAULT"}


def test_r2_m3_running_instance_isolates_daily_intent_before_new_control_write(
    tmp_path,
):
    books, _root, state, plans, key, pin, _strategy = _setup(tmp_path)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, 1, '2025-01-06')", (account_id,)
        )
    reply = books.command(
        "stop", {"account_id": account_id, "expected_revision": 1}, "stop-now"
    )
    assert reply == {"ok": False, "error": "ACCOUNT_FAULT"}
    assert _fault_codes(state, account_id) == {"DAILY_LEDGER_REGRESSION"}
    summaries = {row["account_id"]: row for row in books.list()}
    assert summaries[account_id]["state"] == "error"
    assert summaries[account_id]["revision"] == 1
    with sqlite3.connect(state / "books.sqlite") as db:
        assert db.execute(
            "SELECT seq FROM daily_pending WHERE account_id = ?", (account_id,)
        ).fetchone() == (1,)
        assert (
            db.execute(
                "SELECT COUNT(*) FROM commands WHERE command_id = 'stop-now'"
            ).fetchone()[0]
            == 0
        )


def _dual_fault_account(tmp_path: Path, *, corrupt_tasks: bool):
    books, root, state, plans, key, pin, _strategy = _setup(tmp_path)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    _crash_after_controller(books, "pause", pause_payload, "pause-A")
    if corrupt_tasks:
        with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
            db.execute(
                "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
                (
                    "pause-A",
                    canonical_json(["pause", pause_payload]),
                    json.dumps(
                        {
                            "ok": False,
                            "error": "STALE_REVISION",
                            "state": "running",
                            "revision": 1,
                        }
                    ),
                ),
            )
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, 5, '2025-01-06')", (account_id,)
        )
    return books, root, state, plans, key, pin, account_id, pause_payload


def test_r2_m3_dual_faults_persist_and_recover_in_both_orders(tmp_path):
    # Order A: resolve daily first; control mismatch must remain blocking.
    _books, root, state, plans, key, pin, account_id, pause_payload = (
        _dual_fault_account(tmp_path / "order-a", corrupt_tasks=True)
    )
    books = Books(root, state, plans, clock=lambda: NOW)
    assert _fault_codes(state, account_id) == {
        "CONTROL_RECEIPT_MISMATCH",
        "DAILY_LEDGER_REGRESSION",
    }
    summary = {row["account_id"]: row for row in books.list()}[account_id]
    assert summary["fault"]["code"] == "CONTROL_RECEIPT_MISMATCH"
    assert {item["code"] for item in summary["faults"]} == {
        "CONTROL_RECEIPT_MISMATCH",
        "DAILY_LEDGER_REGRESSION",
    }
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "UPDATE daily_pending SET seq = 0 WHERE account_id = ?", (account_id,)
        )
    books.tick()
    assert _fault_codes(state, account_id) == {"CONTROL_RECEIPT_MISMATCH"}
    assert _pending_controls(state, account_id) == ["pause-A"]
    assert books.command("pause", pause_payload, "pause-A") == {
        "ok": False,
        "error": "RECEIPT_MISMATCH",
    }
    assert books.command(
        "stop", {"account_id": account_id, "expected_revision": 1}, "stop-new"
    ) == {"ok": False, "error": "ACCOUNT_FAULT"}

    # Order B: resolve control first; daily regression must remain blocking.
    _books2, root2, state2, plans2, key2, pin2, account2, pause2 = _dual_fault_account(
        tmp_path / "order-b", corrupt_tasks=True
    )
    # Restore matching tasks success reply so control verification succeeds.
    with sqlite3.connect(state2 / "accounts" / account2 / "tasks.sqlite") as db:
        db.execute(
            "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
            (
                "pause-A",
                canonical_json(["pause", pause2]),
                json.dumps({"ok": True, "state": "paused", "revision": 2}),
            ),
        )
    books2 = Books(root2, state2, plans2, clock=lambda: NOW)
    assert _fault_codes(state2, account2) == {"DAILY_LEDGER_REGRESSION"}
    assert _pending_controls(state2, account2) == []
    summary2 = {row["account_id"]: row for row in books2.list()}[account2]
    assert summary2["state"] == "error"
    assert summary2["fault"]["code"] == "DAILY_LEDGER_REGRESSION"
    assert books2.command("pause", pause2, "pause-A") == {
        "ok": True,
        "account_id": account2,
        "state": "paused",
        "revision": 2,
    }
    assert books2.command(
        "stop", {"account_id": account2, "expected_revision": 2}, "stop-new"
    ) == {"ok": False, "error": "ACCOUNT_FAULT"}
    with sqlite3.connect(state2 / "books.sqlite") as db:
        assert db.execute(
            "SELECT seq FROM daily_pending WHERE account_id = ?", (account2,)
        ).fetchone() == (5,)


def test_r2_m4_preupgrade_reserved_key_collision_is_avoided_with_recovery(tmp_path):
    books, root, state, plans, key, pin, _strategy = _setup(tmp_path)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    meta = books._meta(account_id)
    ledger = meta["ledger"]
    historical_key = "books-internal:end:" + ledger
    # Simulate a pre-upgrade version that legally accepted the future reserved key.
    controller = books._controller(meta)
    pause_result = controller.command("pause", pause_payload, historical_key)
    assert pause_result["ok"] is True
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO commands(command_id, request, action, reply) VALUES (?, ?, ?, ?)",
            (
                historical_key,
                canonical_json(["pause", pause_payload]),
                "pause",
                canonical_json(
                    {
                        "ok": True,
                        "account_id": account_id,
                        "state": "paused",
                        "revision": 2,
                    }
                ),
            ),
        )

    upgraded = Books(root, state, plans, clock=lambda: NOW)
    expected_pause = {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }
    assert upgraded.command("pause", pause_payload, historical_key) == expected_pause
    resumed = upgraded.command(
        "resume", {"account_id": account_id, "expected_revision": 2}, "resume-up"
    )
    assert resumed["ok"] is True and resumed["state"] == "running"
    upgraded.tick()
    assert {row["account_id"]: row for row in upgraded.list()}[account_id]["seq"] == 1
    # Restart before finishing the final event, then complete auto-stop.
    restarted = Books(root, state, plans, clock=lambda: NOW)
    restarted.tick()
    summary = {row["account_id"]: row for row in restarted.list()}[account_id]
    assert summary["state"] == "stopped" and summary["seq"] == 2
    assert restarted.command("pause", pause_payload, historical_key) == expected_pause
    restarted.tick()
    assert {row["account_id"]: row for row in restarted.list()}[account_id][
        "state"
    ] == "stopped"
    with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM commands WHERE id = ?",
                (historical_key + ":1",),
            ).fetchone()[0]
            == 0
        )


def test_r2_m3_legacy_single_pk_fault_table_migrates_keeping_both_types(tmp_path):
    books, root, state, plans, key, pin, _strategy = _setup(tmp_path)
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute("DROP TABLE account_faults")
        db.execute(
            "CREATE TABLE account_faults (account_id TEXT PRIMARY KEY, code TEXT NOT NULL, "
            "detail TEXT NOT NULL, at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO account_faults VALUES (?, 'DAILY_LEDGER_REGRESSION', 'legacy', 't')",
            (account_id,),
        )
    migrated = Books(root, state, plans, clock=lambda: NOW)
    with sqlite3.connect(state / "books.sqlite") as db:
        info = db.execute("PRAGMA table_info(account_faults)").fetchall()
        assert {row[1] for row in info if row[5] > 0} == {"account_id", "code"}
    migrated._record_fault(account_id, "CONTROL_RECEIPT_MISMATCH", "new")
    assert _fault_codes(state, account_id) == {
        "DAILY_LEDGER_REGRESSION",
        "CONTROL_RECEIPT_MISMATCH",
    }
    summary = {row["account_id"]: row for row in migrated.list()}[account_id]
    assert summary["state"] == "error"
    assert {item["code"] for item in summary["faults"]} == {
        "DAILY_LEDGER_REGRESSION",
        "CONTROL_RECEIPT_MISMATCH",
    }


def test_migration_interrupted_after_rename_preserves_quarantine(tmp_path):
    import pytest
    from contextlib import closing

    path = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "CREATE TABLE account_faults(account_id TEXT PRIMARY KEY, code TEXT, detail TEXT, at TEXT)"
        )
        db.execute(
            "INSERT INTO account_faults VALUES('A','CONTROL_RECEIPT_MISMATCH','prior','t')"
        )
        db.commit()

        def interrupt(action, name, *args):
            if action == sqlite3.SQLITE_CREATE_TABLE and name == "account_faults":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db.set_authorizer(interrupt)
        with pytest.raises(sqlite3.DatabaseError):
            object.__new__(Books)._migrate_fault_table(db)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT account_id, code FROM account_faults").fetchall() == [
            ("A", "CONTROL_RECEIPT_MISMATCH")
        ]
        object.__new__(Books)._migrate_fault_table(db)
        assert db.execute("SELECT account_id, code FROM account_faults").fetchall() == [
            ("A", "CONTROL_RECEIPT_MISMATCH")
        ]


def test_uncommitted_control_can_be_retried_after_browser_reload(tmp_path, monkeypatch):
    books, root, state, plans, key, pin, _strategy = _setup(tmp_path)
    aid = books.command("start", _payload(key, pin), "open")["account_id"]
    payload = {"account_id": aid, "expected_revision": 1}

    def interrupt(*args):
        raise InterruptedError

    import pytest

    monkeypatch.setattr(books, "_run_control", interrupt)
    with pytest.raises(InterruptedError):
        books.command("pause", payload, "prior")
    later = Books(root, state, plans, clock=lambda: NOW)
    control = {"command_id": "prior", "action": "pause", "expected_revision": 1}
    assert (
        later.list()[0]["pending_control"]
        == later.detail(aid)["pending_control"]
        == control
    )
    later.tick()
    assert later.list()[0]["seq"] == 0
    assert later.command("pause", payload, "prior")["state"] == "paused"
    assert "pending_control" not in later.detail(aid)


def test_interrupted_control_with_lost_expected_revision_is_not_actionable(tmp_path):
    books, root, state, plans, key, pin, _strategy = _setup(tmp_path)
    aid = books.command("start", _payload(key, pin), "open")["account_id"]
    other = books.command("start", _payload(key, pin), "open2")["account_id"]
    payload = {"account_id": aid}
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO pending_commands VALUES(?, ?, ?, ?, ?)",
            (
                "prior",
                canonical_json(["pause", payload]),
                "pause",
                aid,
                canonical_json(payload),
            ),
        )
    later = Books(root, state, plans, clock=lambda: NOW)
    later.tick()
    items = {b["account_id"]: b for b in later.list()}
    assert items[aid]["fault"]["code"] == "CONTROL_RECEIPT_MISMATCH"
    assert "pending_control" not in later.detail(aid)
    assert items[other]["seq"] == 1


def test_only_a_matching_ledger_receipt_can_complete_an_interrupted_control(tmp_path):
    for i, (action, value) in enumerate(
        [
            ("pause", "{bad-json"),
            ("pause", "[]"),
            ("resume", "{}"),
            ("pause", '{"ok":true,"state":"paused","revision":true}'),
            ("pause", '{"ok":true,"state":"running","revision":1}'),
        ]
    ):
        books, root, state, plans, key, pin, _strategy = _setup(tmp_path / str(i))
        aid = books.command("start", _payload(key, pin), "open")["account_id"]
        payload = {"account_id": aid, "expected_revision": 1}
        _crash_after_controller(books, "pause", payload, "prior")
        if i < 4:
            with sqlite3.connect(state / "accounts" / aid / "tasks.sqlite") as db:
                db.execute("DELETE FROM commands WHERE id='prior'")
        with sqlite3.connect(books._ledger_path(books._meta(aid))) as db:
            assert (
                db.execute(
                    "UPDATE command SET action=?,receipt_json=? WHERE command_id='prior'",
                    (action, value),
                ).rowcount
                == 1
            )
        restored = Books(root, state, plans, clock=lambda: NOW)
        assert restored.receipt("prior") is None
        assert restored.list()[0]["fault"]["code"] == "CONTROL_RECEIPT_MISMATCH"
        assert restored.command("pause", payload, "prior") == {
            "ok": False,
            "error": "RECEIPT_MISMATCH",
        }
        assert _pending_controls(state, aid) == ["prior"]
