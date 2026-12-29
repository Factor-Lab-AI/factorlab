"""Replay journal restart, conflict, response binding and single-writer checks."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from factorlab.six.checkpoint import ReplayJournal

BINDING = {"dataset": "a" * 64, "factor": "b" * 64, "model": "c" * 64, "seed": 42}
REQUEST = {"request_id": "req-1", "symbol": "甲", "events": [{"price": 1.5}]}


def _json(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def _sha(data):
    return hashlib.sha256(_json(data).encode()).hexdigest()


def _report(request):
    return {
        "request_id": request["request_id"],
        "request_sha256": _sha(request),
        "status": "completed",
        "fills": [{"price": 1.5}],
        "nav": [],
        "total_return": 0.0,
        "max_drawdown": 0.0,
        "sharpe": None,
        "excess_return": None,
    }


def _unexpected(request):
    pytest.fail("must not replay a cached or conflicting request")


def test_exact_canonical_replay_restart_and_copy_isolation(tmp_path):
    path = tmp_path / "jobs" / "run.db"
    binding = BINDING.copy()
    journal = ReplayJournal(path, binding, _report)
    binding["seed"] = 99
    returned = journal(REQUEST)
    assert returned == _report(REQUEST)
    returned["fills"].clear()
    a, b = journal.completed("req-1")
    a["events"].clear()
    b["fills"].clear()
    reopened = ReplayJournal(path, dict(reversed(list(BINDING.items()))), _unexpected)
    assert reopened(dict(reversed(list(REQUEST.items())))) == _report(REQUEST)
    assert reopened.completed("req-1") == (REQUEST, _report(REQUEST))
    with closing(sqlite3.connect(path)) as db:
        row = db.execute(
            "SELECT request_json,request_sha256,report_json,report_sha256 FROM replay"
        ).fetchone()
        assert row == (_json(REQUEST), _sha(REQUEST), _json(_report(REQUEST)), _sha(_report(REQUEST)))
    with pytest.raises(ValueError, match="REQUEST_CONFLICT"):
        reopened({**REQUEST, "symbol": "other"})
    for key in BINDING:
        with pytest.raises(ValueError, match="BINDING_CONFLICT"):
            ReplayJournal(path, {**BINDING, key: "d" * 64}, _unexpected)


@pytest.mark.parametrize(
    "response",
    [
        None,
        {},
        {"request_id": "other"},
        {"request_sha256": "d" * 64},
        {"request_id": "req-1", "request_sha256": "f" * 64},
        {"request_id": "req-1", "status": "failed"},
        {"request_id": "req-1", "ok": False},
        {"request_id": "req-1", "value": float("nan")},
    ],
)
def test_unbound_or_failed_report_never_becomes_completed(tmp_path, response):
    path = tmp_path / "jobs.db"
    journal = ReplayJournal(path, BINDING, lambda _: response)
    with pytest.raises(ValueError):
        journal(REQUEST)
    with pytest.raises(KeyError):
        journal.completed("req-1")
    assert ReplayJournal(path, BINDING, _report)(REQUEST) == _report(REQUEST)


def test_failed_callback_leaves_frozen_request_and_retries_without_poisoning(tmp_path):
    path = tmp_path / "jobs.db"

    def interrupt(request):
        request["events"].clear()
        raise TimeoutError("offline")

    journal = ReplayJournal(path, BINDING, interrupt)
    with pytest.raises(KeyError):
        journal.completed("never-started")
    with pytest.raises(TimeoutError):
        journal(REQUEST)
    assert REQUEST["events"]

    def digest_only(request):
        return {"request_sha256": _sha(request)}

    retry = ReplayJournal(path, BINDING, digest_only)
    with pytest.raises(ValueError, match="REQUEST_CONFLICT"):
        retry({**REQUEST, "events": []})
    assert retry(REQUEST) == {"request_sha256": _sha(REQUEST)}


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE replay SET request_json='{}'",
        "UPDATE replay SET request_json=x'00ff'",
        "UPDATE replay SET report_json=NULL",
        "UPDATE replay SET report_json='{}'",
        "UPDATE replay SET report_sha256=NULL",
        "UPDATE replay SET request_sha256='wrong'",
        "UPDATE replay SET request_id='other'",
        "DELETE FROM replay",
        "DELETE FROM binding",
        "DROP TABLE replay",
    ],
)
def test_any_damage_blocks_cached_reuse_and_reopen(tmp_path, sql):
    path = tmp_path / "jobs.db"
    journal = ReplayJournal(path, BINDING, _report)
    journal(REQUEST)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(sql)
    with pytest.raises(ValueError):
        journal.completed("req-1")
    with pytest.raises(ValueError):
        ReplayJournal(path, BINDING, _unexpected)


def test_two_writers_call_replay_once(tmp_path):
    path = tmp_path / "jobs.db"
    barrier = Barrier(2)
    calls = []

    def replay(request):
        calls.append(request["request_id"])
        return {"request_id": request["request_id"]}

    def worker(journal):
        barrier.wait(timeout=5)
        return journal(REQUEST)

    journals = [ReplayJournal(path, BINDING, replay) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(worker, journals)) == [{"request_id": "req-1"}] * 2
    assert calls == ["req-1"]


def test_invalid_requests_and_non_journal_file_fail_closed(tmp_path):
    path = tmp_path / "jobs.db"
    with pytest.raises(ValueError):
        ReplayJournal(path, {}, _unexpected)
    journal = ReplayJournal(path, BINDING, _unexpected)
    for invalid in (
        {},
        {"request_id": " "},
        {"request_id": 123},
        {"request_id": "a", "value": float("inf")},
    ):
        with pytest.raises(ValueError):
            journal(invalid)
    path.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        ReplayJournal(path, BINDING, _unexpected)


def test_process_exit_during_callback_recovers_only_the_frozen_job(tmp_path):
    path = tmp_path / "worker.db"
    code = """
import os,sys,json
from pathlib import Path
from factorlab.six.checkpoint import ReplayJournal
journal=ReplayJournal(Path(sys.argv[1]),json.loads(sys.argv[2]),lambda _:os._exit(53))
journal(json.loads(sys.argv[3]))
"""
    result = subprocess.run(
        [sys.executable, "-B", "-S", "-c", code, str(path), _json(BINDING), _json(REQUEST)],
        timeout=10,
        check=False,
    )
    assert result.returncode == 53
    recovered = ReplayJournal(path, BINDING, _report)
    with pytest.raises(KeyError):
        recovered.completed("req-1")
    with pytest.raises(ValueError, match="REQUEST_CONFLICT"):
        recovered({**REQUEST, "symbol": "Y"})
    assert recovered(REQUEST) == _report(REQUEST)


def test_rejects_callback_input_mutation_and_lossy_json(tmp_path):
    def mutate(request):
        request["events"].clear()
        return {"request_id": "req-1"}

    journal = ReplayJournal(tmp_path / "jobs.db", BINDING, mutate)
    with pytest.raises(ValueError, match="INVALID_JSON"):
        journal({**REQUEST, "invalid": (1, 2)})
    with pytest.raises(ValueError, match="REQUEST_MUTATED"):
        journal(REQUEST)
    with pytest.raises(KeyError):
        journal.completed("req-1")
