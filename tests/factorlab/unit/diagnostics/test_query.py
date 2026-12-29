"""Query filtering, pagination, aggregation, trace analysis and partial results."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from factorlab import diagnostics
from factorlab.diagnostics import limits

RUN = "a" * 64
OTHER_RUN = "b" * 64
EMPTY_FILTERS = {
    "level": "", "component": "", "code": "", "trace_id": "", "run_id": "",
    "since": "", "layer": "", "status": "", "limit": 50, "offset": 0,
}
LEVELS = ("INFO", "WARN", "ERROR")
COMPONENTS = ("cli", "server", "api", "worker", "model", "browser")
RESULTS = ("success", "failure", "refused", "cancelled", "unknown")
TYPES = ("question", "recipe", "patch", "source", "spec", "plugin", "proposal", "trial", "invalid", "unavailable")


def _event(ts: str, trace: str = "a" * 32, event: str = "cli.start", level: str = "INFO",
           code: str = "", **extra) -> dict:
    return {
        "v": 1, "ts": ts, "trace_id": trace, "run_id": OTHER_RUN, "component": event.split(".")[0],
        "event": event, "level": level, "code": code, **extra,
    }


def test_empty_response_schema_and_read_only(root, clock):
    data = diagnostics.query(root)
    assert set(data) == {"v", "generated_at", "partial", "partial_reason", "filters", "result",
                         "summary", "errors", "models", "trace", "health"}
    assert data["v"] == 1 and data["partial"] is False and data["partial_reason"] == ""
    assert data["generated_at"] == "2026-12-28T12:00:00.000Z"
    assert data["filters"] == EMPTY_FILTERS
    assert data["result"] == {"items": [], "total": 0, "limit": 50, "offset": 0, "has_more": False}
    assert data["summary"] == {
        "scanned_segments": 0, "skipped_segments": 0, "scanned_bytes": 0,
        "scanned_events": 0, "matched_events": 0, "corrupt_lines": 0, "ignored_files": 0,
        "by_level": {k: 0 for k in LEVELS},
        "by_component": {k: 0 for k in COMPONENTS},
    }
    assert data["errors"] == {"top": [], "frequent": [], "threshold": 3}
    assert data["models"] == {
        "starts": 0, "total": 0,
        "by_result": {k: 0 for k in RESULTS},
        "by_type": {k: 0 for k in TYPES},
        "duration_ms": {"count": 0, "avg": None, "max": None, "success_avg": None, "failure_avg": None},
        "cost_usd": {"status": "unknown", "known_total": None, "known_count": 0, "unknown_count": 0},
        "input_tokens": {"status": "unknown", "known_total": None, "known_count": 0, "unknown_count": 0},
        "output_tokens": {"status": "unknown", "known_total": None, "known_count": 0, "unknown_count": 0},
        "failure_codes": [],
    }
    assert data["trace"] == {"trace_id": "", "count": 0, "truncated": False, "components": [], "events": []}
    assert data["health"] == {
        "status": "ok", "write_failures": 0, "last_write_error": "", "last_failure_ts": "",
        "managed_segments": 0, "managed_bytes": 0, "oldest_segment_ts": "", "newest_segment_ts": "",
        "max_bytes": 100_000_000, "retention_days": 7, "max_segment_bytes": 5_000_000,
        "max_line_bytes": 16_384,
    }
    assert not (root / "artifacts").exists()


@pytest.mark.parametrize("kwargs", [
    {"level": "DEBUG"}, {"level": "info"}, {"level": 1}, {"level": None},
    {"component": "other"}, {"component": 3},
    {"code": "lower"}, {"code": "X"}, {"code": "A B"}, {"code": 4},
    {"trace_id": "A" * 32}, {"trace_id": "a" * 31}, {"trace_id": 5},
    {"run_id": "b" * 63}, {"run_id": "B" * 64}, {"run_id": []},
    {"layer": "L7"}, {"layer": "l2"}, {"layer": 2},
    {"status": "Bad"}, {"status": "ok value"}, {"status": 9},
    {"since": "0h"}, {"since": "1m"}, {"since": "-1h"}, {"since": "1H"},
    {"since": "2026-12-28T12:00:00"}, {"since": "2026-12-28T12:00:00+01:00"},
    {"since": "2026-02-30T00:00:00Z"}, {"since": "2026-12-28 12:00:00Z"},
    {"since": 12}, {"since": None},
    {"limit": 0}, {"limit": 201}, {"limit": "abc"}, {"limit": "1.5"}, {"limit": True},
    {"limit": -1}, {"limit": None}, {"limit": 1.5},
    {"offset": -1}, {"offset": 10_001}, {"offset": "x"}, {"offset": True}, {"offset": None},
])
def test_filter_validation_matrix(root, kwargs):
    with pytest.raises(ValueError) as exc:
        diagnostics.query(root, **kwargs)
    assert str(exc.value) == "LOG_FILTER_INVALID"


def test_filter_validation_accepts_valid_forms(root, clock):
    assert diagnostics.query(root, level="ERROR", component="api", code="MODEL_FAILED",
                             trace_id="a" * 32, run_id="b" * 64, layer="L2", status="success",
                             since="7d", limit="200", offset="10000")["result"]["total"] == 0
    for since in ("1h", "24h", "7d", "9999h", "2026-12-28T12:00:00Z",
                  "2026-12-28T12:00:00.123456Z", "2026-12-28T12:00:00+00:00"):
        diagnostics.query(root, since=since)
    for limit in (1, 50, 200, "1", "50", "200"):
        assert diagnostics.query(root, limit=limit)["result"]["limit"] == int(limit)
    for offset in (0, 10_000, "0", "500"):
        assert diagnostics.query(root, offset=offset)["result"]["offset"] == int(offset)


def test_since_exact_boundaries_and_relative_forms(root, clock):
    base = datetime(2026, 12, 28, 12, 0, 0, tzinfo=timezone.utc)
    with diagnostics.bind(root, trace_id="a" * 32):
        clock.current = datetime(2026, 12, 28, 10, 59, 59, 999000, tzinfo=timezone.utc)
        diagnostics.emit("cli.start", item_count=1)
        clock.current = base - timedelta(hours=1)
        diagnostics.emit("cli.start", item_count=2)
        clock.current = base
        diagnostics.emit("cli.start", item_count=3)
    clock.current = base
    assert diagnostics.query(root, since="1h")["result"]["total"] == 2
    assert diagnostics.query(root, since="2h")["result"]["total"] == 3
    assert diagnostics.query(root, since="24h")["result"]["total"] == 3
    assert diagnostics.query(root, since="7d")["result"]["total"] == 3
    # Inclusive lower bound at millisecond/microsecond precision.
    assert diagnostics.query(root, since="2026-12-28T11:00:00.000Z")["result"]["total"] == 2
    assert diagnostics.query(root, since="2026-12-28T11:00:00.001Z")["result"]["total"] == 1
    assert diagnostics.query(root, since="2026-12-28T10:59:59.999Z")["result"]["total"] == 3
    assert diagnostics.query(root, since="2026-12-28T10:59:59.999001Z")["result"]["total"] == 2
    assert diagnostics.query(root, since="2026-12-28T11:00:00+00:00")["result"]["total"] == 2
    assert diagnostics.query(root, since="2026-12-28T13:00:00.000Z")["result"]["total"] == 0
    items = diagnostics.query(root, since="1h")["result"]["items"]
    assert [i["item_count"] for i in items] == [3, 2]


def test_filters_pagination_sorting_and_run_isolation(root, clock):
    with diagnostics.bind(root, run_id=RUN, trace_id="1" * 32):
        clock.current = clock.current.replace(microsecond=0)
        for index in range(5):
            diagnostics.emit("api.request", level="ERROR" if index == 2 else "INFO",
                             code="API_FAILED" if index == 2 else "",
                             route="/api/studio/jobs", method="GET", http_status=200,
                             layer="L2" if index < 3 else "L3",
                             status="failed" if index == 2 else "success")
            clock.advance(milliseconds=1)
    with diagnostics.bind(root, run_id=OTHER_RUN, trace_id="2" * 32):
        clock.advance(milliseconds=1)
        diagnostics.emit("model.result", level="ERROR", code="MODEL_FAILED",
                         provider="CODEBUDDY", model="GPT-5.6", result_kind="failure",
                         duration_ms=50)
    assert diagnostics.query(root)["result"]["total"] == 6
    assert diagnostics.query(root, level="ERROR")["result"]["total"] == 2
    assert diagnostics.query(root, component="api")["result"]["total"] == 5
    assert diagnostics.query(root, code="MODEL_FAILED")["result"]["total"] == 1
    assert diagnostics.query(root, trace_id="1" * 32)["result"]["total"] == 5
    assert diagnostics.query(root, run_id=OTHER_RUN)["result"]["total"] == 1
    assert diagnostics.query(root, layer="L2")["result"]["total"] == 3
    assert diagnostics.query(root, layer="L2", status="failed")["result"]["total"] == 1
    assert diagnostics.query(root, layer="L3", status="failed")["result"]["total"] == 0
    assert diagnostics.query(root, status="success", component="api")["result"]["total"] == 4
    assert diagnostics.query(root, level="ERROR", component="api", layer="L2")["result"]["total"] == 1
    full = diagnostics.query(root, limit=200)
    assert full["result"]["total"] == 6
    all_ts = [i["ts"] for i in full["result"]["items"]]
    assert all_ts == sorted(all_ts, reverse=True)
    pages = []
    for offset in (0, 2, 4):
        page = diagnostics.query(root, limit="2", offset=offset)
        assert page["result"]["total"] == 6 and page["result"]["limit"] == 2 and page["result"]["offset"] == offset
        assert page["result"]["has_more"] is (offset + len(page["result"]["items"]) < 6)
        pages.extend(i["ts"] for i in page["result"]["items"])
    assert pages == all_ts
    tail = diagnostics.query(root, limit=2, offset=6)
    assert tail["result"]["items"] == [] and tail["result"]["has_more"] is False
    wide = diagnostics.query(root, limit=2, offset=10000)
    assert wide["result"]["items"] == [] and wide["result"]["total"] == 6
    s = full["summary"]
    assert s["matched_events"] == 6 and s["scanned_events"] == 6
    assert s["by_level"] == {"INFO": 4, "WARN": 0, "ERROR": 2}
    assert s["by_component"] == {"cli": 0, "server": 0, "api": 5, "worker": 0, "model": 1, "browser": 0}
    # Repeated queries over the same fixed logs are stable even with tied timestamps.
    with diagnostics.bind(root, trace_id="3" * 32):
        diagnostics.emit("cli.start")
        diagnostics.emit("cli.start")
    first = [i["ts"] for i in diagnostics.query(root, component="cli")["result"]["items"]]
    second = [i["ts"] for i in diagnostics.query(root, component="cli")["result"]["items"]]
    assert first == second


def test_projection_strips_unknown_and_invalid_legacy_fields(root, clock, make_segment):
    common = {"v": 1, "ts": "2026-12-28T12:00:00.000Z", "trace_id": "a" * 32, "run_id": "",
              "component": "api", "event": "api.request", "level": "INFO", "code": ""}
    lines = [
        json.dumps({**common, "secret": "LEAK_ME", "route": "/api/studio/jobs",
                    "provider": "/etc/passwd", "result_fields": ["ok", "Bad Key"],
                    "duration_ms": "fast", "nested": {"x": 1}}),
        "{bad json",
        json.dumps({**common, "v": 2}),
        json.dumps({k: v for k, v in common.items() if k != "event"}),
        json.dumps({**common, "trace_id": "Z" * 32}),
        json.dumps([1, 2, 3]),
        json.dumps({**common, "event": "evil.event"}),
        '{"x":"' + "a" * 20_000 + '"}',
        json.dumps({**common, "ts": "2026-12-28T12:00:01.000Z", "event": "cli.finish",
                    "component": "cli"}),
        '{"v":1,"ts":',  # truncated without newline
    ]
    body = ("\n".join(lines)).encode()  # no trailing newline for the last line
    make_segment(clock.current, "0123456789abcdef", body=body)
    data = diagnostics.query(root)
    assert data["summary"]["corrupt_lines"] == 8
    assert data["summary"]["scanned_events"] == 2
    assert data["result"]["total"] == 2
    first, second = data["result"]["items"]
    assert second == {**common, "route": "/api/studio/jobs"}
    assert set(second) == {"v", "ts", "trace_id", "run_id", "component", "event", "level", "code", "route"}
    assert first["event"] == "cli.finish"
    dumped = json.dumps(data)
    assert "LEAK_ME" not in dumped and "/etc/passwd" not in dumped and "evil.event" not in dumped
    assert data["health"]["status"] == "degraded"


def test_error_aggregation_and_frequent_hint(root, clock):
    for level, code in (("WARN", "ALPHA"), ("ERROR", "ALPHA"), ("ERROR", "ALPHA"),
                            ("ERROR", "BETA"), ("ERROR", "BETA"), ("WARN", "BETA"),
                            ("ERROR", "GAMMA"), ("WARN", "DELTA"), ("WARN", "DELTA"),
                            ("INFO", "IGNORED")):
        with diagnostics.bind(root):
            clock.advance(milliseconds=10)
            diagnostics.emit("api.request", level=level, code=code)
    data = diagnostics.query(root)
    assert data["errors"]["threshold"] == 3
    assert data["errors"]["top"] == [
        {"code": "ALPHA", "count": 3, "last_ts": "2026-12-28T12:00:00.030Z"},
        {"code": "BETA", "count": 3, "last_ts": "2026-12-28T12:00:00.060Z"},
        {"code": "DELTA", "count": 2, "last_ts": "2026-12-28T12:00:00.090Z"},
        {"code": "GAMMA", "count": 1, "last_ts": "2026-12-28T12:00:00.070Z"},
    ]
    assert data["errors"]["frequent"] == ["ALPHA", "BETA"]
    warn = diagnostics.query(root, level="WARN")["errors"]
    assert warn["top"] == [
        {"code": "DELTA", "count": 2, "last_ts": "2026-12-28T12:00:00.090Z"},
        {"code": "ALPHA", "count": 1, "last_ts": "2026-12-28T12:00:00.010Z"},
        {"code": "BETA", "count": 1, "last_ts": "2026-12-28T12:00:00.060Z"},
    ]
    assert warn["frequent"] == []
    # More than ten distinct codes are truncated to the top ten.
    with diagnostics.bind(root, trace_id="b" * 32):
        for index in range(12):
            diagnostics.emit("cli.finish", level="ERROR", code=f"CODE{index:02d}")
    top = diagnostics.query(root, component="cli")["errors"]["top"]
    assert len(top) == 10


def test_one_failure_across_components_is_not_three_incidents(root, clock):
    for attempt in range(3):
        with diagnostics.bind(root) as trace_id:
            for event in ("model.result", "api.command", "api.request"):
                assert diagnostics.emit(event, level="ERROR", code="HYPOTHESIS_SPEC_INVALID")
        matched = diagnostics.query(root)
        errors = matched["errors"]
        assert errors["top"][0]["count"] == 3 * (attempt + 1)
        assert errors["top"][0].get("trace_count") == attempt + 1
        assert errors["frequent"] == (["HYPOTHESIS_SPEC_INVALID"] if attempt == 2 else [])
        assert matched["models"]["total"] == attempt + 1
        assert diagnostics.query(root, trace_id=trace_id)["errors"]["frequent"] == []


def test_trace_lookup_reaches_retained_segment_outside_overview_budget(root, clock, monkeypatch):
    with diagnostics.bind(root, trace_id="d" * 32):
        diagnostics.emit("model.result", status="success")
    clock.advance(seconds=3601)
    with diagnostics.bind(root, trace_id="e" * 32):
        for _ in range(10):
            diagnostics.emit("api.request", status="success")
    monkeypatch.setattr(limits, "SCAN_BYTE_LIMIT", 500)
    assert diagnostics.query(root)["partial"]
    report = diagnostics.query(root, trace_id="d" * 32)
    assert report["trace"]["count"] == 1
    assert report["trace"]["events"][0]["event"] == "model.result"
    assert not report["partial"]
    monkeypatch.setattr(limits, "QUERY_SECONDS", 0)
    assert diagnostics.query(root, trace_id="d" * 32)["partial_reason"] == "TIME_LIMIT"


def test_model_analysis_results_duration_and_unknown_metering(root, clock):
    with diagnostics.bind(root, trace_id="a" * 32):
        clock.current = clock.current.replace(microsecond=0)
        diagnostics.emit("model.start", provider="CODEBUDDY", model="GPT-5.6")
        clock.advance(milliseconds=1)
        diagnostics.emit("model.result", provider="CODEBUDDY", model="GPT-5.6",
                         result_kind="success", result_type="recipe", result_fields=["lookback"],
                         duration_ms=100, cost_usd=0.5, input_tokens=10, output_tokens=5)
        diagnostics.emit("model.result", provider="LOCAL", model="Claude-Sonnet-5",
                         level="ERROR", code="MODEL_FAILED", result_kind="failure",
                         result_type="patch", duration_ms=300, output_tokens=7)
        diagnostics.emit("model.result", provider="LOCAL", model="Claude-Sonnet-5",
                         result_kind="refused", result_type="recipe", code="MODEL_REFUSED",
                         duration_ms=200, cost_usd=0, input_tokens=0, output_tokens=0)
        diagnostics.emit("model.result", provider="CODEBUDDY", model="hy4.1-flash")
        diagnostics.emit("model.result", provider="CODEX", model="gpt-6",
                         result_kind="cancelled", result_type="trial", code="MODEL_CANCELLED",
                         duration_ms=50)
        diagnostics.emit("api.request", duration_ms=999, code="API_FAILED")
    data = diagnostics.query(root)
    models = data["models"]
    assert models["starts"] == 1 and models["total"] == 5
    assert models["by_result"] == {"success": 1, "failure": 1, "refused": 1,
                                   "cancelled": 1, "unknown": 1}
    assert models["by_type"]["recipe"] == 2 and models["by_type"]["patch"] == 1
    assert models["by_type"]["trial"] == 1 and models["by_type"]["question"] == 0
    assert models["duration_ms"] == {"count": 4, "avg": 162.5, "max": 300,
                                     "success_avg": 100.0, "failure_avg": 300.0}
    assert models["cost_usd"] == {"status": "partial", "known_total": 0.5,
                                  "known_count": 2, "unknown_count": 3}
    assert models["input_tokens"] == {"status": "partial", "known_total": 10,
                                      "known_count": 2, "unknown_count": 3}
    assert models["output_tokens"] == {"status": "partial", "known_total": 12,
                                       "known_count": 3, "unknown_count": 2}
    assert models["failure_codes"] == [
        {"code": "MODEL_CANCELLED", "count": 1},
        {"code": "MODEL_FAILED", "count": 1},
        {"code": "MODEL_REFUSED", "count": 1},
    ]
    # Filtered to one failing call with no cost: unknown is not zero.
    one = diagnostics.query(root, code="MODEL_FAILED")["models"]
    assert one["total"] == 1
    assert one["cost_usd"] == {"status": "unknown", "known_total": None,
                               "known_count": 0, "unknown_count": 1}
    assert one["input_tokens"] == {"status": "unknown", "known_total": None,
                                   "known_count": 0, "unknown_count": 1}
    assert one["output_tokens"] == {"status": "known", "known_total": 7,
                                    "known_count": 1, "unknown_count": 0}
    assert one["duration_ms"] == {"count": 1, "avg": 300.0, "max": 300,
                                  "success_avg": None, "failure_avg": 300.0}
    # A known zero cost is distinct from unknown.
    zero = diagnostics.query(root, code="MODEL_REFUSED")["models"]
    assert zero["cost_usd"] == {"status": "known", "known_total": 0.0,
                                "known_count": 1, "unknown_count": 0}
    assert zero["input_tokens"]["known_total"] == 0 and zero["cost_usd"]["known_total"] is not None
    # No model.result events -> nulls, never zeros.
    none = diagnostics.query(root, component="api")["models"]
    assert none["total"] == 0 and none["duration_ms"]["avg"] is None
    assert none["cost_usd"]["known_total"] is None and none["cost_usd"]["status"] == "unknown"


def test_trace_timeline_components_and_truncation(root, clock, monkeypatch):
    with diagnostics.bind(root, run_id=RUN, trace_id="1" * 32):
        clock.current = clock.current.replace(microsecond=0)
        diagnostics.emit("browser.page", page="research")
        clock.advance(milliseconds=10)
        diagnostics.emit("api.request", method="GET", route="/api/studio/jobs", http_status=200)
        clock.advance(milliseconds=10)
        diagnostics.emit("model.start", provider="CODEBUDDY", model="GPT-5.6")
        clock.advance(milliseconds=10)
        diagnostics.emit("model.result", provider="CODEBUDDY", model="GPT-5.6",
                         result_kind="success", result_type="recipe",
                         result_fields=["lookback", "window"], duration_ms=120)
    with diagnostics.bind(root, run_id=RUN, trace_id="2" * 32):
        diagnostics.emit("cli.start", operation="other")
    data = diagnostics.query(root, trace_id="1" * 32, limit=2)
    assert [i["event"] for i in data["result"]["items"]] == ["model.result", "model.start"]
    trace = data["trace"]
    assert trace["trace_id"] == "1" * 32 and trace["count"] == 4 and trace["truncated"] is False
    assert trace["components"] == ["browser", "api", "model"]
    assert [e["event"] for e in trace["events"]] == [
        "browser.page", "api.request", "model.start", "model.result"]
    assert [e["ts"] for e in trace["events"]] == sorted(e["ts"] for e in trace["events"])
    assert trace["events"][-1]["result_type"] == "recipe"
    assert trace["events"][-1]["result_fields"] == ["lookback", "window"]
    assert "run_id" in trace["events"][0] and trace["events"][0]["run_id"] == RUN
    # Without a trace filter the trace block stays empty.
    empty = diagnostics.query(root)
    assert empty["trace"] == {"trace_id": "", "count": 0, "truncated": False,
                              "components": [], "events": []}
    # Trace truncation keeps the newest N events and sorts them ascending.
    monkeypatch.setattr(limits, "TRACE_EVENT_LIMIT", 2)
    clipped = diagnostics.query(root, trace_id="1" * 32)["trace"]
    assert clipped["count"] == 4 and clipped["truncated"] is True
    assert [e["event"] for e in clipped["events"]] == ["model.start", "model.result"]
    assert clipped["components"] == ["model"]


def test_partial_scan_limit_and_time_limit(root, clock, monkeypatch):
    with diagnostics.bind(root, trace_id="a" * 32):
        for index in range(5):
            clock.current = clock.current.replace(hour=12 + index)
            assert diagnostics.emit("cli.start", item_count=index) is True
    full = diagnostics.query(root)
    assert full["partial"] is False and full["partial_reason"] == ""
    assert full["result"]["total"] == 5 and full["summary"]["scanned_segments"] == 5
    monkeypatch.setattr(limits, "SCAN_BYTE_LIMIT", 500)
    part = diagnostics.query(root)
    assert part["partial"] is True and part["partial_reason"] == "SCAN_LIMIT"
    s = part["summary"]
    assert s["scanned_segments"] + s["skipped_segments"] == 5
    assert s["skipped_segments"] >= 1 and s["scanned_segments"] >= 1
    assert s["scanned_bytes"] <= 500
    assert part["result"]["total"] == s["scanned_events"] < 5
    assert part["health"]["status"] == "degraded"
    # Newest-first scan returns the newest segment's event.
    assert part["result"]["items"][0]["item_count"] == 4
    # Time limit stops before scanning any segment and is explicit.
    monkeypatch.setattr(limits, "SCAN_BYTE_LIMIT", 24_000_000)
    monkeypatch.setattr(limits, "QUERY_SECONDS", 0)
    timed = diagnostics.query(root)
    assert timed["partial"] is True and timed["partial_reason"] == "TIME_LIMIT"
    assert timed["summary"]["scanned_segments"] == 0
    assert timed["summary"]["skipped_segments"] == 5
    assert timed["result"]["total"] == 0 and timed["result"]["items"] == []


def test_query_bounded_on_real_100mb_sparse_segment(root, clock, make_segment):
    make_segment(clock.current, "0123456789abcdef", size=100_000_000)
    started = time.monotonic()
    data = diagnostics.query(root)
    elapsed = time.monotonic() - started
    assert elapsed < 5.0
    assert data["partial"] is True and data["partial_reason"] in ("SCAN_LIMIT", "TIME_LIMIT")
    assert data["summary"]["scanned_bytes"] <= limits.SCAN_BYTE_LIMIT + 65_536
    assert data["summary"]["corrupt_lines"] >= 0
    assert data["health"]["managed_bytes"] == 100_000_000
    assert json.dumps(data)  # response remains JSON-serializable and bounded
    assert data["health"]["status"] == "degraded"


def test_query_health_merges_write_failures_and_stays_degraded(root, clock, monkeypatch):
    from factorlab.diagnostics import storage

    with diagnostics.bind(root, trace_id="a" * 32):
        assert diagnostics.emit("cli.start") is True
        writes = storage._write_all

        def fail_once(fd: int, data: bytes) -> None:
            raise OSError("disk full at /secret/location")

        monkeypatch.setattr(storage, "_write_all", fail_once)
        try:
            assert diagnostics.emit("cli.finish") is False
        finally:
            monkeypatch.setattr(storage, "_write_all", writes)
    data = diagnostics.query(root)
    assert data["health"]["write_failures"] == 1
    assert data["health"]["last_write_error"] == "LOG_WRITE_FAILED"
    assert data["health"]["last_failure_ts"] != ""
    assert data["health"]["status"] == "degraded"
    assert "/secret/location" not in json.dumps(data)
    clean = diagnostics.query(root, component="server")["health"]
    assert clean["status"] == "degraded" and clean["write_failures"] == 1


def test_query_does_not_create_health_file_or_modify_logs(root, clock):

    with diagnostics.bind(root, trace_id="a" * 32):
        diagnostics.emit("cli.start")
    logs = root / "artifacts" / "logs"
    before = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in logs.iterdir()}
    for _ in range(3):
        diagnostics.query(root)
        diagnostics.query(root, trace_id="a" * 32)
        diagnostics.query(root, limit=1, offset=1)
    after = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in logs.iterdir()}
    assert before == after
    assert ".health.json" not in after
