"""Segment lifecycle, retention, capacity, concurrency and boundary safety."""

from __future__ import annotations

import errno
import json
import os
import stat
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from factorlab import diagnostics
from factorlab.diagnostics import limits
from factorlab.diagnostics import storage

REPO_ROOT = Path(__file__).resolve().parents[4]


def _logs(root: Path) -> Path:
    return root / "artifacts" / "logs"


def _managed_files(root: Path) -> list[Path]:
    logs = _logs(root)
    if not logs.is_dir():
        return []
    return sorted(p for p in logs.iterdir() if p.name.startswith("app-") and p.name.endswith(".jsonl"))


def _total_size(root: Path) -> int:
    return sum(p.stat().st_size for p in _managed_files(root))


def test_storage_layout_modes_and_header(root, clock):
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("server.start") is True
    assert stat.S_IMODE(_logs(root).stat().st_mode) == 0o700
    (segment,) = _managed_files(root)
    assert stat.S_IMODE(segment.stat().st_mode) == 0o600
    lines = segment.read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    assert set(header) == {"format", "id", "created_at"}
    assert header["format"] == "factorlab-log/1"
    assert len(header["id"]) == 16 and header["id"] == header["id"].lower()
    assert segment.name == f"app-20261228T120000Z-{header['id']}.jsonl"
    assert len(lines) == 2


def test_utc_hour_rotation(root, clock):
    with diagnostics.bind(root, trace_id="a" * 32):
        clock.current = clock.current.replace(hour=12, minute=0, second=0)
        diagnostics.emit("cli.start", operation="a")
        clock.advance(minutes=30)
        diagnostics.emit("cli.finish", operation="a")
        assert len(_managed_files(root)) == 1
        clock.current = clock.current.replace(hour=13, minute=0, second=0)
        diagnostics.emit("cli.start", operation="b")
    files = _managed_files(root)
    assert len(files) == 2
    assert "app-20261228T120000Z-" in files[0].name
    assert "app-20261228T130000Z-" in files[1].name
    assert len(files[0].read_text().splitlines()) == 3  # header + 2 events
    assert len(files[1].read_text().splitlines()) == 2  # header + 1 event
    result = diagnostics.query(root)
    assert result["result"]["total"] == 3
    assert result["summary"]["scanned_segments"] == 2
    assert result["health"]["managed_segments"] == 2


def test_segment_size_rotation(root, clock, monkeypatch):
    with diagnostics.bind(root, trace_id="b" * 32):
        assert diagnostics.emit("cli.start") is True
        (first,) = _managed_files(root)
        one_event_size = first.stat().st_size
        monkeypatch.setattr(limits, "MAX_SEGMENT_BYTES", one_event_size + 1)
        for _ in range(3):
            assert diagnostics.emit("cli.start") is True
    files = _managed_files(root)
    assert len(files) == 4
    assert all(p.stat().st_size <= one_event_size + 1 for p in files)
    assert diagnostics.query(root)["result"]["total"] == 4
    assert diagnostics.query(root)["summary"]["corrupt_lines"] == 0


def test_retention_exact_7_day_boundary_and_reopen(root, clock):
    start = clock.current
    with diagnostics.bind(root, trace_id="c" * 32):
        assert diagnostics.emit("cli.start") is True
    (segment,) = _managed_files(root)
    size = segment.stat().st_size
    # Exactly 7 days (604800 seconds) later: retained.
    clock.current = start + timedelta(seconds=604800)
    result = diagnostics.sweep(root)
    assert result["ok"] is True and result["errors"] == []
    assert result["removed"] == 0 and result["removed_expired"] == 0
    assert result["retained"] == 1 and result["managed_bytes"] == size
    assert segment.exists()
    # One second beyond 7 days: removed as expired.
    clock.current = start + timedelta(seconds=604801)
    result = diagnostics.sweep(root)
    assert result["ok"] is True
    assert result["removed"] == 1 and result["removed_expired"] == 1
    assert result["removed_oversize"] == 0 and result["removed_bytes"] == size
    assert result["retained"] == 0 and result["managed_bytes"] == 0
    assert not segment.exists()
    # Reopening/querying after cleanup returns an empty, valid result.
    data = diagnostics.query(root)
    assert data["result"]["total"] == 0
    assert data["health"]["managed_segments"] == 0
    assert data["health"]["status"] == "ok"


