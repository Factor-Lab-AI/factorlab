"""Targeted edge coverage for safety, maintenance errors and schema projection."""

from __future__ import annotations

import argparse
import errno
import itertools
import json
import os
from datetime import timedelta

import pytest

from factorlab import diagnostics
from factorlab.diagnostics import cli, clock as diag_clock, limits, reader, schema, storage
from factorlab.scaffold import ProjectError


def _parser():
    parser = argparse.ArgumentParser(prog="factorlab")
    commands = parser.add_subparsers(dest="command", required=True)
    logs = commands.add_parser("logs")
    cli.configure(logs)
    return parser


def _logs(root):
    return root / "artifacts" / "logs"


def _project(root, write_project):
    write_project(root)
    return root


def test_invalid_root_types_and_unreadable_directories(root, tmp_path, write_project):
    write_project(root)
    for bad in (123, object(), None):
        with pytest.raises(ValueError) as exc:
            diagnostics.query(bad)
        assert str(exc.value) == "LOG_PATH_UNSAFE"
        result = diagnostics.sweep(bad)
        assert result["ok"] is False and "LOG_PATH_UNSAFE" in result["errors"]
    if os.geteuid() == 0:
        return
    locked = tmp_path / "locked-root"
    locked.mkdir()
    write_project(locked)
    os.chmod(locked, 0o000)
    try:
        with pytest.raises(ValueError) as exc:
            diagnostics.query(locked)
        assert str(exc.value) == "LOG_UNAVAILABLE"
        assert diagnostics.sweep(locked)["errors"] == ["LOG_UNAVAILABLE"]
        with diagnostics.bind(locked, trace_id="a" * 32):
            assert diagnostics.emit("cli.start") is False
    finally:
        os.chmod(locked, 0o700)
    blocked = tmp_path / "blocked-artifacts"
    (blocked / "artifacts").mkdir(parents=True)
    os.chmod(blocked / "artifacts", 0o000)
    try:
        with pytest.raises(ValueError) as exc:
            diagnostics.query(blocked)
        assert str(exc.value) == "LOG_UNAVAILABLE"
        assert diagnostics.sweep(blocked)["errors"] == ["LOG_UNAVAILABLE"]
        with diagnostics.bind(blocked, trace_id="a" * 32):
            assert diagnostics.emit("cli.start") is False
    finally:
        os.chmod(blocked / "artifacts", 0o700)


