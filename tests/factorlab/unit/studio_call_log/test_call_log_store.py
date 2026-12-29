"""Unit tests for the SQLite Studio 2.1 model call ledger."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from factorlab.jobs.call_log import begin, finish, list_calls, recover

PROJECT_ROOT = Path(__file__).resolve().parents[4]

FIELDS = {
    "id",
    "run_id",
    "handoff_id",
    "role",
    "profile_id",
    "provider",
    "model",
    "effort",
    "mode",
    "state",
    "error",
    "started_at",
    "elapsed_ms",
    "cost_usd",
}


def make_run(
    run_id="run-1",
    handoff_id="ho-1",
    role=None,
    revision=1,
    design=None,
    context=None,
):
    if context is None:
        context = {}
        if role is not None:
            context = {"role": role}
    handoff = {"handoff_id": handoff_id, "context": context}
    config = {"name": "job", "layer": "L2", "dataset": "demo"}
    if design is not None:
        config["design"] = design
    return {
        "run_id": run_id,
        "revision": revision,
        "config": config,
        "handoff": handoff,
        "state": "waiting",
        "trials": [],
    }


def make_profile(
    profile_id="prof-1",
    mode="cli",
    provider="LOCAL",
    model="model-1",
    effort="high",
):
    data = {
        "id": profile_id,
        "name": "profile",
        "mode": mode,
        "provider": provider,
        "model": model,
        "revision": "a" * 64,
    }
    if effort is not None:
        data["effort"] = effort
    return data


def error_code(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc)
    return None


def snapshot_files(folder: Path) -> dict[str, bytes]:
    if not folder.exists():
        return {}
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def require_row(value):
    assert isinstance(value, dict), f"expected call row, got {value!r}"
    return value


def parse_started(row: dict) -> datetime:
    started = datetime.fromisoformat(row["started_at"])
    assert started.tzinfo is not None
    assert started.utcoffset() is not None
    return started


def test_auto_claim_creates_running_row_and_replay(tmp_path):
    state = tmp_path / "state"
    assert list_calls(state, "run-1") == []
    assert not state.exists()
    assert error_code(lambda: list_calls(state, "")) == "INVALID_RUN"
    assert error_code(lambda: list_calls(state, None)) == "INVALID_RUN"
    assert error_code(lambda: list_calls(123, "run-1")) == "INVALID_STATE"

    file_state = tmp_path / "state-file"
    file_state.write_text("not a directory", encoding="utf-8")
    assert error_code(lambda: list_calls(file_state, "run-1")) == "INVALID_STATE"
    assert (
        error_code(lambda: begin(file_state, make_run(), make_profile()))
        == "INVALID_STATE"
    )

    assert (
        error_code(lambda: begin(state, {"run_id": "run-1"}, make_profile()))
        == "INVALID_RUN"
    )
    assert (
        error_code(lambda: begin(state, make_run(), {"id": "prof-1"}))
        == "INVALID_PROFILE"
    )
    assert (
        error_code(lambda: begin(state, make_run(), make_profile(mode="manual")))
        == "INVALID_PROFILE"
    )
    assert (
        error_code(lambda: begin(state, make_run(revision=True), make_profile()))
        == "INVALID_RUN"
    )
    assert (
        error_code(
            lambda: begin(state, make_run(), make_profile(), command_id="   ")
        )
        == "INVALID_COMMAND_ID"
    )
    assert (
        error_code(lambda: begin(state, make_run(), make_profile(), actor=""))
        == "INVALID_ACTOR"
    )
    assert not state.exists()

    row = require_row(begin(state, make_run(role="researcher"), make_profile()))
    assert set(row) == FIELDS
    assert isinstance(row["id"], str) and row["id"]
    assert row["run_id"] == "run-1"
    assert row["handoff_id"] == "ho-1"
    assert row["role"] == "researcher"
    assert row["profile_id"] == "prof-1"
    assert row["provider"] == "LOCAL"
    assert row["model"] == "model-1"
    assert row["effort"] == "high"
    assert row["mode"] == "cli"
    assert row["state"] == "running"
    assert row["error"] == ""
    assert row["elapsed_ms"] is None
    assert row["cost_usd"] is None
    parse_started(row)
    assert list_calls(state, "run-1") == [row]
    assert list_calls(state, "run-2") == []

    before_replay = snapshot_files(state)
    assert (
        begin(state, make_run(role="researcher"), make_profile()) is None
    )
    assert list_calls(state, "run-1") == [row]
    assert snapshot_files(state) == before_replay

    row2 = require_row(
        begin(
            state,
            make_run(handoff_id="ho-2", role="lead", revision=2),
            make_profile(
                profile_id="prof-2",
                mode="compatible",
                provider="OPENAI",
                model="gpt-5",
                effort=None,
            ),
        )
    )
    assert row2["id"] != row["id"]
    assert row2["effort"] == ""
    assert row2["mode"] == "compatible"
    assert row2["provider"] == "OPENAI"
    assert row2["model"] == "gpt-5"

    row3 = require_row(
        begin(state, make_run(handoff_id="ho-3", context={}), make_profile())
    )
    assert row3["role"] == "legacy"
    assert list_calls(state, "run-1") == [row, row2, row3]

    row4 = require_row(
        begin(
            state,
            make_run(run_id="run-2", handoff_id="ho-1"),
            make_profile(),
        )
    )
    assert list_calls(state, "run-2") == [row4]
    assert list_calls(state, "run-1") == [row, row2, row3]

    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    (corrupt / "studio_call_log.sqlite").write_bytes(b"not a sqlite database")
    assert error_code(lambda: list_calls(corrupt, "run-1")) == "CALL_LOG_INVALID"
    assert (
        error_code(lambda: begin(corrupt, make_run(), make_profile()))
        == "CALL_LOG_INVALID"
    )


def test_concurrent_auto_claim_is_atomic(tmp_path):
    state = tmp_path / "state"
    workers = 8
    barrier = threading.Barrier(workers)

    def claim():
        barrier.wait()
        return begin(state, make_run(role="lead"), make_profile())

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda _: claim(), range(workers)))
    created = [result for result in results if result is not None]
    assert len(created) == 1
    assert results.count(None) == workers - 1
    assert list_calls(state, "run-1") == created


def test_cross_process_auto_claim_is_atomic(tmp_path):
    state = tmp_path / "state"
    script = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from factorlab.jobs.call_log import begin\n"
        "state = Path(sys.argv[1])\n"
        "run = json.loads(sys.argv[2])\n"
        "profile = json.loads(sys.argv[3])\n"
        "row = begin(state, run, profile)\n"
        'print("created" if row is not None else "none")\n'
    )
    run_json = json.dumps(make_run(role="engineer"))
    profile_json = json.dumps(make_profile(effort=""))
    env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
    processes = [
        subprocess.Popen(
            [sys.executable, "-B", "-c", script, str(state), run_json, profile_json],
            cwd=PROJECT_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    outcomes = []
    for process in processes:
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 0, stderr
        outcomes.append(stdout.strip())
    assert outcomes.count("created") == 1
    assert outcomes.count("none") == 3
    assert len(list_calls(state, "run-1")) == 1


def test_finish_records_terminal_outcome(tmp_path):
    state = tmp_path / "state"
    success = require_row(
        begin(state, make_run(handoff_id="ho-ok", role="lead"), make_profile())
    )
    started = success["started_at"]
    assert finish(state, success["id"], cost_usd=0.25) is None
    rows = list_calls(state, "run-1")
    assert len(rows) == 1
    done = rows[0]
    assert done["state"] == "success"
    assert done["error"] == ""
    assert type(done["elapsed_ms"]) is int
    assert done["elapsed_ms"] >= 0
    assert done["cost_usd"] == 0.25
    assert type(done["cost_usd"]) is float
    assert done["started_at"] == started
    immutable = {"state", "error", "elapsed_ms", "cost_usd"}
    assert {k: v for k, v in done.items() if k not in immutable} == {
        k: v for k, v in success.items() if k not in immutable
    }

    failed_row = require_row(
        begin(state, make_run(handoff_id="ho-fail", role="engineer"), make_profile())
    )
    finish(state, failed_row["id"], error="TIMEOUT", cost_usd=0)
    stored = list_calls(state, "run-1")[1]
    assert stored["state"] == "failed"
    assert stored["error"] == "TIMEOUT"
    assert stored["cost_usd"] == 0.0
    assert type(stored["cost_usd"]) is float
    assert type(stored["elapsed_ms"]) is int
    assert stored["elapsed_ms"] >= 0

    unsafe = require_row(
        begin(state, make_run(handoff_id="ho-unsafe"), make_profile())
    )
    finish(state, unsafe["id"], error="HTTP 500: token=sk-secret /tmp/private.py")
    stored = list_calls(state, "run-1")[2]
    assert stored["state"] == "failed"
    assert stored["error"] == "MODEL_ERROR"
    assert "sk-secret" not in stored["error"]
    assert "/tmp" not in stored["error"]
    assert stored["cost_usd"] is None

    boundary = require_row(
        begin(state, make_run(handoff_id="ho-safe"), make_profile())
    )
    finish(state, boundary["id"], error="RATE_LIMIT_429")
    stored = list_calls(state, "run-1")[3]
    assert stored["state"] == "failed"
    assert stored["error"] == "RATE_LIMIT_429"


def test_finish_guards_and_monotonic(tmp_path):
    state = tmp_path / "state"
    assert error_code(lambda: finish(state, "")) == "INVALID_CALL_ID"
    assert error_code(lambda: finish(state, 123)) == "INVALID_CALL_ID"
    assert error_code(lambda: finish(state, "call-x")) == "CALL_NOT_FOUND"
    assert not state.exists()

    file_state = tmp_path / "file"
    file_state.write_text("x", encoding="utf-8")
    assert error_code(lambda: finish(file_state, "call-x")) == "INVALID_STATE"

    row = require_row(begin(state, make_run(handoff_id="ho-1"), make_profile()))
    for bad_cost in (-0.01, float("nan"), float("inf"), True, "1"):
        assert (
            error_code(lambda cost=bad_cost: finish(state, row["id"], cost_usd=cost))
            == "INVALID_COST"
        )
    assert list_calls(state, "run-1")[0]["state"] == "running"
    finish(state, row["id"], error="E_SAFE", cost_usd=1.5)
    done = list_calls(state, "run-1")[0]
    assert done["state"] == "failed"
    assert done["error"] == "E_SAFE"
    assert done["cost_usd"] == 1.5

    before = list_calls(state, "run-1")
    files_before = snapshot_files(state)
    finish(state, row["id"], error="", cost_usd=9.0)
    finish(state, row["id"], error="TIMEOUT", cost_usd=0.0)
    assert list_calls(state, "run-1") == before
    assert snapshot_files(state) == files_before

    other = require_row(begin(state, make_run(handoff_id="ho-2"), make_profile()))
    finish(state, other["id"])
    ok = list_calls(state, "run-1")[1]
    assert ok["state"] == "success"
    assert ok["error"] == ""
    assert ok["cost_usd"] is None
    finish(state, other["id"], error="TIMEOUT", cost_usd=5.0)
    assert list_calls(state, "run-1")[1] == ok

    assert error_code(lambda: finish(state, "not-a-call")) == "CALL_NOT_FOUND"
    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    (corrupt / "studio_call_log.sqlite").write_bytes(b"broken")
    assert error_code(lambda: finish(corrupt, "call-x")) == "CALL_LOG_INVALID"


def test_recover_interrupts_running_and_preserves_terminal(tmp_path):
    absent = tmp_path / "absent"
    recover(absent)
    assert not absent.exists()

    file_state = tmp_path / "file"
    file_state.write_text("x", encoding="utf-8")
    assert error_code(lambda: recover(file_state)) == "INVALID_STATE"

    state = tmp_path / "state"
    running1 = require_row(
        begin(state, make_run(handoff_id="ho-1", role="lead"), make_profile())
    )
    require_row(begin(state, make_run(handoff_id="ho-2", role="engineer"), make_profile()))
    done_ok = require_row(
        begin(state, make_run(handoff_id="ho-3", role="reviewer"), make_profile())
    )
    finish(state, done_ok["id"], cost_usd=0.5)
    done_fail = require_row(
        begin(state, make_run(handoff_id="ho-4", role="analyst"), make_profile())
    )
    finish(state, done_fail["id"], error="TIMEOUT", cost_usd=0.1)
    require_row(
        begin(
            state,
            make_run(run_id="run-2", handoff_id="ho-1", role="researcher"),
            make_profile(),
        )
    )

    before = list_calls(state, "run-1")
    assert [row["state"] for row in before] == [
        "running",
        "running",
        "success",
        "failed",
    ]

    assert recover(state) is None
    rows = list_calls(state, "run-1")
    assert [row["state"] for row in rows] == [
        "interrupted",
        "interrupted",
        "success",
        "failed",
    ]
    for row in rows[:2]:
        assert row["error"] == "INTERRUPTED"
        assert type(row["elapsed_ms"]) is int
        assert row["elapsed_ms"] >= 0
        assert row["cost_usd"] is None
    assert rows[2] == before[2]
    assert rows[3] == before[3]
    for original, updated in zip(before[:2], rows[:2]):
        assert updated["started_at"] == original["started_at"]
        assert updated["id"] == original["id"]
        assert updated["role"] == original["role"]

    other_rows = list_calls(state, "run-2")
    assert len(other_rows) == 1
    assert other_rows[0]["state"] == "interrupted"
    assert other_rows[0]["error"] == "INTERRUPTED"
    assert other_rows[0]["elapsed_ms"] >= 0

    files_before = snapshot_files(state)
    recover(state)
    assert snapshot_files(state) == files_before
    assert list_calls(state, "run-1") == rows

    finish(state, running1["id"])
    finish(state, running1["id"], error="TIMEOUT", cost_usd=10.0)
    assert list_calls(state, "run-1") == rows

    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    (corrupt / "studio_call_log.sqlite").write_bytes(b"broken")
    assert error_code(lambda: recover(corrupt)) == "CALL_LOG_INVALID"


def test_recover_committed_marks_success(tmp_path):
    absent = tmp_path / "absent"
    assert (
        error_code(lambda: recover(absent, committed="not-callable"))
        == "INVALID_COMMITTED"
    )
    assert not absent.exists()

    state = tmp_path / "state"
    committed_call = require_row(
        begin(state, make_run(handoff_id="ho-1", role="lead"), make_profile())
    )
    raising_call = require_row(
        begin(state, make_run(handoff_id="ho-2", role="engineer"), make_profile())
    )
    declined_call = require_row(
        begin(state, make_run(handoff_id="ho-3", role="reviewer"), make_profile())
    )
    done_success = require_row(
        begin(state, make_run(handoff_id="ho-4", role="analyst"), make_profile())
    )
    finish(state, done_success["id"])
    done_failed = require_row(
        begin(state, make_run(handoff_id="ho-5", role="analyst"), make_profile())
    )
    finish(state, done_failed["id"], error="TIMEOUT")
    before = list_calls(state, "run-1")

    seen = []

    def committed(call_id):
        seen.append(call_id)
        if call_id == committed_call["id"]:
            return True
        if call_id == raising_call["id"]:
            raise RuntimeError("lookup failed")
        return False

    assert recover(state, committed=committed) is None
    assert seen == [committed_call["id"], raising_call["id"], declined_call["id"]]

    rows = list_calls(state, "run-1")
    assert [row["state"] for row in rows] == [
        "success",
        "interrupted",
        "interrupted",
        "success",
        "failed",
    ]
    assert rows[0]["error"] == ""
    assert type(rows[0]["elapsed_ms"]) is int
    assert rows[0]["elapsed_ms"] >= 0
    assert rows[0]["cost_usd"] is None
    assert rows[1]["error"] == "INTERRUPTED"
    assert rows[2]["error"] == "INTERRUPTED"
    assert rows[3] == before[3]
    assert rows[4] == before[4]

    finish(state, committed_call["id"], error="TIMEOUT", cost_usd=2.0)
    assert list_calls(state, "run-1") == rows

    files_before = snapshot_files(state)
    recover(state, committed=committed)
    assert seen == [committed_call["id"], raising_call["id"], declined_call["id"]]
    assert snapshot_files(state) == files_before

    state2 = tmp_path / "state2"
    first = require_row(begin(state2, make_run(handoff_id="a"), make_profile()))
    second = require_row(begin(state2, make_run(handoff_id="b"), make_profile()))
    recover(state2, committed=lambda call_id: True)
    all_rows = list_calls(state2, "run-1")
    assert [row["state"] for row in all_rows] == ["success", "success"]
    assert {row["id"] for row in all_rows} == {first["id"], second["id"]}
    assert all(row["error"] == "" for row in all_rows)
    assert all(
        type(row["elapsed_ms"]) is int and row["elapsed_ms"] >= 0
        for row in all_rows
    )

    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    (corrupt / "studio_call_log.sqlite").write_bytes(b"broken")
    assert (
        error_code(lambda: recover(corrupt, committed=lambda call_id: True))
        == "CALL_LOG_INVALID"
    )


def test_retry_after_failed_and_interrupted(tmp_path):
    state = tmp_path / "state"
    auto = require_row(
        begin(
            state,
            make_run(handoff_id="ho-1", role="researcher", revision=1),
            make_profile(profile_id="prof-a", model="model-a"),
        )
    )
    finish(state, auto["id"], error="TIMEOUT", cost_usd=0.5)
    retry = require_row(
        begin(
            state,
            make_run(handoff_id="ho-1", role="researcher", revision=2),
            make_profile(
                profile_id="prof-b",
                mode="command",
                provider="CUSTOM",
                model="model-b",
                effort="",
            ),
            command_id="cmd-retry-1",
            actor="operator-1",
            previous_id=auto["id"],
        )
    )
    assert set(retry) == FIELDS
    assert retry["id"] != auto["id"]
    assert retry["run_id"] == "run-1"
    assert retry["handoff_id"] == "ho-1"
    assert retry["role"] == "researcher"
    assert retry["profile_id"] == "prof-b"
    assert retry["provider"] == "CUSTOM"
    assert retry["model"] == "model-b"
    assert retry["effort"] == ""
    assert retry["mode"] == "command"
    assert retry["state"] == "running"
    assert retry["error"] == ""
    assert retry["elapsed_ms"] is None
    assert retry["cost_usd"] is None
    parse_started(retry)
    rows = list_calls(state, "run-1")
    assert [row["id"] for row in rows] == [auto["id"], retry["id"]]
    assert rows[0]["state"] == "failed"
    assert rows[0]["cost_usd"] == 0.5

    finish(state, retry["id"], error="TIMEOUT")
    retry2 = require_row(
        begin(
            state,
            make_run(handoff_id="ho-1", role="researcher", revision=3),
            make_profile(profile_id="prof-a", model="model-a"),
            command_id="cmd-retry-2",
            previous_id=retry["id"],
        )
    )
    assert retry2["id"] not in {auto["id"], retry["id"]}
    assert retry2["profile_id"] == "prof-a"
    rows = list_calls(state, "run-1")
    assert [row["id"] for row in rows] == [auto["id"], retry["id"], retry2["id"]]
    assert [row["state"] for row in rows] == ["failed", "failed", "running"]

    auto2 = require_row(
        begin(
            state,
            make_run(handoff_id="ho-2", role="engineer", revision=1),
            make_profile(),
        )
    )
    finish(state, retry2["id"], error="TIMEOUT")
    recover(state)
    assert [row["state"] for row in list_calls(state, "run-1")] == [
        "failed",
        "failed",
        "failed",
        "interrupted",
    ]
    retry3 = require_row(
        begin(
            state,
            make_run(handoff_id="ho-2", role="engineer", revision=2),
            make_profile(
                profile_id="prof-c",
                mode="cli",
                provider="LOCAL",
                model="model-c",
                effort="medium",
            ),
            command_id="cmd-retry-3",
            previous_id=auto2["id"],
        )
    )
    assert retry3["profile_id"] == "prof-c"
    assert retry3["effort"] == "medium"
    rows = list_calls(state, "run-1")
    assert [row["id"] for row in rows] == [
        auto["id"],
        retry["id"],
        retry2["id"],
        auto2["id"],
        retry3["id"],
    ]
    assert [row["state"] for row in rows] == [
        "failed",
        "failed",
        "failed",
        "interrupted",
        "running",
    ]

    assert (
        begin(
            state,
            make_run(handoff_id="ho-1", role="researcher", revision=4),
            make_profile(),
        )
        is None
    )
    assert len(list_calls(state, "run-1")) == 5


def test_retry_rejects_preconditions(tmp_path):
    state = tmp_path / "state"
    run1 = make_run(handoff_id="ho-1", role="lead", revision=1)
    run1_r2 = make_run(handoff_id="ho-1", role="lead", revision=2)
    profile = make_profile()
    assert (
        error_code(
            lambda: begin(
                state, run1_r2, profile, command_id="cmd", previous_id="call-prev"
            )
        )
        == "PREVIOUS_NOT_FOUND"
    )
    assert not state.exists()
    assert (
        error_code(
            lambda: begin(state, run1_r2, profile, command_id="cmd", previous_id="")
        )
        == "INVALID_PREVIOUS_ID"
    )
    assert (
        error_code(
            lambda: begin(state, run1_r2, profile, command_id="cmd", previous_id=" bad")
        )
        == "INVALID_PREVIOUS_ID"
    )
    assert not state.exists()

    auto = require_row(begin(state, run1, profile))
    assert (
        error_code(
            lambda: begin(
                state, run1_r2, profile, command_id="cmd", previous_id=auto["id"]
            )
        )
        == "RETRY_NOT_ALLOWED"
    )
    assert (
        error_code(
            lambda: begin(
                state,
                make_run(handoff_id="ho-x", revision=1),
                profile,
                command_id="cmd",
                previous_id="call-x",
            )
        )
        == "PREVIOUS_NOT_FOUND"
    )
    assert len(list_calls(state, "run-1")) == 1

    finish(state, auto["id"], error="TIMEOUT")
    assert (
        error_code(
            lambda: begin(
                state, run1_r2, profile, command_id="cmd", previous_id="other"
            )
        )
        == "PREVIOUS_MISMATCH"
    )
    assert (
        error_code(
            lambda: begin(
                state, run1, profile, command_id="cmd", previous_id=auto["id"]
            )
        )
        == "REVISION_CONFLICT"
    )
    assert (
        error_code(
            lambda: begin(
                state,
                make_run(handoff_id="ho-1", revision=0),
                profile,
                command_id="cmd",
                previous_id=auto["id"],
            )
        )
        == "REVISION_CONFLICT"
    )
    assert len(list_calls(state, "run-1")) == 1

    retry = require_row(
        begin(
            state, run1_r2, profile, command_id="cmd-1", previous_id=auto["id"]
        )
    )
    finish(state, retry["id"])
    assert (
        error_code(
            lambda: begin(
                state,
                make_run(handoff_id="ho-1", revision=3),
                profile,
                command_id="cmd-2",
                previous_id=retry["id"],
            )
        )
        == "RETRY_NOT_ALLOWED"
    )
    assert (
        error_code(
            lambda: begin(
                state, run1_r2, profile, command_id="cmd-3", previous_id=retry["id"]
            )
        )
        == "RETRY_NOT_ALLOWED"
    )
    assert len(list_calls(state, "run-1")) == 2

    auto2 = require_row(
        begin(state, make_run(handoff_id="ho-2", revision=5), profile)
    )
    finish(state, auto2["id"], error="TIMEOUT")
    assert (
        error_code(
            lambda: begin(
                state,
                make_run(handoff_id="ho-2", revision=5),
                profile,
                command_id="cmd-4",
                previous_id=auto2["id"],
            )
        )
        == "REVISION_CONFLICT"
    )
    retry2 = require_row(
        begin(
            state,
            make_run(handoff_id="ho-2", revision=6),
            profile,
            command_id="cmd-5",
            previous_id=auto2["id"],
        )
    )
    finish(state, retry2["id"], error="TIMEOUT")
    assert (
        error_code(
            lambda: begin(
                state,
                make_run(handoff_id="ho-2", revision=6),
                profile,
                command_id="cmd-6",
                previous_id=retry2["id"],
            )
        )
        == "REVISION_CONFLICT"
    )
    assert (
        error_code(
            lambda: begin(
                state,
                make_run(handoff_id="ho-2", revision=5),
                profile,
                command_id="cmd-7",
                previous_id=retry2["id"],
            )
        )
        == "REVISION_CONFLICT"
    )
    assert len(list_calls(state, "run-1")) == 4
    retry3 = require_row(
        begin(
            state,
            make_run(handoff_id="ho-2", revision=7),
            profile,
            command_id="cmd-8",
            previous_id=retry2["id"],
        )
    )
    assert retry3["state"] == "running"
    assert len(list_calls(state, "run-1")) == 5
    assert begin(state, make_run(handoff_id="ho-2", revision=8), profile) is None
    assert len(list_calls(state, "run-1")) == 5


def test_retry_is_atomic_concurrently(tmp_path):
    state = tmp_path / "state"
    auto = require_row(
        begin(
            state,
            make_run(handoff_id="ho-1", role="lead", revision=1),
            make_profile(),
        )
    )
    finish(state, auto["id"], error="TIMEOUT")
    workers = 6
    barrier = threading.Barrier(workers)

    def attempt(index):
        barrier.wait()
        try:
            return begin(
                state,
                make_run(handoff_id="ho-1", role="lead", revision=2),
                make_profile(),
                command_id=f"cmd-{index}",
                previous_id=auto["id"],
            )
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(attempt, range(workers)))
    created = [item for item in results if isinstance(item, dict)]
    errors = [item for item in results if isinstance(item, str)]
    assert len(created) == 1
    assert len(errors) == workers - 1
    assert set(errors) == {"PREVIOUS_MISMATCH"}
    rows = list_calls(state, "run-1")
    assert [row["id"] for row in rows] == [auto["id"], created[0]["id"]]
    assert [row["state"] for row in rows] == ["failed", "running"]


def test_design_budgets_count_all_attempts(tmp_path):
    state = tmp_path / "state"
    design = {"version": 2, "max_calls": 4, "role_limits": {"researcher": 2}}
    profile = make_profile()
    first = require_row(
        begin(
            state,
            make_run(handoff_id="ho-1", role="researcher", revision=0, design=design),
            profile,
        )
    )
    finish(state, first["id"], error="TIMEOUT")
    second = require_row(
        begin(
            state,
            make_run(handoff_id="ho-1", role="researcher", revision=1, design=design),
            profile,
            command_id="cmd-1",
            previous_id=first["id"],
        )
    )
    finish(state, second["id"], error="TIMEOUT")
    assert (
        error_code(
            lambda: begin(
                state,
                make_run(
                    handoff_id="ho-1", role="researcher", revision=2, design=design
                ),
                profile,
                command_id="cmd-2",
                previous_id=second["id"],
            )
        )
        == "CALL_LIMIT"
    )
    assert len(list_calls(state, "run-1")) == 2

    lead = require_row(
        begin(
            state,
            make_run(handoff_id="ho-2", role="lead", revision=2, design=design),
            profile,
        )
    )
    finish(state, lead["id"])
    failed_lead = require_row(
        begin(
            state,
            make_run(handoff_id="ho-3", role="lead", revision=3, design=design),
            profile,
        )
    )
    finish(state, failed_lead["id"], error="TIMEOUT")
    assert len(list_calls(state, "run-1")) == 4
    assert (
        error_code(
            lambda: begin(
                state,
                make_run(handoff_id="ho-4", role="lead", revision=4, design=design),
                profile,
            )
        )
        == "CALL_LIMIT"
    )
    assert (
        error_code(
            lambda: begin(
                state,
                make_run(handoff_id="ho-3", role="lead", revision=4, design=design),
                profile,
                command_id="cmd-3",
                previous_id=failed_lead["id"],
            )
        )
        == "CALL_LIMIT"
    )
    rows = list_calls(state, "run-1")
    assert [row["id"] for row in rows] == [
        first["id"],
        second["id"],
        lead["id"],
        failed_lead["id"],
    ]
    assert [row["state"] for row in rows] == [
        "failed",
        "failed",
        "success",
        "failed",
    ]

    fresh = tmp_path / "fresh"
    assert (
        error_code(
            lambda: begin(
                fresh,
                make_run(
                    handoff_id="ho-1",
                    role="engineer",
                    revision=0,
                    design={"max_calls": 5, "role_limits": {"engineer": 0}},
                ),
                profile,
            )
        )
        == "CALL_LIMIT"
    )
    assert (
        error_code(
            lambda: begin(
                fresh,
                make_run(
                    handoff_id="ho-1",
                    role="lead",
                    revision=0,
                    design={"max_calls": 0},
                ),
                profile,
            )
        )
        == "CALL_LIMIT"
    )
    assert not fresh.exists()
    fresh_row = require_row(
        begin(
            fresh,
            make_run(
                handoff_id="ho-1",
                role="lead",
                revision=0,
                design={"max_calls": 5, "role_limits": {"engineer": 0}},
            ),
            profile,
        )
    )
    assert fresh_row["state"] == "running"
    assert fresh_row["role"] == "lead"

    state_v1 = tmp_path / "v1"
    v1_ids = []
    for index in range(5):
        item = require_row(
            begin(
                state_v1,
                make_run(handoff_id=f"v1-{index}", revision=index),
                profile,
            )
        )
        v1_ids.append(item["id"])
    finish(state_v1, v1_ids[0], error="TIMEOUT")
    v1_retry = require_row(
        begin(
            state_v1,
            make_run(handoff_id="v1-0", revision=5),
            profile,
            command_id="cmd-v1",
            previous_id=v1_ids[0],
        )
    )
    assert len(list_calls(state_v1, "run-1")) == 6
    assert v1_retry["id"] not in v1_ids

    limited = tmp_path / "limited"
    limited_design = {"max_calls": 2}
    interrupted = require_row(
        begin(
            limited,
            make_run(handoff_id="i-1", role="lead", revision=0, design=limited_design),
            profile,
        )
    )
    require_row(
        begin(
            limited,
            make_run(handoff_id="i-2", role="lead", revision=1, design=limited_design),
            profile,
        )
    )
    recover(limited)
    assert [row["state"] for row in list_calls(limited, "run-1")] == [
        "interrupted",
        "interrupted",
    ]
    assert (
        error_code(
            lambda: begin(
                limited,
                make_run(
                    handoff_id="i-3", role="lead", revision=2, design=limited_design
                ),
                profile,
            )
        )
        == "CALL_LIMIT"
    )
    assert (
        error_code(
            lambda: begin(
                limited,
                make_run(
                    handoff_id="i-1", role="lead", revision=2, design=limited_design
                ),
                profile,
                command_id="cmd-i",
                previous_id=interrupted["id"],
            )
        )
        == "CALL_LIMIT"
    )
    assert len(list_calls(limited, "run-1")) == 2

    malformed = tmp_path / "malformed"
    for bad_design in (
        {"max_calls": True},
        {"max_calls": -1},
        {"max_calls": 2, "role_limits": {"boss": 1}},
        {"max_calls": 2, "role_limits": {"lead": 10001}},
        {"max_calls": 2, "role_limits": None},
    ):
        assert (
            error_code(
                lambda bad=bad_design: begin(
                    malformed,
                    make_run(handoff_id="bad", revision=0, design=bad),
                    profile,
                )
            )
            == "INVALID_RUN"
        )
    assert not malformed.exists()


def test_state_path_rejects_non_directory_ancestor(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("file", encoding="utf-8")
    nested = blocker / "state"
    run = make_run(handoff_id="ho-1", revision=0)
    profile = make_profile()
    assert error_code(lambda: list_calls(nested, "run-1")) == "INVALID_STATE"
    assert error_code(lambda: begin(nested, run, profile)) == "INVALID_STATE"
    assert error_code(lambda: finish(nested, "call-1")) == "INVALID_STATE"
    assert error_code(lambda: recover(nested)) == "INVALID_STATE"
    assert (
        error_code(lambda: recover(nested, committed=lambda call_id: True))
        == "INVALID_STATE"
    )
    assert (
        error_code(
            lambda: begin(
                nested, run, profile, command_id="cmd", previous_id="prev"
            )
        )
        == "INVALID_STATE"
    )
    assert blocker.is_file()
    assert not nested.exists()


def test_unavailable_ledger_cannot_reserve_or_settle(tmp_path, monkeypatch):
    import sqlite3

    import pytest

    from factorlab.jobs import call_log

    def inaccessible(*args, **kwargs):
        raise OSError("private file")

    def broken(*args):
        raise sqlite3.OperationalError("private schema")

    db = tmp_path / "test.sqlite"
    for fault, code in [(inaccessible, "INVALID_STATE"), (broken, "CALL_LOG_INVALID")]:
        with monkeypatch.context() as patch:
            patch.setattr(call_log, "_connect", fault)
            with pytest.raises(ValueError, match=f"^{code}$"):
                call_log._init_db(db)
            with pytest.raises(ValueError, match=f"^{code}$"):
                call_log._write(db, lambda conn: None)

    first = begin(tmp_path, make_run(), make_profile())
    with monkeypatch.context() as patch:
        patch.setattr(call_log, "_flock", inaccessible)
        with pytest.raises(ValueError, match="INVALID_STATE"):
            begin(tmp_path, make_run(), make_profile())
    with monkeypatch.context() as patch:
        patch.setattr(Path, "mkdir", inaccessible)
        with pytest.raises(ValueError, match="INVALID_STATE"):
            begin(tmp_path / "new", make_run(), make_profile())
    assert list_calls(tmp_path, "run-1") == [first]


def test_two_settlements_cannot_overwrite_an_existing_receipt(tmp_path, monkeypatch):
    from factorlab.jobs import call_log

    record = begin(tmp_path, make_run(), make_profile())
    call_id = record["id"]
    lookup = call_log._lookup_row
    def settle_between_read_and_commit(db, identity):
        row = lookup(db, identity)
        with monkeypatch.context() as patch:
            patch.setattr(call_log, "_lookup_row", lookup)
            finish(tmp_path, identity, error="CANCELLED", cost_usd=0.25)
        return row
    monkeypatch.setattr(call_log, "_lookup_row", settle_between_read_and_commit)
    finish(tmp_path, call_id, cost_usd=0.0)
    settled, = list_calls(tmp_path, "run-1")
    assert settled["state"] == "failed" and settled["cost_usd"] == 0.25


def test_recovery_settles_another_reservation_during_receipt_lookup(tmp_path):
    first = begin(tmp_path, make_run(), make_profile())

    def committed(cid):
        if cid == first["id"]:
            begin(tmp_path, make_run(handoff_id="other"), make_profile())
            return True
        return False

    recover(tmp_path, committed=committed)
    assert {row["handoff_id"]: row["state"] for row in list_calls(tmp_path, "run-1")} == {
        "ho-1": "success", "other": "interrupted",
    }


def test_finish_refuses_a_missing_reservation_inside_the_write_transaction(tmp_path, monkeypatch):
    from factorlab.jobs import call_log

    row = begin(tmp_path, make_run(), make_profile())
    write = call_log._write

    def disappear(db, tx):
        write(db, lambda conn: conn.execute("DELETE FROM calls"))
        return write(db, tx)

    monkeypatch.setattr(call_log, "_write", disappear)
    assert error_code(lambda: finish(tmp_path, row["id"])) == "CALL_NOT_FOUND"
    assert not list_calls(tmp_path, "run-1")


def test_retry_checks_the_entire_handoff_even_with_an_inconsistent_earlier_row(tmp_path):
    from factorlab.jobs import call_log

    original = begin(tmp_path, make_run(), make_profile())
    finish(tmp_path, original["id"], error="FAILED")
    second = begin(tmp_path, make_run(revision=2), make_profile(),
                   previous_id=original["id"], command_id="retry")
    finish(tmp_path, second["id"], error="FAILED")
    db = call_log._db_path(tmp_path)

    def retry():
        return begin(tmp_path, make_run(revision=3), make_profile(),
                     previous_id=second["id"], command_id="new")

    call_log._write(db, lambda conn: conn.execute("UPDATE calls SET state='running' WHERE revision=1"))
    assert error_code(retry) == "RETRY_NOT_ALLOWED"
    call_log._write(db, lambda conn: conn.execute(
        "UPDATE calls SET state='failed', revision=3 WHERE revision=1"))
    assert error_code(retry) == "REVISION_CONFLICT"
    assert len(list_calls(tmp_path, "run-1")) == 2


def test_original_ledger_reads_are_passive_and_new_attempts_store_only_a_private_pin(tmp_path):
    import sqlite3

    from factorlab.jobs.call_log import service_pin

    row = begin(tmp_path, make_run(), make_profile())
    finish(tmp_path, row["id"], error="MODEL_FAILED")
    db = tmp_path / "studio_call_log.sqlite"
    # Simulate the pre-migration table in this disposable fixture.
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE calls DROP COLUMN service_pin")
        before = conn.execute("PRAGMA schema_version").fetchone()
        assert service_pin(tmp_path, row["id"]) == ""
        assert list_calls(tmp_path, "run-1")[0]["id"] == row["id"]
        assert conn.execute("PRAGMA schema_version").fetchone() == before
    for invalid in (None, 0, True, "sensitive", "z" * 64):
        assert error_code(
            lambda: begin(tmp_path, make_run(), make_profile(), service_pin=invalid)
        ) == "CALL_LOG_INVALID"
    retry = begin(
        tmp_path, make_run(revision=2), make_profile(), command_id="retry",
        previous_id=row["id"], service_pin="b" * 64,
    )
    assert service_pin(tmp_path, row["id"]) == ""
    assert service_pin(tmp_path, retry["id"]) == "b" * 64
    assert set(retry) == FIELDS and "b" * 64 not in str(list_calls(tmp_path, "run-1"))