def test_expired_first_then_oldest_size_cleanup(root, clock, make_segment, monkeypatch):
    start = clock.current
    sizes = []
    with diagnostics.bind(root, trace_id="d" * 32):
        for index in range(3):
            clock.current = start + timedelta(hours=index)
            assert diagnostics.emit("cli.start", operation="a", item_count=index) is True
            files = _managed_files(root)
            sizes.append(files[-1].stat().st_size)
    seg1, seg2, seg3 = _managed_files(root)
    assert len({seg1, seg2, seg3}) == 3
    # Expire the oldest segment only: now - start == 604801s, second and third remain.
    clock.current = start + timedelta(seconds=604801)
    monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", sizes[1] + sizes[2])
    result = diagnostics.sweep(root)
    assert result["removed_expired"] == 1 and result["removed_oversize"] == 0
    assert result["retained"] == 2 and result["managed_bytes"] == sizes[1] + sizes[2]
    assert not seg1.exists() and seg2.exists() and seg3.exists()
    # Exact capacity is retained; one byte less removes the oldest remaining segment.
    monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", sizes[1] + sizes[2] - 1)
    result = diagnostics.sweep(root)
    assert result["removed_expired"] == 0 and result["removed_oversize"] == 1
    assert result["removed_bytes"] == sizes[1]
    assert result["retained"] == 1 and result["managed_bytes"] == sizes[2]
    assert not seg2.exists() and seg3.exists()
    # Both triggers at once: expired is counted before size cleanup.
    now = clock.current
    both = make_segment(now - timedelta(days=8), "6666666666666666", size=300, base=root)
    small = make_segment(now - timedelta(hours=1), "7777777777777777", size=150, base=root)
    monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", seg3.stat().st_size + 150)
    result = diagnostics.sweep(root)
    assert result["removed_expired"] == 1 and not both.exists()
    assert result["removed_oversize"] == 0
    assert result["retained"] == 2 and seg3.exists() and small.exists()


def test_capacity_exact_999_1000_1001_with_managed_sizes(root, clock, make_segment, monkeypatch):
    monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", 1000)
    created = clock.current
    seg = make_segment(created, "1111111111111111", size=999)
    result = diagnostics.sweep(root)
    assert result["retained"] == 1 and result["managed_bytes"] == 999 and result["removed"] == 0
    seg.unlink()
    seg = make_segment(created, "2222222222222222", size=1000)
    result = diagnostics.sweep(root)
    assert result["retained"] == 1 and result["managed_bytes"] == 1000 and result["removed"] == 0
    seg.unlink()
    seg = make_segment(created, "3333333333333333", size=1001)
    result = diagnostics.sweep(root)
    assert result["retained"] == 0 and result["managed_bytes"] == 0
    assert result["removed"] == 1 and result["removed_oversize"] == 1
    assert result["removed_bytes"] == 1001
    assert not seg.exists()
    # Oldest managed segment is removed first when total exceeds the cap.
    older = make_segment(created - timedelta(hours=1), "4444444444444444", size=401)
    newer = make_segment(created, "5555555555555555", size=600)
    result = diagnostics.sweep(root)
    assert result["retained"] == 1 and result["managed_bytes"] == 600
    assert result["removed_oversize"] == 1 and result["removed_bytes"] == 401
    assert not older.exists() and newer.exists()


