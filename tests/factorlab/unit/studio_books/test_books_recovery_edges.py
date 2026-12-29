"""Recovery edge cases for pending starts/controls, daily markers and stored receipts."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

import factorlab.six.books as books_module
from factorlab.io.artifacts import Table, describe, publish
from factorlab.simulation import SimulationAccount
from factorlab.simulation.errors import SimulationError
from factorlab.simulation.model import canonical_json
from factorlab.six.books import Books

EVENTS = [
    {"at": "2025-01-02T14:30:00.000000Z", "prices": {"A": 100.0}, "benchmark": 100.0},
    {"at": "2025-01-03T14:30:00.000000Z", "prices": {"A": 110.0}, "benchmark": 102.0},
]
TARGETS = [
    {"at": "2025-01-01T21:00:00.000000Z", "target_id": "t1", "weights": {"A": 0.4}}
]


def _setup(tmp_path: Path):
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
    books = Books(root, state, plans)
    return books, root, state, plans, key, pin


def _payload(key: str, pin: str, **overrides):
    base = dict(
        name="book-one",
        mode="replay",
        strategy=key,
        strategy_sha=pin,
        initial_cash=100000,
        symbols=["A"],
        start="2025-01-01",
        end_excl="2025-01-08",
        frequency="1d",
        benchmark="index",
        fee_bps=30,
        slippage_bps=5,
    )
    base.update(overrides)
    return base


def _insert_pending(
    state: Path,
    command_id: str,
    action: str,
    account_id: str,
    payload: dict,
    *,
    payload_text: str | None = None,
    request_text: str | None = None,
) -> None:
    request = (
        request_text if request_text is not None else canonical_json([action, payload])
    )
    payload_json = payload_text if payload_text is not None else canonical_json(payload)
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT OR REPLACE INTO pending_commands VALUES (?, ?, ?, ?, ?)",
            (command_id, request, action, account_id, payload_json),
        )


def _write_task(account_dir: Path, task: object) -> None:
    account_dir.mkdir(parents=True, exist_ok=True)
    text = task if isinstance(task, str) else json.dumps(task)
    with sqlite3.connect(account_dir / "tasks.sqlite") as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS active(id INTEGER PRIMARY KEY CHECK(id=1), task TEXT)"
        )
        db.execute("INSERT OR REPLACE INTO active VALUES (1, ?)", (text,))


def _count(state: Path, table: str) -> int:
    with sqlite3.connect(state / "books.sqlite") as db:
        return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_recover_start_rejects_incomplete_or_mismatched_tasks(tmp_path):
    cases = [
        "not-a-dict",
        "bad-ledger",
        "wrong-strategy",
        "wrong-sha",
        "missing-ledger",
        "corrupt",
        "wrong-owner",
        "not-running",
    ]
    for index, case in enumerate(cases):
        books, root, state, plans, key, pin = _setup(tmp_path / f"case-{index}")
        payload = _payload(key, pin)
        account_id = f"acct-recover{index:02d}"
        account_dir = state / "accounts" / account_id
        valid_task = {
            "strategy": key,
            "strategy_sha": pin,
            "ledger": "ledger.sqlite",
            "events": EVENTS,
            "targets": TARGETS,
            "start": "2025-01-01T00:00:00.000000Z",
            "end_excl": "2025-01-08T00:00:00.000000Z",
            "fee_bps": 3.0,
            "slippage_bps": 2.0,
        }
        if case == "not-a-dict":
            _write_task(account_dir, "[]")
        elif case == "bad-ledger":
            _write_task(account_dir, {**valid_task, "ledger": "../escape.sqlite"})
        elif case == "wrong-strategy":
            _write_task(account_dir, {**valid_task, "strategy": "strategy/other/v1"})
        elif case == "wrong-sha":
            _write_task(account_dir, {**valid_task, "strategy_sha": "bad"})
        elif case == "missing-ledger":
            _write_task(account_dir, valid_task)
        elif case == "corrupt":
            _write_task(account_dir, valid_task)
            (account_dir / "ledger.sqlite").write_bytes(b"corrupt")
        elif case == "wrong-owner":
            _write_task(account_dir, valid_task)
            SimulationAccount.create(
                account_dir / "ledger.sqlite", account_id="acct-other"
            )
        else:
            _write_task(account_dir, valid_task)
            SimulationAccount.create(
                account_dir / "ledger.sqlite", account_id=account_id
            )
        _insert_pending(state, f"pending-{index}", "start", account_id, payload)
        recovered = Books(root, state, plans)
        assert recovered.list() == []
        assert _count(state, "pending_commands") == 0
        assert [p.name for p in (state / "accounts").iterdir() if p.is_dir()] == []


def test_recover_start_payload_errors_and_meta_failure_clean_up(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path / "bad-json")
    account_dir = state / "accounts" / "acct-badpayload"
    account_dir.mkdir(parents=True)
    _insert_pending(
        state, "bad-json", "start", "acct-badpayload", {}, payload_text="{bad"
    )
    Books(root, state, plans)
    assert _count(state, "pending_commands") == 0
    assert not account_dir.exists()

    books2, root2, state2, plans2, key2, pin2 = _setup(tmp_path / "not-object")
    account_dir2 = state2 / "accounts" / "acct-listpayload"
    account_dir2.mkdir(parents=True)
    _insert_pending(state2, "list", "start", "acct-listpayload", {}, payload_text="[]")
    Books(root2, state2, plans2)
    assert _count(state2, "pending_commands") == 0
    assert not account_dir2.exists()

    books3, root3, state3, plans3, key3, pin3 = _setup(tmp_path / "meta-fail")
    payload = _payload(key3, pin3)
    started = books3.command("start", payload, "real-start")
    account_id = started["account_id"]
    with sqlite3.connect(state3 / "books.sqlite") as db:
        db.execute("DELETE FROM accounts")
        db.execute("DELETE FROM commands")
    _insert_pending(state3, "meta-fail", "start", account_id, payload)
    # Restart with a catalog missing the strategy so meta rebuild raises and cleans up.
    cleaned = Books(root3, state3, {})
    assert cleaned.list() == []
    assert _count(state3, "pending_commands") == 0
    assert not (state3 / "accounts" / account_id).exists()


def test_recover_control_edges_and_failure_receipt(tmp_path, monkeypatch):
    books, root, state, plans, key, pin = _setup(tmp_path / "missing-meta")
    _insert_pending(
        state,
        "orphan-control",
        "pause",
        "acct-missing",
        {"account_id": "acct-missing", "expected_revision": 0},
    )
    Books(root, state, plans)
    assert _count(state, "pending_commands") == 0

    books2, root2, state2, plans2, key2, pin2 = _setup(tmp_path / "bad-payload")
    started = books2.command("start", _payload(key2, pin2), "open")
    account_id = started["account_id"]
    _insert_pending(
        state2,
        "bad-json",
        "pause",
        account_id,
        {"account_id": account_id, "expected_revision": 1},
        payload_text="{bad",
    )
    _insert_pending(
        state2,
        "not-dict",
        "pause",
        account_id,
        {"account_id": account_id, "expected_revision": 1},
        payload_text="[]",
    )
    Books(root2, state2, plans2)
    assert _count(state2, "pending_commands") == 2
    published = Books(root2, state2, plans2)
    assert _count(state2, "pending_commands") == 2
    summary = published.list()[0]
    assert summary["state"] == "error"
    assert summary["fault"]["code"] == "CONTROL_RECEIPT_MISMATCH"

    # Recovery finalizes a stored failure receipt from Controller tasks.sqlite.
    books3, root3, state3, plans3, key3, pin3 = _setup(tmp_path / "stored-fail")
    started3 = books3.command("start", _payload(key3, pin3), "open3")
    id3 = started3["account_id"]
    payload3 = {"account_id": id3, "expected_revision": 1}
    with sqlite3.connect(state3 / "accounts" / id3 / "tasks.sqlite") as db:
        db.execute(
            "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
            (
                "stored-fail",
                canonical_json(["pause", payload3]),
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
    _insert_pending(state3, "stored-fail", "pause", id3, payload3)
    recovered3 = Books(root3, state3, plans3)
    assert _count(state3, "pending_commands") == 0
    assert recovered3.command("pause", payload3, "stored-fail") == {
        "ok": False,
        "error": "STALE_REVISION",
    }


def test_recover_daily_edges(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path / "orphan")
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute("INSERT INTO daily_pending VALUES ('acct-missing', 0, '2025-01-02')")
    Books(root, state, plans)
    with sqlite3.connect(state / "books.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM daily_pending").fetchone()[0] == 0

    books2, root2, state2, plans2, key2, pin2 = _setup(tmp_path / "corrupt")
    started = books2.command("start", _payload(key2, pin2, mode="daily"), "open-daily")
    account_id = started["account_id"]
    ledger = [
        p
        for p in (state2 / "accounts" / account_id).glob("*.sqlite")
        if p.name != "tasks.sqlite"
    ][0]
    ledger.write_bytes(b"corrupt")
    with sqlite3.connect(state2 / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, 0, '2025-01-02')", (account_id,)
        )
    recovered = Books(root2, state2, plans2)
    with sqlite3.connect(state2 / "books.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM daily_pending").fetchone()[0] == 1
    assert recovered.list()[0]["state"] == "error"


def test_stored_control_receipt_edge_cases(tmp_path, monkeypatch):
    cases = [
        "bad-json",
        "wrong-request",
        "not-dict",
        "bad-success",
        "missing-ledger-row",
        "missing-failure-fields",
        "failure-ahead",
    ]
    for name in cases:
        books, root, state, plans, key, pin = _setup(tmp_path / name)
        started = books.command("start", _payload(key, pin), "open")
        account_id = started["account_id"]
        meta = books._meta(account_id)
        action, payload = "pause", {"account_id": account_id, "expected_revision": 1}
        assert (
            books._stored_control_receipt(meta, "missing-id", action, payload) is None
        )
        reply = json.dumps({"ok": True, "state": "paused", "revision": 2})
        request = canonical_json([action, payload])
        if name == "bad-json":
            request = "{bad"
        elif name == "wrong-request":
            request = canonical_json(["resume", payload])
        elif name == "not-dict":
            reply = "[]"
        elif name == "bad-success":
            reply = json.dumps({"ok": True, "state": "paused", "revision": True})
        elif name == "missing-ledger-row":
            reply = json.dumps({"ok": True, "state": "paused", "revision": 2})
        elif name == "missing-failure-fields":
            reply = json.dumps({"ok": False, "error": "STALE_REVISION"})
        elif name == "failure-ahead":
            reply = json.dumps(
                {
                    "ok": False,
                    "error": "STALE_REVISION",
                    "state": "running",
                    "revision": 9,
                }
            )
        with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
            db.execute(
                "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
                ("c1", request, reply),
            )
        with pytest.raises(SimulationError) as excinfo:
            books._stored_control_receipt(meta, "c1", action, payload)
        assert excinfo.value.code == "RECEIPT_MISMATCH"
        with sqlite3.connect(state / "books.sqlite") as db:
            fault = db.execute(
                "SELECT code FROM account_faults WHERE account_id = ?", (account_id,)
            ).fetchone()
        assert fault == ("CONTROL_RECEIPT_MISMATCH",)

    # Valid stored failure receipt (revision bound and state match) and ledger-backed success.
    books, root, state, plans, key, pin = _setup(tmp_path / "valid")
    started = books.command("start", _payload(key, pin), "open")
    account_id = started["account_id"]
    meta = books._meta(account_id)
    action, payload = "pause", {"account_id": account_id, "expected_revision": 1}
    with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
        db.execute(
            "INSERT OR REPLACE INTO commands VALUES (?, ?, ?)",
            (
                "fail-ok",
                canonical_json([action, payload]),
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
    assert books._stored_control_receipt(meta, "fail-ok", action, payload) == {
        "ok": False,
        "error": "STALE_REVISION",
    }
    paused = books.command("pause", payload, "pause-real")
    assert paused["ok"] is True
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute("DELETE FROM commands WHERE command_id = 'pause-real'")
    assert books._stored_control_receipt(meta, "pause-real", action, payload) == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }
    # Ledger command row alone (tasks row missing) is sufficient proof of a committed success.
    with sqlite3.connect(state / "accounts" / account_id / "tasks.sqlite") as db:
        db.execute("DELETE FROM commands WHERE id = 'pause-real'")
    assert books._stored_control_receipt(meta, "pause-real", action, payload) == {
        "ok": True,
        "account_id": account_id,
        "state": "paused",
        "revision": 2,
    }


def test_pending_start_existing_partial_dir_is_replaced_and_lock_unlock_error_ignored(
    tmp_path, monkeypatch
):
    books, root, state, plans, key, pin = _setup(tmp_path)
    payload = _payload(key, pin)
    request = canonical_json(["start", payload])
    _insert_pending(
        state,
        "partial-existing",
        "start",
        "acct-pendingdir",
        payload,
        request_text=request,
    )
    partial = state / "accounts" / "acct-pendingdir"
    partial.mkdir(parents=True)
    (partial / "junk").write_text("x")
    reply = books.command("start", payload, "partial-existing")
    assert reply["ok"] is True
    assert reply["account_id"] == "acct-pendingdir"
    assert not (partial / "junk").exists()

    original_flock = books_module.fcntl.flock

    def fail_unlock(fd, operation):
        if operation == books_module.fcntl.LOCK_UN:
            raise OSError("unlock failed")
        return original_flock(fd, operation)

    with monkeypatch.context() as patch:
        patch.setattr(books_module.fcntl, "flock", fail_unlock)
        with books._state_lock():
            pass
    assert books.list()[0]["account_id"] == "acct-pendingdir"


def test_command_reraised_simulation_error_and_missing_meta_path(tmp_path, monkeypatch):
    books, root, state, plans, key, pin = _setup(tmp_path)
    payload = _payload(key, pin)
    with monkeypatch.context() as patch:
        patch.setattr(
            books,
            "_command_start",
            lambda payload, command_id, request: (_ for _ in ()).throw(
                SimulationError("OTHER", "boom")
            ),
        )
        with pytest.raises(SimulationError) as excinfo:
            books.command("start", payload, "boom")
        assert excinfo.value.code == "OTHER"

    started = books.command("start", payload, "open")
    account_id = started["account_id"]
    pause_payload = {"account_id": account_id, "expected_revision": 1}
    with monkeypatch.context() as patch:
        patch.setattr(books, "_meta", lambda account_id: None)
        assert books.command("pause", pause_payload, "lost-meta") == {
            "ok": False,
            "error": "NO_ACCOUNT",
        }
    assert books.command("pause", pause_payload, "lost-meta") == {
        "ok": False,
        "error": "NO_ACCOUNT",
    }


def test_recover_start_no_dir_and_control_replay_conflict_and_reraise(
    tmp_path, monkeypatch
):
    books, root, state, plans, key, pin = _setup(tmp_path)
    _insert_pending(state, "no-dir", "start", "acct-absent", {}, payload_text="{bad")
    Books(root, state, plans)
    assert _count(state, "pending_commands") == 0

    payload = _payload(key, pin)
    started = books.command("start", payload, "open-conflict")
    account_id = started["account_id"]
    p1 = {"account_id": account_id, "expected_revision": 1}
    paused = books.command("pause", p1, "same-id")
    assert paused["ok"] is True
    assert books.command(
        "resume",
        {"account_id": account_id, "expected_revision": paused["revision"]},
        "same-id",
    ) == {"ok": False, "error": "IDEMPOTENCY_CONFLICT"}

    resume_payload = {"account_id": account_id, "expected_revision": paused["revision"]}
    _insert_pending(state, "other-error", "resume", account_id, resume_payload)
    with monkeypatch.context() as patch:
        patch.setattr(
            books,
            "_read_control_result",
            lambda *a, **k: (_ for _ in ()).throw(SimulationError("OTHER", "boom")),
        )
        with pytest.raises(SimulationError) as excinfo:
            books.command("resume", resume_payload, "other-error")
        assert excinfo.value.code == "OTHER"


def test_recover_daily_unreadable_ledger_records_fault(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    started = books.command("start", _payload(key, pin, mode="daily"), "open-daily")
    account_id = started["account_id"]
    with sqlite3.connect(state / "books.sqlite") as db:
        db.execute(
            "INSERT INTO daily_pending VALUES (?, 0, '2025-01-02')", (account_id,)
        )
    _ledger_path = [
        p
        for p in (state / "accounts" / account_id).glob("*.sqlite")
        if p.name != "tasks.sqlite"
    ][0]
    _ledger_path.write_bytes(b"corrupt")
    recovered = Books(root, state, plans)
    with sqlite3.connect(state / "books.sqlite") as db:
        row = db.execute(
            "SELECT code FROM account_faults WHERE account_id = ?", (account_id,)
        ).fetchone()
    assert row == ("DAILY_LEDGER_UNREADABLE",)
    assert recovered.list()[0]["state"] == "error"
    assert recovered.list()[0]["fault"]["code"] == "DAILY_LEDGER_UNREADABLE"