def test_special_lock_files_never_followed(root, clock, tmp_path):
    logs = _logs(root)
    logs.mkdir(parents=True, mode=0o700)
    os.chmod(logs, 0o700)
    (logs / ".lock").mkdir()
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is False
    result = diagnostics.sweep(root)
    assert result["ok"] is False and "LOG_PATH_UNSAFE" in result["errors"]
    (logs / ".lock").rmdir()
    target = tmp_path / "lock-target"
    target.write_text("LOCKTARGET", encoding="utf-8")
    os.link(target, logs / ".lock")
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is False
    result = diagnostics.sweep(root)
    assert result["ok"] is False and "LOG_PATH_UNSAFE" in result["errors"]
    assert target.read_text() == "LOCKTARGET"
    os.unlink(logs / ".lock")
    if os.geteuid() != 0:
        fd = os.open(logs / ".lock", os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        os.chmod(logs / ".lock", 0o000)
        try:
            with diagnostics.bind(root, trace_id="a" * 32):
                assert diagnostics.emit("cli.start") is False
            result = diagnostics.sweep(root)
            assert result["ok"] is False and result["errors"] == ["LOG_UNAVAILABLE"]
        finally:
            os.chmod(logs / ".lock", 0o600)


def test_directory_entry_limit_is_safe(root, clock, make_segment, monkeypatch):
    make_segment(clock.current, "1111111111111111")
    make_segment(clock.current, "2222222222222222")
    (_logs(root) / "stray.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(limits, "MAX_DIR_ENTRIES", 2)
    with pytest.raises(ValueError) as exc:
        diagnostics.query(root)
    assert str(exc.value) == "LOG_UNAVAILABLE"
    result = diagnostics.sweep(root)
    assert result["ok"] is False and "LOG_DIR_TOO_LARGE" in result["errors"]
    assert result["managed_bytes"] == 0


def test_forged_marker_variants_are_ignored(root, clock):
    logs = _logs(root)
    logs.mkdir(parents=True, mode=0o700)
    os.chmod(logs, 0o700)
    stamp = "20261228T120000Z"
    cases = {
        "aaaaaaaaaaaaaaaa": (stamp, b"not-json\n"),
        "bbbbbbbbbbbbbbbb": (stamp, b'{"format":"other","id":"bbbbbbbbbbbbbbbb","created_at":"2026-12-28T12:00:00Z"}\n'),
        "cccccccccccccccc": (stamp, b'{"format":"factorlab-log/1","id":"C","created_at":"2026-12-28T12:00:00Z"}\n'),
        "dddddddddddddddd": (stamp, b'{"format":"factorlab-log/1","id":"dddddddddddddddd","created_at":7}\n'),
        "eeeeeeeeeeeeeeee": (stamp, b'{"format":"factorlab-log/1","id":"eeeeeeeeeeeeeeee","created_at":"28-12-2026"}\n'),
        "ffffffffffffffff": (stamp, b'{"format":"factorlab-log/1","id":"ffffffffffffffff","created_at":"2026-12-28T12:00:00Z"}'),
        "0123456789abcdef": ("20261340T000000Z", b'{"format":"factorlab-log/1","id":"0123456789abcdef","created_at":"2026-12-28T12:00:00Z"}\n'),
        "fedcba9876543210": (stamp, b"\xff\xfe\n"),
        "1111222233334444": (stamp, b'{"format":"factorlab-log/1","id":"1111222233334444","created_at":"2026-12-28T12:00:00Z","extra":1}\n'),
    }
    for seg_id, (name_stamp, header) in cases.items():
        (logs / f"app-{name_stamp}-{seg_id}.jsonl").write_bytes(header)
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is True
    data = diagnostics.query(root)
    assert data["result"]["total"] == 1
    assert data["summary"]["ignored_files"] == len(cases)
    result = diagnostics.sweep(root)
    assert result["ignored_files"] == len(cases)
    assert result["retained"] == 1
    for seg_id, (name_stamp, header) in cases.items():
        assert (logs / f"app-{name_stamp}-{seg_id}.jsonl").read_bytes() == header


def test_health_file_variants_and_directory_root(clock, tmp_path, make_segment):
    payloads = [
        b"", b"not json", b"[]", b'{"v":2}',
        b'{"v":1,"write_failures":"1","last_write_error":"","last_failure_ts":""}',
        b'{"v":1,"write_failures":-1,"last_write_error":"X","last_failure_ts":""}',
        b'{"v":1,"write_failures":1,"last_write_error":"bad code","last_failure_ts":""}',
        b'{"v":1,"write_failures":1,"last_write_error":"X","last_failure_ts":7}',
        b'{"v":1,"write_failures":1,"last_write_error":"X","last_failure_ts":"<script>"}',
        b"x" * 3000,
    ]
    for index, payload in enumerate(payloads):
        root = tmp_path / f"h{index}"
        root.mkdir()
        logs = _logs(root)
        logs.mkdir(parents=True, mode=0o700)
        (logs / ".health.json").write_bytes(payload)
        data = diagnostics.query(root)
        assert data["health"]["write_failures"] == 0
        assert data["health"]["last_write_error"] == ""
        assert data["health"]["status"] == "ok"
    root = tmp_path / "healthdir"
    logs = _logs(root)
    logs.mkdir(parents=True, mode=0o700)
    (logs / ".health.json").mkdir()
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("unknown.event") is False
    data = diagnostics.query(root)
    assert data["health"]["write_failures"] == 1
    assert data["health"]["last_write_error"] == "LOG_INVALID_EVENT"
    assert data["health"]["status"] == "degraded"
    assert (logs / ".health.json").is_dir()
    good = tmp_path / "good"
    logs2 = _logs(good)
    logs2.mkdir(parents=True, mode=0o700)
    (logs2 / ".health.json").write_text(
        '{"v":1,"write_failures":2,"last_write_error":"LOG_WRITE_FAILED",'
        '"last_failure_ts":"2026-12-28T11:00:00.000Z"}', encoding="utf-8")
    data = diagnostics.query(good)
    assert data["health"]["write_failures"] == 2
    assert data["health"]["last_write_error"] == "LOG_WRITE_FAILED"
    assert data["health"]["last_failure_ts"] == "2026-12-28T11:00:00.000Z"


def test_sweep_cleanup_failures_are_reported(root, clock, make_segment, monkeypatch):
    start = clock.current
    make_segment(start - timedelta(days=8), "1111111111111111", size=200)
    make_segment(start, "2222222222222222", size=200)

    def denied(logs, name):
        raise OSError(errno.EACCES, "denied")

    monkeypatch.setattr(storage, "_unlink", denied)
    result = diagnostics.sweep(root)
    assert result["ok"] is False and "LOG_CLEANUP_FAILED" in result["errors"]
    assert result["removed_expired"] == 0 and result["retained"] == 2
    monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", 300)
    result = diagnostics.sweep(root)
    assert result["ok"] is False and "LOG_CLEANUP_FAILED" in result["errors"]
    assert result["retained"] == 2 and result["removed_oversize"] == 0


def test_sweep_internal_error_paths(root, clock, make_segment, monkeypatch):
    make_segment(clock.current, "1111111111111111")
    original_scan = storage.scan_logs
    monkeypatch.setattr(storage, "scan_logs",
                        lambda logs: (_ for _ in ()).throw(storage.LogPathUnsafe()))
    assert diagnostics.sweep(root)["errors"] == ["LOG_PATH_UNSAFE"]
    monkeypatch.setattr(storage, "scan_logs",
                        lambda logs: (_ for _ in ()).throw(OSError(errno.EIO, "io")))
    assert diagnostics.sweep(root)["errors"] == ["LOG_UNAVAILABLE"]
    monkeypatch.setattr(storage, "scan_logs",
                        lambda logs: (_ for _ in ()).throw(storage.LogUnavailable("WEIRD")))
    assert diagnostics.sweep(root)["errors"] == ["LOG_UNAVAILABLE"]
    monkeypatch.setattr(storage, "scan_logs", original_scan)
    monkeypatch.setattr(storage, "logs_fd",
                        lambda root, create=False: (_ for _ in ()).throw(OSError("boom")))
    assert diagnostics.sweep(root)["errors"] == ["LOG_UNAVAILABLE"]
    with pytest.raises(ValueError) as exc:
        diagnostics.query(root)
    assert str(exc.value) == "LOG_UNAVAILABLE"


def test_append_expired_cleanup_oversize_line_and_collisions(root, clock, monkeypatch):
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is True
    clock.advance(days=8)
    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.finish") is True
    files = sorted(p for p in _logs(root).iterdir() if p.name.startswith("app-"))
    assert len(files) == 1
    before = files[0].stat().st_size
    assert storage.append_line(root, b"x" * 20_000) == "LOG_TOO_LARGE"
    assert files[0].stat().st_size == before

    collide_root = root.parent / "collide"
    logs = _logs(collide_root)
    logs.mkdir(parents=True, mode=0o700)
    os.chmod(logs, 0o700)
    clock.current = clock.current.replace(year=2026, month=12, day=28, hour=12, minute=0,
                                          second=0, microsecond=0)
    first_token, second_token = "0123456789abcdef", "fedcba9876543210"
    stamp = "20261228T120000Z"
    collided = logs / f"app-{stamp}-{first_token}.jsonl"
    collided.write_text("collide", encoding="utf-8")
    tokens = iter([first_token, second_token])
    monkeypatch.setattr(storage.secrets, "token_hex", lambda size: next(tokens))
    with diagnostics.bind(collide_root, trace_id="b" * 32):
        assert diagnostics.emit("cli.start") is True
    assert collided.read_text() == "collide"
    assert any(second_token in p.name for p in logs.iterdir())
    exhaust = "ffffffffffffffff"
    clock.current = clock.current.replace(hour=13, minute=0, second=0, microsecond=0)
    (logs / "app-20261228T130000Z-ffffffffffffffff.jsonl").write_text("x", encoding="utf-8")
    monkeypatch.setattr(storage.secrets, "token_hex", lambda size: exhaust)
    with diagnostics.bind(collide_root, trace_id="b" * 32):
        assert diagnostics.emit("cli.finish") is False
    health = diagnostics.query(collide_root)["health"]
    assert health["write_failures"] >= 1 and health["last_write_error"] == "LOG_WRITE_FAILED"


def test_query_timeout_inside_and_between_segments(root, clock, make_segment, monkeypatch):
    make_segment(clock.current, "1111111111111111", body=b'{"v":1}\n')
    make_segment(clock.current, "2222222222222222", body=b'{"v":1}\n')
    ticks = itertools.count(0, 0.15)
    monkeypatch.setattr(diag_clock, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(limits, "QUERY_SECONDS", 0.25)
    data = diagnostics.query(root)
    assert data["partial"] is True and data["partial_reason"] == "TIME_LIMIT"
    assert data["summary"]["scanned_segments"] == 1
    assert data["summary"]["skipped_segments"] == 1
    assert data["summary"]["corrupt_lines"] == 1
    ticks2 = itertools.count(0, 0.2)
    monkeypatch.setattr(diag_clock, "monotonic", lambda: next(ticks2))
    monkeypatch.setattr(limits, "QUERY_SECONDS", 0.5)
    data2 = diagnostics.query(root)
    assert data2["partial"] is True and data2["partial_reason"] == "TIME_LIMIT"
    assert data2["summary"]["scanned_segments"] == 1
    assert data2["summary"]["skipped_segments"] == 1
    assert data2["summary"]["corrupt_lines"] == 0


def test_line_reader_handles_errors_garbage_and_long_chunked_lines(root, clock, make_segment):
    assert list(reader._iter_lines(-1, float("inf"), {})) == []
    common = {"v": 1, "ts": "2026-12-28T12:00:00.000Z", "trace_id": "a" * 32, "run_id": "",
              "component": "cli", "event": "cli.start", "level": "INFO", "code": ""}
    valid = json.dumps(common).encode() + b"\n"
    body = b"a" * 70_000 + b"\n" + valid
    make_segment(clock.current, "1111111111111111", body=body)
    make_segment(clock.current, "2222222222222222", body=b"c" * 70_000)
    data = diagnostics.query(root)
    assert data["summary"]["corrupt_lines"] == 2
    assert data["summary"]["scanned_events"] == 1
    assert data["result"]["total"] == 1
    assert data["result"]["items"][0]["event"] == "cli.start"


def test_query_segment_open_and_marker_races(root, clock, make_segment, monkeypatch):
    make_segment(clock.current, "1111111111111111", body=(
        json.dumps({"v": 1, "ts": "2026-12-28T12:00:00.000Z", "trace_id": "a" * 32,
                    "run_id": "", "component": "cli", "event": "cli.start",
                    "level": "INFO", "code": ""}).encode() + b"\n"))
    make_segment(clock.current, "2222222222222222")
    original_open = storage.open_segment

    def broken_open(logs, segment):
        if segment.seg_id == "1111111111111111":
            raise storage.LogPathUnsafe()
        if segment.seg_id == "2222222222222222":
            raise OSError(errno.EIO, "io")
        return original_open(logs, segment)

    monkeypatch.setattr(storage, "open_segment", broken_open)
    data = diagnostics.query(root)
    assert data["summary"]["ignored_files"] == 2
    assert data["result"]["total"] == 0
    bad = root.parent / "bad-header.jsonl"
    bad.write_bytes(b"not a marker\n" + json.dumps(
        {"v": 1, "ts": "2026-12-28T12:00:00.000Z", "trace_id": "a" * 32, "run_id": "",
         "component": "cli", "event": "cli.start", "level": "INFO", "code": ""}).encode() + b"\n")

    def bad_header_open(logs, segment):
        if segment.seg_id == "1111111111111111":
            return os.open(bad, os.O_RDONLY)
        return original_open(logs, segment)

    monkeypatch.setattr(storage, "open_segment", bad_header_open)
    data = diagnostics.query(root)
    assert data["summary"]["corrupt_lines"] == 1
    assert data["result"]["total"] == 0


def test_query_limit_one_and_nonmonotonic_trace_heap(root, clock):
    import time as real_time  # noqa: F401
    with diagnostics.bind(root, trace_id="1" * 32):
        clock.current = clock.current.replace(hour=12, minute=0, second=0, microsecond=0)
        clock.advance(seconds=3)
        diagnostics.emit("cli.start", level="WARN", code="ALPHA")
        clock.current = clock.current.replace(second=1)
        diagnostics.emit("cli.finish", level="WARN", code="ALPHA")
        clock.current = clock.current.replace(second=2)
        diagnostics.emit("cli.start")
    page = diagnostics.query(root, limit=1)
    assert page["result"]["total"] == 3 and len(page["result"]["items"]) == 1
    assert page["result"]["has_more"] is True
    assert page["errors"]["top"] == [{"code": "ALPHA", "count": 2, "trace_count": 1,
                                      "last_ts": "2026-12-28T12:00:03.000Z"}]
    old_limit = limits.TRACE_EVENT_LIMIT
    limits.TRACE_EVENT_LIMIT = 1
    try:
        trace = diagnostics.query(root, trace_id="1" * 32)["trace"]
    finally:
        limits.TRACE_EVENT_LIMIT = old_limit
    assert trace["count"] == 3 and trace["truncated"] is True
    assert len(trace["events"]) == 1
    assert trace["events"][0]["ts"] == "2026-12-28T12:00:03.000Z"


def test_corrupt_common_schema_variants(root, clock, make_segment):
    base = {"v": 1, "ts": "2026-12-28T12:00:00.000Z", "trace_id": "a" * 32, "run_id": "",
            "component": "api", "event": "api.request", "level": "INFO", "code": ""}
    variants = [
        {**base, "ts": None},
        {**base, "ts": "2026-12-28 12:00:00.000Z"},
        {**base, "ts": "2026-02-30T12:00:00.000Z"},
        {**base, "run_id": "x" * 64},
        {**base, "component": "server"},
        {**base, "level": "DEBUG"},
        {**base, "code": "lowercase"},
        base,
    ]
    body = b"".join(json.dumps(item).encode() + b"\n" for item in variants)
    make_segment(clock.current, "1111111111111111", body=body)
    data = diagnostics.query(root)
    assert data["summary"]["corrupt_lines"] == 7
    assert data["summary"]["scanned_events"] == 1
    assert data["result"]["total"] == 1


def test_schema_helper_edges():
    with pytest.raises(ValueError) as exc:
        schema.timestamp_us("bad")
    assert str(exc.value) == "LOG_FILTER_INVALID"
    assert schema.valid_ts(None) is False
    assert schema.valid_ts("bad") is False
    assert schema.valid_ts("2026-02-30T00:00:00.000Z") is False
    assert schema.valid_ts("2026-12-28T12:00:00.000Z") is True
    assert schema._string_field("route", "/") == "/"
    assert schema._string_field("route", "api") is None
    assert schema._string_field("route", "/a/b/c/d/e/f/g/h/i") is None
    assert schema._string_field("route", "/api/studio/jobs/12345") is None
    assert schema._string_field("route", "/api/studio/jobs/abcdef123456") is None
    assert schema._string_field("route", "/api/studio/jobs?x=1") is None
    assert schema._string_field("route", "/api/studio/jobs#x") is None
    assert schema._string_field("route", "/api/studio/jobs%20") is None
    assert schema._string_field("route", "/api/..") is None
    assert schema._string_field("route", "/api/studio/jobs") == "/api/studio/jobs"
    assert schema._string_field("route", "/api/studio/jobs/{id}") == "/api/studio/jobs/{id}"
    assert schema._string_field("unknown", "x") is None
    assert schema._optional_value("result_fields", []) is None
    assert schema._optional_value("result_fields", ["a"] * 33) is None
    assert schema._optional_value("cost_usd", True) is None
    assert schema._optional_value("cost_usd", float("inf")) is None
    assert schema._optional_value("cost_usd", -1) is None
    assert schema._optional_value("duration_ms", 10 ** 10) is None
    assert schema._optional_value("http_status", 200) == 200


def test_emit_internal_failure_edges(root, clock, monkeypatch):
    class BadPath:
        def __fspath__(self):
            raise ValueError("bad path")

    with pytest.raises(ValueError) as exc:
        with diagnostics.bind(BadPath()):  # type: ignore[arg-type]
            pass
    assert str(exc.value) == "LOG_BIND_INVALID"

    with diagnostics.bind(root, trace_id="a" * 32):
        original_dumps = json.dumps
        try:
            json.dumps = lambda *a, **k: (_ for _ in ()).throw(ValueError("no"))  # type: ignore[assignment]
            assert diagnostics.emit("cli.start") is False
        finally:
            json.dumps = original_dumps
        original_clean = schema.clean_fields
        monkeypatch.setattr(schema, "clean_fields",
                            lambda fields: (_ for _ in ()).throw(RuntimeError("boom")))
        assert diagnostics.emit("cli.start") is False
        monkeypatch.setattr(schema, "clean_fields", original_clean)
        monkeypatch.setattr(storage, "record_failure",
                            lambda root, code: (_ for _ in ()).throw(RuntimeError("nested")))
        assert diagnostics.emit("unknown.event") is False
    health = diagnostics.query(root)["health"]
    assert health["write_failures"] >= 2


def test_cli_internal_error_mapping(root, write_project, monkeypatch):
    _project(root, write_project)
    bad = argparse.Namespace(project=123)
    with pytest.raises(ProjectError) as exc:
        cli.execute(bad)
    assert str(exc.value) == "PROJECT_NOT_FOUND"
    monkeypatch.setattr(cli, "_identity",
                        lambda path: (_ for _ in ()).throw(RuntimeError("raw /secret/path")))
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(root)]))
    assert str(exc.value) == "INVALID_CONFIG"
    assert "secret" not in str(exc.value)
    monkeypatch.setattr(cli, "_identity", lambda path: None)
    monkeypatch.setattr(cli, "query",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("WEIRD /secret")))
    with pytest.raises(ProjectError) as exc:
        cli.execute(_parser().parse_args(["logs", "--project", str(root)]))
    assert str(exc.value) == "LOG_UNAVAILABLE"
    assert "secret" not in str(exc.value)


def test_cli_identity_unreadable_config(tmp_path):
    if os.geteuid() == 0:
        return
    root = tmp_path / "unreadable"
    root.mkdir()
    target = root / "factorlab.toml"
    target.write_text("protocol = 'factorlab.project/1'\n", encoding="utf-8")
    os.chmod(target, 0o000)
    try:
        with pytest.raises(ProjectError) as exc:
            cli._identity(root)
        assert str(exc.value) == "INVALID_CONFIG"
    finally:
        os.chmod(target, 0o600)


def test_short_write_helper_raises(monkeypatch):
    monkeypatch.setattr(storage.os, "write", lambda fd, data: 0)
    with pytest.raises(OSError) as exc:
        storage._write_all(1, b"payload")
    assert exc.value.errno == errno.EIO