def test_real_100mb_sparse_boundary(root, tmp_path, clock, make_segment):
    created = clock.current
    older = created - timedelta(hours=1)
    # Exactly 100,000,000 bytes is within the limit and retained.
    big = make_segment(older, "aaaaaaaaaaaaaaaa", size=100_000_000)
    assert big.stat().st_size == 100_000_000
    result = diagnostics.sweep(root)
    assert result["ok"] is True and result["removed"] == 0
    assert result["retained"] == 1 and result["managed_bytes"] == 100_000_000
    assert big.exists()
    # One new event rotates to a new segment and removes the oldest managed file.
    with diagnostics.bind(root, trace_id="e" * 32):
        assert diagnostics.emit("cli.start") is True
    files = _managed_files(root)
    assert big not in files and len(files) == 1
    assert _total_size(root) <= 100_000_000
    assert diagnostics.query(root)["health"]["managed_bytes"] <= 100_000_000
    # 100,000,001 bytes alone exceeds the cap and is removed by size cleanup.
    other = tmp_path / "over"
    other.mkdir()
    big_over = make_segment(older, "bbbbbbbbbbbbbbbb", size=100_000_001, base=other)
    result = diagnostics.sweep(other)
    assert result["removed"] == 1 and result["removed_oversize"] == 1
    assert result["removed_bytes"] == 100_000_001
    assert result["retained"] == 0 and result["managed_bytes"] == 0
    assert not big_over.exists()
    # 99,999,999 + one event: oldest is removed so the post-write total stays <= cap.
    under = tmp_path / "under"
    under.mkdir()
    large = make_segment(older, "cccccccccccccccc", size=99_999_999, base=under)
    with diagnostics.bind(under, trace_id="f" * 32):
        assert diagnostics.emit("cli.start") is True
    remaining = _managed_files(under)
    assert large not in remaining and len(remaining) == 1
    assert sum(p.stat().st_size for p in remaining) <= 100_000_000
    assert remaining[0].name.startswith("app-")
    assert remaining[0].stat().st_size < 1000


def test_single_oversized_event_and_active_segment_never_exceed_cap(root, clock, monkeypatch):
    monkeypatch.setattr(limits, "MAX_LINE_BYTES", 80)
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is False
    assert _managed_files(root) == []
    health = diagnostics.query(root)["health"]
    assert health["write_failures"] == 1 and health["last_write_error"] == "LOG_TOO_LARGE"
    monkeypatch.setattr(limits, "MAX_LINE_BYTES", 16_384)
    # Cap smaller than header + one event: reject without creating a segment.
    monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", 240)
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is False
    assert _managed_files(root) == []
    assert diagnostics.query(root)["health"]["last_write_error"] == "LOG_TOO_LARGE"
    # Cap that fits exactly one segment: rotation removes the previous active file.
    monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", 1000)
    with diagnostics.bind(root, trace_id="a" * 32):
        clock.current = clock.current.replace(microsecond=0)
        assert diagnostics.emit("cli.start") is True
        (first,) = _managed_files(root)
        first_size = first.stat().st_size
        monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", first_size)
        clock.advance(milliseconds=1)
        assert diagnostics.emit("cli.start") is True
    files = _managed_files(root)
    assert len(files) == 1 and files[0] != first and not first.exists()
    assert files[0].stat().st_size <= first_size
    events = [json.loads(line) for line in files[0].read_text().splitlines()[1:]]
    assert [e["ts"] for e in events] == ["2026-12-28T12:00:00.001Z"]
    total = diagnostics.query(root)
    assert total["health"]["managed_bytes"] <= first_size
    assert total["result"]["total"] == 1


def test_expired_active_segment_is_removed(root, clock):
    with diagnostics.bind(root, trace_id="a" * 32):
        diagnostics.emit("cli.start")
    (segment,) = _managed_files(root)
    clock.advance(days=8)
    result = diagnostics.sweep(root)
    assert result["removed_expired"] == 1 and not segment.exists()


