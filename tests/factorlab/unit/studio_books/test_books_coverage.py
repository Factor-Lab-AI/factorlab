"""Exception, recovery and branch-coverage paths for the Books service."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

import factorlab.six.books as books_module
from factorlab.io.artifacts import Table, describe, publish
from factorlab.simulation import SimulationAccount
from factorlab.simulation.errors import SimulationError
from factorlab.six.books import Books

Controller = books_module.Controller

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


def test_invalid_command_payload_and_control_revision_inputs(tmp_path):
    books, _root, _state, _plans, key, pin = _setup(tmp_path)
    payload = _payload(key, pin)
    assert books.command("start", payload, "") == {
        "ok": False,
        "error": "INVALID_COMMAND",
    }
    assert books.command("start", payload, 123) == {
        "ok": False,
        "error": "INVALID_COMMAND",
    }
    assert books.command("live", payload, "live") == {
        "ok": False,
        "error": "INVALID_COMMAND",
    }
    assert books.command("start", ["not", "a", "dict"], "list-payload") == {
        "ok": False,
        "error": "INVALID_PAYLOAD",
    }
    assert books.command("start", {"bad": object()}, "object-payload") == {
        "ok": False,
        "error": "INVALID_PAYLOAD",
    }
    assert books.command(
        "start", _payload(key, pin, initial_cash=float("nan")), "nan"
    ) == {
        "ok": False,
        "error": "INVALID_PAYLOAD",
    }
    receipt = books.command("start", payload, "open")
    account_id = receipt["account_id"]
    for index, value in enumerate((None, -1, True, "3", 1.5)):
        assert books.command(
            "pause",
            {"account_id": account_id, "expected_revision": value},
            f"bad-rev-{index}",
        ) == {"ok": False, "error": "INVALID_PAYLOAD"}
    for index, payload_bad in enumerate(
        (
            {"expected_revision": 1},
            {"account_id": "", "expected_revision": 1},
            {"account_id": 5, "expected_revision": 1},
        )
    ):
        assert books.command("pause", payload_bad, f"bad-account-{index}") == {
            "ok": False,
            "error": "INVALID_PAYLOAD",
        }
    assert books.command(
        "resume", {"account_id": account_id, "expected_revision": 1}, "resume-invalid"
    ) == {"ok": False, "error": "INVALID_TRANSITION"}


def test_start_validation_edges_and_persisted_failures(tmp_path, monkeypatch):
    books, _root, state, _plans, key, pin = _setup(tmp_path)
    for index, overrides in enumerate(
        (
            {"name": None},
            {"mode": None},
            {"strategy": 123},
            {"timezone": 123},
        )
    ):
        assert books.command(
            "start", _payload(key, pin, **overrides), f"edge-{index}"
        ) == {
            "ok": False,
            "error": "INVALID_PLAN",
        }
    bad = _payload(key, pin, fee_bps=-1)
    first = books.command("start", bad, "persisted-failure")
    assert first == {"ok": False, "error": "INVALID_PAYLOAD"}
    assert books.command("start", bad, "persisted-failure") == first
    assert books.command("start", _payload(key, pin), "persisted-failure") == {
        "ok": False,
        "error": "IDEMPOTENCY_CONFLICT",
    }
    assert books.list() == [] and list((state / "accounts").glob("*")) == []

    with monkeypatch.context() as patch:
        patch.setattr(books_module, "_read_task", lambda account_dir: None)
        assert books.command("start", _payload(key, pin), "no-task") == {
            "ok": False,
            "error": "ACCOUNT_ERROR",
        }
    assert books.list() == [] and list((state / "accounts").glob("*")) == []
    assert books.command("start", _payload(key, pin), "after-no-task")["ok"] is True

    existing_id = books.list()[0]["account_id"]
    existing_hex = existing_id.removeprefix("acct-")

    class _Rand:
        def __init__(self, value: str):
            self.hex = value

    values = iter((_Rand(existing_hex + "0" * 20), _Rand("f" * 32)))
    with monkeypatch.context() as patch:
        patch.setattr(books_module.uuid, "uuid4", lambda: next(values))
        collision = books.command(
            "start", _payload(key, pin, name="second"), "collision"
        )
    assert collision["ok"] is True and collision["account_id"] == "acct-" + "f" * 12


def test_error_code_mapping_and_start_exception_cleanup(tmp_path, monkeypatch):
    books, _root, state, _plans, key, pin = _setup(tmp_path)
    cases = [
        (SimulationError("BOOM", "detail"), "BOOM"),
        (ValueError("REJECT: bad detail"), "REJECT"),
        (RuntimeError("secret /private/path"), "ACCOUNT_ERROR"),
    ]
    for index, (error, expected) in enumerate(cases):
        with monkeypatch.context() as patch:

            def boom(self, *args, _error=error, **kwargs):
                raise _error

            patch.setattr(Controller, "command", boom)
            reply = books.command("start", _payload(key, pin), f"raise-{index}")
        assert reply == {"ok": False, "error": expected}
        assert books.list() == [] and list((state / "accounts").glob("*")) == []

    with monkeypatch.context() as patch:
        patch.setattr(Controller, "command", lambda self, *a, **k: {"ok": False})
        assert books.command("start", _payload(key, pin), "missing-error") == {
            "ok": False,
            "error": "INVALID_PLAN",
        }


def test_control_exception_not_cached_but_controller_failure_is(tmp_path, monkeypatch):
    books, _root, state, _plans, key, pin = _setup(tmp_path)

    class Fake:
        def __init__(self, outcome):
            self.outcome = outcome

        def command(self, action, body, command_id):
            if isinstance(self.outcome, Exception):
                raise self.outcome
            return self.outcome

    for index, (outcome, expected) in enumerate(
        (
            (SimulationError("BOOM", "x"), "BOOM"),
            (RuntimeError("secret /tmp/x"), "ACCOUNT_ERROR"),
        )
    ):
        started = books.command(
            "start", _payload(key, pin, name=f"exc-{index}"), f"open-{index}"
        )
        account_id = started["account_id"]
        payload = {"account_id": account_id, "expected_revision": 1}
        with monkeypatch.context() as patch:
            patch.setattr(books, "_controller", lambda meta, _o=outcome: Fake(_o))
            reply = books.command("pause", payload, f"ctl-exc-{index}")
        assert reply == {"ok": False, "error": expected}
        assert books.command("resume", payload, f"ctl-exc-{index}") == {
            "ok": False,
            "error": "IDEMPOTENCY_CONFLICT",
        }
        # Unknown-effect exception is not cached; retrying the same request executes it.
        by_id = {row["account_id"]: row for row in books.list()}
        assert by_id[account_id]["state"] == "running"
        retry = books.command("pause", payload, f"ctl-exc-{index}")
        assert retry == {
            "ok": True,
            "account_id": account_id,
            "state": "paused",
            "revision": 2,
        }
        assert {row["account_id"]: row for row in books.list()}[account_id][
            "state"
        ] == "paused"

    started = books.command(
        "start", _payload(key, pin, name="deterministic"), "open-det"
    )
    account_id = started["account_id"]
    payload = {"account_id": account_id, "expected_revision": 1}
    with monkeypatch.context() as patch:
        patch.setattr(books, "_controller", lambda meta: Fake({"ok": False}))
        reply = books.command("pause", payload, "ctl-det")
    assert reply == {"ok": False, "error": "ACCOUNT_ERROR"}
    # Deterministic controller failure did take no effect, so it is cached and replayed.
    with monkeypatch.context() as patch:
        patch.setattr(
            books,
            "_controller",
            lambda meta: (_ for _ in ()).throw(AssertionError("called")),
        )
        assert books.command("pause", payload, "ctl-det") == reply
    by_id = {row["account_id"]: row for row in books.list()}
    assert by_id[account_id]["state"] == "running"


def test_transaction_rolls_back_unexpected_failure_and_allows_retry(
    tmp_path, monkeypatch
):
    books, _root, state, _plans, key, pin = _setup(tmp_path)

    def explode(db, meta):
        raise RuntimeError("boom")

    with monkeypatch.context() as patch:
        patch.setattr(books, "_insert_account", explode)
        with pytest.raises(RuntimeError, match="boom"):
            books.command("start", _payload(key, pin), "retry-id")
    assert books.list() == []
    # The pending intent and completed Controller start survive; retry adopts them once.
    retry = books.command("start", _payload(key, pin), "retry-id")
    assert retry["ok"] is True
    assert len(books.list()) == 1
    assert retry["account_id"] in {p.name for p in (state / "accounts").iterdir()}
    assert books.command("start", _payload(key, pin), "retry-id") == retry


def test_daily_pause_resume_and_invalid_or_naive_clock(tmp_path):
    now = [datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)]
    books, root, state, plans, key, pin = _setup(
        tmp_path / "pause", clock=lambda: now[0]
    )
    receipt = books.command("start", _payload(key, pin, mode="daily"), "daily-open")
    account_id = receipt["account_id"]
    paused = books.command(
        "pause", {"account_id": account_id, "expected_revision": 1}, "pause-daily"
    )
    assert paused["ok"] is True and paused["state"] == "paused"
    books.tick()
    assert books.list()[0]["seq"] == 0
    resumed = books.command(
        "resume",
        {"account_id": account_id, "expected_revision": paused["revision"]},
        "resume-daily",
    )
    assert resumed["ok"] is True
    books.tick()
    assert books.list()[0]["seq"] == 1

    bad, _r2, state_bad, plans_bad, key_bad, pin_bad = _setup(
        tmp_path / "bad-clock", clock=lambda: "not-a-datetime"
    )
    assert bad.command("start", _payload(key_bad, pin_bad, mode="daily"), "bad-clock")[
        "ok"
    ]
    bad.tick()
    assert bad.list()[0]["seq"] == 0

    naive, _r3, _s3, _p3, key3, pin3 = _setup(
        tmp_path / "naive-clock", clock=lambda: datetime(2025, 1, 2, 15, 0)
    )
    assert naive.command("start", _payload(key3, pin3, mode="daily"), "naive-clock")[
        "ok"
    ]
    naive.tick()
    assert naive.list()[0]["seq"] == 1


def test_daily_missing_task_and_empty_active_row_are_fault_isolated(tmp_path):
    now = [datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)]
    books, _root, state, plans, key, pin = _setup(
        tmp_path / "missing", clock=lambda: now[0]
    )
    account_id = books.command("start", _payload(key, pin, mode="daily"), "d-missing")[
        "account_id"
    ]
    (state / "accounts" / account_id / "tasks.sqlite").unlink()
    restarted = Books(state.parent / "published", state, plans, clock=lambda: now[0])
    restarted.tick()
    summary = restarted.list()[0]
    assert summary["seq"] == 0 and summary["state"] == "running"

    other, _root2, state2, plans2, key2, pin2 = _setup(
        tmp_path / "empty", clock=lambda: now[0]
    )
    account2 = other.command("start", _payload(key2, pin2, mode="daily"), "d-empty")[
        "account_id"
    ]
    with sqlite3.connect(state2 / "accounts" / account2 / "tasks.sqlite") as db:
        db.execute("DELETE FROM active")
    restarted2 = Books(
        state2.parent / "published", state2, plans2, clock=lambda: now[0]
    )
    restarted2.tick()
    assert restarted2.list()[0]["seq"] == 0


def test_daily_after_status_failure_and_no_advance_branches(tmp_path, monkeypatch):
    day = datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)
    books, _root, _state, _plans, key, pin = _setup(tmp_path, clock=lambda: day)
    account_id = books.command("start", _payload(key, pin, mode="daily"), "d-edge")[
        "account_id"
    ]
    meta = books._meta(account_id)
    original_status = SimulationAccount.status
    calls = []

    def stat(self):
        calls.append(1)
        if len(calls) == 1:
            return {"state": "running", "seq": 0}
        if len(calls) == 2:
            return original_status(self)
        raise RuntimeError("after status failed")

    with monkeypatch.context() as patch:
        patch.setattr(SimulationAccount, "status", stat)
        books._tick_one(meta)
    assert len(calls) == 3
    assert books._meta(account_id)["daily_last_day"] is None
    summary = books.list()[0]
    assert summary["state"] == "error"
    assert summary["fault"]["code"] == "DAILY_LEDGER_UNREADABLE"
    books.tick()  # next tick converges pending and clears the fault
    assert books._meta(account_id)["daily_last_day"] == "2025-01-02"
    assert books.list()[0]["seq"] == 1
    assert "fault" not in books.list()[0]

    # A no-op controller tick leaves seq unchanged and does not consume the day quota.
    day2 = datetime(2025, 1, 3, 15, 0, tzinfo=timezone.utc)
    books2, _r2, _s2, _p2, key2, pin2 = _setup(tmp_path / "noop", clock=lambda: day2)
    id2 = books2.command("start", _payload(key2, pin2, mode="daily"), "d-noop")[
        "account_id"
    ]
    meta2 = books2._meta(id2)
    with monkeypatch.context() as patch:
        patch.setattr(Controller, "tick", lambda self: None)
        books2._tick_one(meta2)
    assert books2._meta(id2)["daily_last_day"] is None
    assert books2.list()[0]["seq"] == 0
    books2.tick()
    assert books2.list()[0]["seq"] == 1

    # seq at the end of the plan only completes a delayed auto-stop, never another event.
    day3 = datetime(2025, 1, 4, 15, 0, tzinfo=timezone.utc)
    books3, _r3, _s3, _p3, key3, pin3 = _setup(
        tmp_path / "exhausted", clock=lambda: day3
    )
    id3 = books3.command("start", _payload(key3, pin3, mode="daily"), "d-exhausted")[
        "account_id"
    ]
    meta3 = books3._meta(id3)
    ticked = []
    with monkeypatch.context() as patch:
        patch.setattr(
            SimulationAccount,
            "status",
            lambda self: {"state": "running", "seq": len(EVENTS)},
        )
        patch.setattr(Controller, "tick", lambda self: ticked.append(1))
        books3._tick_one(meta3)
    assert ticked == [1]
    assert books3._meta(id3)["daily_last_day"] is None


def test_missing_ledger_is_reported_not_silently_recreated(tmp_path):
    books, _root, state, _plans, key, pin = _setup(tmp_path)
    broken = books.command("start", _payload(key, pin, name="broken"), "broken")[
        "account_id"
    ]
    healthy = books.command("start", _payload(key, pin, name="healthy"), "healthy")[
        "account_id"
    ]
    ledger = [
        p
        for p in (state / "accounts" / broken).glob("*.sqlite")
        if p.name != "tasks.sqlite"
    ][0]
    ledger.unlink()
    reply = books.command(
        "pause", {"account_id": broken, "expected_revision": 1}, "pause-broken"
    )
    assert reply == {"ok": False, "error": "ACCOUNT_NOT_FOUND"}
    summaries = {row["account_id"]: row for row in books.list()}
    assert summaries[broken]["state"] == "error"
    assert summaries[healthy]["state"] == "running"
    books.tick()
    after = {row["account_id"]: row for row in books.list()}
    assert after[healthy]["seq"] == 1
    assert after[broken]["state"] == "error"


def test_daily_restart_after_event_commit_keeps_the_day_quota(tmp_path, monkeypatch):
    day = datetime(2025, 1, 6, 15, tzinfo=timezone.utc)
    books, root, state, plans, key, pin = _setup(tmp_path, clock=lambda: day)
    aid = books.command("start", _payload(key, pin, mode="daily"), "open")["account_id"]
    tick = Controller.tick

    def interrupt(controller):
        tick(controller)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(Controller, "tick", interrupt)
        with pytest.raises(KeyboardInterrupt):
            books.tick()
    restored = Books(root, state, plans, clock=lambda: day)
    restored.tick()
    assert restored.detail(aid)["seq"] == 1
    assert restored._meta(aid)["daily_last_day"] == "2025-01-06"
    day = day.replace(day=7)
    restored.tick()
    assert restored.detail(aid)["seq"] == 2


def test_recovery_quarantines_orphan_instead_of_removing_ledger(tmp_path):
    books, root, state, plans, key, pin = _setup(tmp_path)
    abandoned = state / "accounts" / "acct-orphan"
    abandoned.mkdir()
    (abandoned / "ledger.sqlite").write_bytes(b"preserve")
    assert Books(root, state, plans).list() == []
    assert not abandoned.exists()
    assert [f.read_bytes() for f in (state / "quarantine").glob("*/ledger.sqlite")] == [
        b"preserve"
    ]
    issued = books.command("start", _payload(key, pin), "s")
    assert (
        issued["ok"] and books.receipt("s") == issued and books.receipt("none") is None
    )


def test_tick_failure_is_visible_durable_redacted_and_recovers(tmp_path, monkeypatch):
    books, root, state, plans, key, pin = _setup(tmp_path)
    first = books.command("start", _payload(key, pin), "A")["account_id"]
    second = books.command("start", _payload(key, pin), "B")["account_id"]
    tick = books._tick_one

    def fail(meta):
        if meta["account_id"] == first:
            raise RuntimeError("/private/credentials")
        tick(meta)

    monkeypatch.setattr(books, "_tick_one", fail)
    books.tick()
    recovered = Books(root, state, plans)
    assert recovered.detail(second)["seq"] == 1
    data = {r["account_id"]: r for r in recovered.list()}
    assert data[first]["tick_error"] == "RETRY_PENDING" and "private" not in str(
        data[first]
    )
    recovered.tick()
    assert recovered.detail(first)["seq"] == 1 and not recovered.list()[0].get(
        "tick_error"
    )