def test_concurrent_threads_emit_and_sweep(root, clock):
    with diagnostics.bind(root, trace_id="a" * 32):
        diagnostics.emit("server.start")
    errors: list[BaseException] = []
    results: list[bool] = []
    lock = threading.Lock()

    def writer(worker: int) -> None:
        try:
            with diagnostics.bind(root, trace_id=f"{worker:032x}"):
                for index in range(25):
                    ok = diagnostics.emit("worker.tick", worker=f"w{worker}", item_count=index)
                    with lock:
                        results.append(ok)
        except BaseException as exc:  # pragma: no cover - surfaced by assertion below
            with lock:
                errors.append(exc)

    def sweeper() -> None:
        try:
            for _ in range(25):
                diagnostics.sweep(root)
        except BaseException as exc:  # pragma: no cover - surfaced by assertion below
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(5)]
    threads += [threading.Thread(target=sweeper) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    assert not errors
    assert all(results) and len(results) == 125
    data = diagnostics.query(root, limit=200)
    assert data["summary"]["corrupt_lines"] == 0
    assert data["result"]["total"] == 126  # includes server.start
    assert data["summary"]["scanned_events"] == 126


def test_concurrent_sweep_with_small_cap_keeps_valid_segments(root, clock, monkeypatch):
    monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", 2500)
    monkeypatch.setattr(limits, "MAX_SEGMENT_BYTES", 900)
    stop = threading.Event()
    errors: list[BaseException] = []

    def writer(worker: int) -> None:
        try:
            with diagnostics.bind(root, trace_id=f"{worker:032x}"):
                for index in range(20):
                    assert diagnostics.emit("worker.tick", worker=f"w{worker}", item_count=index) is True
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    def sweeper() -> None:
        try:
            while not stop.is_set():
                diagnostics.sweep(root)
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    writers = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    sweepers = [threading.Thread(target=sweeper) for _ in range(2)]
    for thread in sweepers + writers:
        thread.start()
    for thread in writers:
        thread.join(timeout=20)
    stop.set()
    for thread in sweepers:
        thread.join(timeout=20)
    assert not errors
    data = diagnostics.query(root, limit=200, offset=0)
    assert data["summary"]["corrupt_lines"] == 0
    assert data["health"]["managed_bytes"] <= 2500
    assert _total_size(root) <= 2500
    assert data["summary"]["scanned_events"] == data["result"]["total"] == data["summary"]["matched_events"]


def test_cross_process_emit_and_query(root, clock):
    script = (
        "import sys\n"
        "from pathlib import Path\n"
        "from factorlab import diagnostics\n"
        "root = Path(sys.argv[1])\n"
        "with diagnostics.bind(root, run_id='a' * 64) as tid:\n"
        "    for index in range(10):\n"
        "        assert diagnostics.emit('cli.start', operation='generate', item_count=index)\n"
    )
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    processes = [
        subprocess.Popen([sys.executable, "-B", "-c", script, str(root)], cwd=REPO_ROOT, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(3)
    ]
    for process in processes:
        out, err = process.communicate(timeout=30)
        assert process.returncode == 0, (out, err)
    data = diagnostics.query(root, limit=200)
    assert data["summary"]["corrupt_lines"] == 0
    assert data["result"]["total"] == 30
    assert data["summary"]["scanned_segments"] >= 1
    assert data["health"]["managed_bytes"] <= 100_000_000


def test_links_forged_names_and_subdirs_are_ignored_and_preserved(root, tmp_path, clock, make_segment):
    logs = _logs(root)
    logs.mkdir(parents=True, mode=0o700)
    os.chmod(logs, 0o700)
    forged = logs / "app-20261228T000000Z-aaaaaaaaaaaaaaaa.jsonl"
    forged.write_text('{"marker":"FORGED_SECRET"}\n', encoding="utf-8")
    mismatched = make_segment(clock.current, "bbbbbbbbbbbbbbbb", body=b"", base=tmp_path / "tmpbase")
    mismatched_bytes = mismatched.read_bytes()
    wrong = logs / "app-20261228T000000Z-cccccccccccccccc.jsonl"
    wrong.write_bytes(mismatched_bytes)  # header id/created_at do not match the filename
    subdir = logs / "app-20261228T000000Z-dddddddddddddddd.jsonl"
    subdir.mkdir()
    (subdir / "inner.txt").write_text("kept", encoding="utf-8")
    outside = tmp_path / "outside.jsonl"
    outside.write_text(json.dumps({"v": 1, "event": "cli.start", "secret": "OUTSIDE_SECRET"}) + "\n",
                       encoding="utf-8")
    link = logs / "app-20261228T000000Z-eeeeeeeeeeeeeeee.jsonl"
    os.symlink(outside, link)
    hard_target = tmp_path / "hard-target.jsonl"
    hard_target.write_bytes(mismatched_bytes)
    hard = logs / "app-20261228T000000Z-ffffffffffffffff.jsonl"
    os.link(hard_target, hard)
    stray = logs / "notes.txt"
    stray.write_text("user file", encoding="utf-8")
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start", operation="generate") is True
    data = diagnostics.query(root)
    assert data["result"]["total"] == 1
    assert data["result"]["items"][0]["event"] == "cli.start"
    assert data["summary"]["ignored_files"] == 6
    assert data["summary"]["corrupt_lines"] == 0
    assert data["health"]["status"] == "degraded"
    dumped = json.dumps(data)
    assert "OUTSIDE_SECRET" not in dumped
    assert "FORGED_SECRET" not in dumped  # forged content was never read either
    result = diagnostics.sweep(root)
    assert result["ignored_files"] == 6
    assert result["ignored_bytes"] >= len("user file")
    assert result["retained"] == 1
    assert forged.exists() and wrong.exists() and subdir.is_dir() and link.is_symlink()
    assert hard.exists() and stray.exists() and outside.exists() and hard_target.exists()
    assert forged.read_text() == '{"marker":"FORGED_SECRET"}\n'
    assert outside.read_text().count("OUTSIDE_SECRET") == 1


def test_unsafe_links_and_replaced_directories_raise_or_fail_safely(root, tmp_path, clock):
    outside_dir = tmp_path / "outside-logs"
    outside_dir.mkdir()
    victim = outside_dir / "app-20261228T000000Z-0123456789abcdef.jsonl"
    victim.write_text("VICTIM\n", encoding="utf-8")
    (root / "artifacts").mkdir()
    os.symlink(outside_dir, _logs(root))
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is False
    with pytest.raises(ValueError) as exc:
        diagnostics.query(root)
    assert str(exc.value) == "LOG_PATH_UNSAFE"
    result = diagnostics.sweep(root)
    assert result["ok"] is False and "LOG_PATH_UNSAFE" in result["errors"]
    assert victim.read_text() == "VICTIM\n" and sorted(p.name for p in outside_dir.iterdir()) == [victim.name]
    assert not (root / "artifacts" / ".health.json").exists()

    # artifacts itself replaced by a symlink / plain file; root replaced by symlink.
    case2 = tmp_path / "case2"
    case2.mkdir()
    target = tmp_path / "target-artifacts"
    target.mkdir()
    os.symlink(target, case2 / "artifacts")
    with pytest.raises(ValueError) as exc:
        diagnostics.query(case2)
    assert str(exc.value) == "LOG_PATH_UNSAFE"
    assert diagnostics.sweep(case2)["ok"] is False
    with diagnostics.bind(case2, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is False
    assert list(target.iterdir()) == []

    case3 = tmp_path / "case3"
    case3.mkdir()
    (case3 / "artifacts").write_text("file", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        diagnostics.query(case3)
    assert str(exc.value) == "LOG_PATH_UNSAFE"
    assert diagnostics.sweep(case3)["errors"] == ["LOG_PATH_UNSAFE"]

    real = tmp_path / "real-root"
    real.mkdir()
    link_root = tmp_path / "link-root"
    os.symlink(real, link_root)
    with pytest.raises(ValueError) as exc:
        diagnostics.query(link_root)
    assert str(exc.value) == "LOG_PATH_UNSAFE"
    assert diagnostics.sweep(link_root)["ok"] is False
    with diagnostics.bind(link_root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is False
    assert not (real / "artifacts").exists()

    # A forged .lock symlink is never followed.
    case4 = tmp_path / "case4"
    logs = case4 / "artifacts" / "logs"
    logs.mkdir(parents=True, mode=0o700)
    lock_target = tmp_path / "lock-victim"
    lock_target.write_text("LOCKVICTIM", encoding="utf-8")
    os.symlink(lock_target, logs / ".lock")
    with diagnostics.bind(case4, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is False
    sweep = diagnostics.sweep(case4)
    assert sweep["ok"] is False and "LOG_PATH_UNSAFE" in sweep["errors"]
    assert lock_target.read_text() == "LOCKVICTIM"
    assert [p.name for p in logs.iterdir()] == [".lock"]


def test_missing_directory_is_empty_and_untouched(root):
    data = diagnostics.query(root)
    assert data["result"]["total"] == 0 and data["partial"] is False
    assert data["health"]["status"] == "ok" and data["health"]["managed_segments"] == 0
    assert not (root / "artifacts").exists()
    sweep = diagnostics.sweep(root)
    assert sweep["ok"] is True and sweep["errors"] == []
    assert sweep["removed"] == 0 and sweep["retained"] == 0 and sweep["managed_bytes"] == 0
    assert sweep["max_bytes"] == 100_000_000 and sweep["retention_days"] == 7
    assert not (root / "artifacts").exists()


def test_write_failure_is_visible_without_raw_exception(root, clock, monkeypatch):
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is True
    secret = "/private/secret/path RAW_STACK_SENTINEL"

    def broken(fd: int, data: bytes) -> None:
        raise OSError(errno.ENOSPC, "No space left on device: " + secret)

    original = storage._write_all
    monkeypatch.setattr(storage, "_write_all", broken)
    try:
        with diagnostics.bind(root, trace_id="a" * 32):
            assert diagnostics.emit("cli.finish") is False
    finally:
        monkeypatch.setattr(storage, "_write_all", original)
    data = diagnostics.query(root)
    assert data["health"]["write_failures"] == 1
    assert data["health"]["last_write_error"] == "LOG_WRITE_FAILED"
    assert data["health"]["status"] == "degraded"
    text = json.dumps(data)
    assert "RAW_STACK_SENTINEL" not in text and "private" not in text
    # The failure is safe and the next successful write still works.
    with diagnostics.bind(root, trace_id="b" * 32):
        assert diagnostics.emit("server.start") is True
    assert diagnostics.query(root)["health"]["write_failures"] >= 1


def test_permission_denied_is_safe_and_visible(root, clock):
    if os.geteuid() == 0:
        pytest.skip("root can write into mode 0500 directories")
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is True
    clock.advance(hours=1)  # force rotation/new file creation in a read-only directory
    os.chmod(_logs(root), 0o500)
    try:
        with diagnostics.bind(root, trace_id="a" * 32):
            assert diagnostics.emit("cli.finish") is False
        data = diagnostics.query(root)
        assert data["health"]["write_failures"] == 1
        assert data["health"]["last_write_error"] == "LOG_WRITE_FAILED"
        assert data["health"]["status"] == "degraded"
        assert str(root) not in json.dumps(data)
    finally:
        os.chmod(_logs(root), 0o700)
    # Health could not be persisted while directory was read-only; after restoring
    # write access, the process still remembers the failure.
    assert diagnostics.query(root)["health"]["write_failures"] == 1


def test_health_file_symlink_never_followed(root, clock, tmp_path):
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is True
    logs = _logs(root)
    health = logs / ".health.json"
    victim = tmp_path / "health-victim"
    victim.write_text("HEALTHVICTIM", encoding="utf-8")
    os.symlink(victim, health)
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("unknown.event") is False
    assert victim.read_text() == "HEALTHVICTIM"
    data = diagnostics.query(root)
    assert data["health"]["write_failures"] == 1
    assert data["health"]["last_write_error"] == "LOG_INVALID_EVENT"
    assert "HEALTHVICTIM" not in json.dumps(data)


def test_unreadable_directory_and_unreadable_segment(root, clock):
    if os.geteuid() == 0:
        pytest.skip("root can read mode 0000 directories")
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is True
    logs = _logs(root)
    (segment,) = _managed_files(root)
    os.chmod(segment, 0o000)
    try:
        data = diagnostics.query(root)
        assert data["result"]["total"] == 0
        assert data["summary"]["ignored_files"] == 1
        assert data["health"]["status"] == "degraded"
    finally:
        os.chmod(segment, 0o600)
    os.chmod(logs, 0o000)
    try:
        with pytest.raises(ValueError) as exc:
            diagnostics.query(root)
        assert str(exc.value) == "LOG_UNAVAILABLE"
        sweep = diagnostics.sweep(root)
        assert sweep["ok"] is False and "LOG_UNAVAILABLE" in sweep["errors"]
    finally:
        os.chmod(logs, 0o700)


def test_sweep_never_removes_non_managed_sentinels(root, tmp_path, clock, make_segment):
    logs = _logs(root)
    logs.mkdir(parents=True, mode=0o700)
    sentinel = logs / "user-notes.txt"
    sentinel.write_text("KEEP THIS", encoding="utf-8")
    valid = make_segment(clock.current, "1234567890123456", size=120)
    clock.advance(days=30)
    result = diagnostics.sweep(root)
    assert result["removed_expired"] == 1 and result["removed"] == 1
    assert not valid.exists()
    assert sentinel.read_text() == "KEEP THIS"
    assert result["ignored_files"] == 1
