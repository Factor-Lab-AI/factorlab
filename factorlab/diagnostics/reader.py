"""Read-only, bounded query and aggregation over diagnostics segments."""

from __future__ import annotations

import heapq
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import clock, limits, schema, storage

_RELATIVE = re.compile(r"([1-9][0-9]{0,3})([hd])")
_ISO_SINCE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|\+00:00)"
)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

EMPTY_TRACE = {"trace_id": "", "count": 0, "truncated": False, "components": [], "events": []}


def _invalid() -> ValueError:
    return ValueError("LOG_FILTER_INVALID")


def _parse_int(value: object, low: int, high: int) -> int:
    if isinstance(value, bool):
        raise _invalid()
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,9}", value):
        number = int(value)
    else:
        raise _invalid()
    if not low <= number <= high:
        raise _invalid()
    return number


def _parse_since(value: object, moment: datetime) -> int | None:
    if not isinstance(value, str):
        raise _invalid()
    if value == "":
        return None
    relative = _RELATIVE.fullmatch(value)
    if relative:
        amount = int(relative.group(1))
        seconds = amount * 3600 if relative.group(2) == "h" else amount * 86400
        cutoff = moment - timedelta(seconds=seconds)
        delta = cutoff - _EPOCH
        return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
    iso = _ISO_SINCE.fullmatch(value)
    if not iso:
        raise _invalid()
    year, month, day, hour, minute, second = (int(part) for part in iso.groups()[:6])
    try:
        parsed = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
    except ValueError:
        raise _invalid() from None
    fraction = iso.group(7) or ""
    micros = int(fraction.ljust(6, "0")) if fraction else 0
    delta = parsed - _EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + micros


def _validate_filters(
    *, level, component, code, trace_id, run_id, since, limit, offset, layer, status, moment
):
    if not isinstance(level, str) or (level and level not in schema.LEVELS):
        raise _invalid()
    if not isinstance(component, str) or (component and component not in schema.COMPONENTS):
        raise _invalid()
    if not isinstance(code, str) or (code and not schema.CODE_RE.fullmatch(code)):
        raise _invalid()
    if not isinstance(trace_id, str) or (trace_id and not schema.TRACE_RE.fullmatch(trace_id)):
        raise _invalid()
    if not isinstance(run_id, str) or (
        run_id and (run_id == "" or not re.fullmatch(r"[0-9a-f]{64}", run_id))
    ):
        raise _invalid()
    if not isinstance(layer, str) or (layer and layer not in schema.LAYERS):
        raise _invalid()
    if not isinstance(status, str) or (
        status and not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", status)
    ):
        raise _invalid()
    cutoff = _parse_since(since, moment)
    size = _parse_int(limit, 1, 200)
    start = _parse_int(offset, 0, limits.MAX_OFFSET)
    return cutoff, size, start


def _iter_lines(fd: int, deadline: float, stats: dict):
    """Yield ("line", bytes) / ("corrupt", b"") / ("partial", bytes) with bounded memory."""
    max_bytes = limits.MAX_LINE_BYTES
    buffer = bytearray()
    discarding = False
    while True:
        if clock.monotonic() >= deadline:
            stats["timeout"] = True
            return
        try:
            chunk = os.read(fd, 65_536)
        except OSError:
            return
        if not chunk:
            break
        stats["bytes"] += len(chunk)
        position = 0
        length = len(chunk)
        while position < length:
            if discarding:
                newline = chunk.find(b"\n", position)
                if newline == -1:
                    position = length
                else:
                    discarding = False
                    position = newline + 1
                    yield ("corrupt", b"")
                continue
            newline = chunk.find(b"\n", position)
            if newline == -1:
                buffer.extend(chunk[position:])
                position = length
                if len(buffer) + 1 > max_bytes:
                    buffer.clear()
                    discarding = True
                break
            buffer.extend(chunk[position:newline])
            position = newline + 1
            piece = bytes(buffer)
            buffer.clear()
            if len(piece) + 1 > max_bytes:
                yield ("corrupt", b"")
            else:
                yield ("line", piece)
            if clock.monotonic() >= deadline:
                stats["timeout"] = True
                return
    if discarding:
        yield ("corrupt", b"")
    elif buffer:
        yield ("partial", bytes(buffer))


def _empty_response(
    filters: dict,
    moment: datetime,
    segments: list[storage.Segment],
    ignored_files: int,
    health_writes: dict,
    partial: bool = False,
    partial_reason: str = "",
    scanned_segments: int = 0,
    skipped_segments: int = 0,
    scanned_bytes: int = 0,
    scanned_events: int = 0,
    matched_events: int = 0,
    corrupt_lines: int = 0,
    by_level: dict | None = None,
    by_component: dict | None = None,
    errors_top: list | None = None,
    errors_frequent: list | None = None,
    models: dict | None = None,
    trace: dict | None = None,
    items: list | None = None,
) -> dict:
    write_failures = health_writes["write_failures"]
    degraded = bool(write_failures or ignored_files or corrupt_lines or partial)
    return {
        "v": 1,
        "generated_at": schema.format_ms(moment),
        "partial": partial,
        "partial_reason": partial_reason,
        "filters": filters,
        "result": {
            "items": items or [],
            "total": matched_events,
            "limit": filters["limit"],
            "offset": filters["offset"],
            "has_more": filters["offset"] + len(items or []) < matched_events,
        },
        "summary": {
            "scanned_segments": scanned_segments,
            "skipped_segments": skipped_segments,
            "scanned_bytes": scanned_bytes,
            "scanned_events": scanned_events,
            "matched_events": matched_events,
            "corrupt_lines": corrupt_lines,
            "ignored_files": ignored_files,
            "by_level": by_level or {level: 0 for level in schema.LEVELS},
            "by_component": by_component or {component: 0 for component in schema.COMPONENTS},
        },
        "errors": {"top": errors_top or [], "frequent": errors_frequent or [], "threshold": 3},
        "models": models or _empty_models(),
        "trace": trace or dict(EMPTY_TRACE),
        "health": {
            "status": "degraded" if degraded else "ok",
            "write_failures": write_failures,
            "last_write_error": health_writes["last_write_error"],
            "last_failure_ts": health_writes["last_failure_ts"],
            "managed_segments": len(segments),
            "managed_bytes": sum(segment.size for segment in segments),
            "oldest_segment_ts": segments[0].created_iso if segments else "",
            "newest_segment_ts": segments[-1].created_iso if segments else "",
            "max_bytes": limits.MAX_TOTAL_BYTES,
            "retention_days": limits.RETENTION_SECONDS // 86400,
            "max_segment_bytes": limits.MAX_SEGMENT_BYTES,
            "max_line_bytes": limits.MAX_LINE_BYTES,
        },
    }


def _empty_models() -> dict:
    return {
        "starts": 0,
        "total": 0,
        "by_result": {kind: 0 for kind in schema.RESULT_KINDS},
        "by_type": {kind: 0 for kind in schema.RESULT_TYPES},
        "duration_ms": {
            "count": 0,
            "avg": None,
            "max": None,
            "success_avg": None,
            "failure_avg": None,
        },
        "cost_usd": {
            "status": "unknown",
            "known_total": None,
            "known_count": 0,
            "unknown_count": 0,
        },
        "input_tokens": {
            "status": "unknown",
            "known_total": None,
            "known_count": 0,
            "unknown_count": 0,
        },
        "output_tokens": {
            "status": "unknown",
            "known_total": None,
            "known_count": 0,
            "unknown_count": 0,
        },
        "failure_codes": [],
    }


def query(
    root: Path,
    *,
    level: str = "",
    component: str = "",
    code: str = "",
    trace_id: str = "",
    run_id: str = "",
    since: str = "",
    limit: int = 50,
    offset: int = 0,
    layer: str = "",
    status: str = "",
) -> dict:
    moment = clock.now().astimezone(timezone.utc)
    cutoff, limit_value, offset_value = _validate_filters(
        level=level,
        component=component,
        code=code,
        trace_id=trace_id,
        run_id=run_id,
        since=since,
        limit=limit,
        offset=offset,
        layer=layer,
        status=status,
        moment=moment,
    )
    filters = {
        "level": level,
        "component": component,
        "code": code,
        "trace_id": trace_id,
        "run_id": run_id,
        "since": since,
        "layer": layer,
        "status": status,
        "limit": limit_value,
        "offset": offset_value,
    }
    try:
        with storage.logs_fd(root, create=False) as logs:
            if logs is None:
                health = storage.health_snapshot(root, None)
                return _empty_response(filters, moment, [], 0, health)
            try:
                segments, ignored_files, _ignored_bytes = storage.scan_logs(logs)
            except storage.LogUnavailable:
                raise ValueError("LOG_UNAVAILABLE") from None
            health_writes = storage.health_snapshot(root, logs)
            return _scan(
                logs,
                segments,
                ignored_files,
                filters,
                moment,
                cutoff,
                limit_value,
                offset_value,
                health_writes,
            )
    except storage.LogPathUnsafe:
        raise ValueError("LOG_PATH_UNSAFE") from None
    except storage.LogUnavailable:
        raise ValueError("LOG_UNAVAILABLE") from None
    except OSError:
        raise ValueError("LOG_UNAVAILABLE") from None


def _scan(
    logs: int,
    segments: list[storage.Segment],
    ignored_files: int,
    filters: dict,
    moment: datetime,
    cutoff: int | None,
    limit_value: int,
    offset_value: int,
    health_writes: dict,
) -> dict:
    started = clock.monotonic()
    deadline = started + limits.QUERY_SECONDS
    # A trace lookup is selective. Scan all retained segments for the identifier,
    # still subject to the time budget and full validation of every matching line.
    trace_id = filters["trace_id"]
    needle = trace_id.encode("ascii")
    byte_limit = limits.MAX_TOTAL_BYTES if trace_id else limits.SCAN_BYTE_LIMIT
    match_limit = offset_value + limit_value
    trace_limit = limits.TRACE_EVENT_LIMIT
    partial = False
    partial_reason = ""
    scanned_segments = 0
    skipped_segments = 0
    scanned_bytes = 0
    scanned_events = 0
    matched_events = 0
    corrupt_lines = 0
    by_level = {level: 0 for level in schema.LEVELS}
    by_component = {component: 0 for component in schema.COMPONENTS}
    code_counts: dict[str, int] = {}
    code_traces: dict[str, set[str]] = {}
    code_last: dict[str, str] = {}
    models = _empty_models()
    model_duration_sum = 0
    model_duration_count = 0
    model_duration_max = 0
    success_sum = 0
    success_count = 0
    failure_sum = 0
    failure_count = 0
    cost_total = 0
    cost_known = 0
    input_total = 0
    input_known = 0
    output_total = 0
    output_known = 0
    model_total = 0
    failure_codes: dict[str, int] = {}
    heap: list[tuple[tuple, dict]] = []
    trace_heap: list[tuple[tuple, dict]] = []
    trace_count = 0
    line_counter = 0
    order = list(reversed(segments))
    for index, segment in enumerate(order):
        if clock.monotonic() >= deadline:
            partial = True
            partial_reason = "TIME_LIMIT"
            skipped_segments = len(order) - index
            break
        if scanned_bytes + segment.size > byte_limit:
            partial = True
            partial_reason = "SCAN_LIMIT"
            skipped_segments = len(order) - index
            break
        try:
            fd = storage.open_segment(logs, segment)
        except storage.LogPathUnsafe:
            ignored_files += 1
            continue
        except OSError:
            ignored_files += 1
            continue
        scanned_segments += 1
        stats = {"bytes": 0, "timeout": False}
        try:
            lines = _iter_lines(fd, deadline, stats)
            header_done = False
            valid_marker = False
            for kind, raw in lines:
                if not header_done:
                    header_done = True
                    if kind == "line" and storage._valid_marker(
                        raw,
                        segment.seg_id,
                        datetime.fromtimestamp(segment.created_sec, tz=timezone.utc),
                    ):
                        valid_marker = True
                    else:
                        corrupt_lines += 1
                    continue
                if not valid_marker:
                    break
                line_counter += 1
                if kind == "line":
                    if needle and needle not in raw and b'"trace_id":"' in raw and b"\\" not in raw:
                        continue
                    event = schema.project_event(raw)
                else:
                    event = None
                    if kind == "partial":
                        corrupt_lines += 1
                        continue
                if event is None:
                    corrupt_lines += 1
                    continue
                scanned_events += 1
                if filters["level"] and event["level"] != filters["level"]:
                    continue
                if filters["component"] and event["component"] != filters["component"]:
                    continue
                if filters["code"] and event["code"] != filters["code"]:
                    continue
                if trace_id and event["trace_id"] != trace_id:
                    continue
                if filters["run_id"] and event["run_id"] != filters["run_id"]:
                    continue
                if filters["layer"] and event.get("layer") != filters["layer"]:
                    continue
                if filters["status"] and event.get("status") != filters["status"]:
                    continue
                timestamp = schema.timestamp_us(event["ts"])
                if cutoff is not None and timestamp < cutoff:
                    continue
                matched_events += 1
                by_level[event["level"]] += 1
                by_component[event["component"]] += 1
                if event["code"] and event["level"] in ("WARN", "ERROR"):
                    code_counts[event["code"]] = code_counts.get(event["code"], 0) + 1
                    code_traces.setdefault(event["code"], set()).add(event["trace_id"])
                    previous = code_last.get(event["code"], "")
                    if event["ts"] > previous:
                        code_last[event["code"]] = event["ts"]
                if event["event"] == "model.start":
                    models["starts"] += 1
                elif event["event"] == "model.result":
                    model_total += 1
                    result_kind = event.get("result_kind", "unknown")
                    models["by_result"][result_kind] += 1
                    result_type = event.get("result_type")
                    if result_type is not None:
                        models["by_type"][result_type] += 1
                    if "duration_ms" in event:
                        value = event["duration_ms"]
                        model_duration_count += 1
                        model_duration_sum += value
                        model_duration_max = max(model_duration_max, value)
                        if result_kind == "success":
                            success_count += 1
                            success_sum += value
                        elif result_kind == "failure":
                            failure_count += 1
                            failure_sum += value
                    if "cost_usd" in event:
                        cost_known += 1
                        cost_total += event["cost_usd"]
                    if "input_tokens" in event:
                        input_known += 1
                        input_total += event["input_tokens"]
                    if "output_tokens" in event:
                        output_known += 1
                        output_total += event["output_tokens"]
                    if event["code"]:
                        failure_codes[event["code"]] = failure_codes.get(event["code"], 0) + 1
                order_key = (timestamp, segment.created_sec, segment.seg_id, line_counter)
                if trace_id:
                    trace_count += 1
                    entry = (order_key, event)
                    if len(trace_heap) < trace_limit:
                        heapq.heappush(trace_heap, entry)
                    elif order_key > trace_heap[0][0]:
                        heapq.heapreplace(trace_heap, entry)
                entry = (order_key, event)
                if len(heap) < match_limit:
                    heapq.heappush(heap, entry)
                elif order_key > heap[0][0]:
                    heapq.heapreplace(heap, entry)
            if not header_done:
                corrupt_lines += 1
        finally:
            os.close(fd)
        scanned_bytes += stats["bytes"]
        if stats["timeout"]:
            partial = True
            partial_reason = "TIME_LIMIT"
            skipped_segments = len(order) - index - 1
            break
    models["total"] = model_total
    if model_duration_count:
        models["duration_ms"] = {
            "count": model_duration_count,
            "avg": round(model_duration_sum / model_duration_count, 3),
            "max": model_duration_max,
            "success_avg": round(success_sum / success_count, 3) if success_count else None,
            "failure_avg": round(failure_sum / failure_count, 3) if failure_count else None,
        }
    else:
        models["duration_ms"] = {
            "count": 0,
            "avg": None,
            "max": None,
            "success_avg": None,
            "failure_avg": None,
        }
    models["cost_usd"] = _meter(cost_known, model_total, round(cost_total, 6))
    models["input_tokens"] = _meter(input_known, model_total, input_total)
    models["output_tokens"] = _meter(output_known, model_total, output_total)
    models["failure_codes"] = [
        {"code": code, "count": count}
        for code, count in sorted(failure_codes.items(), key=lambda item: (-item[1], item[0]))[:10]
    ]
    ranked_codes = sorted(code_counts, key=lambda k: (-len(code_traces[k]), -code_counts[k], k))[
        :10
    ]
    errors_top = []
    errors_frequent = []
    for code in ranked_codes:
        count = code_counts[code]
        traces = len(code_traces[code])
        entry = {"code": code, "count": count, "last_ts": code_last[code]}
        if traces != count:
            entry["trace_count"] = traces
        if traces >= 3:
            errors_frequent.append(code)
        errors_top.append(entry)
    selected = sorted(heap, key=lambda item: item[0], reverse=True)
    items = [event for _key, event in selected[offset_value : offset_value + limit_value]]
    trace = dict(EMPTY_TRACE)
    if trace_id:
        ordered_trace = sorted(trace_heap, key=lambda item: item[0])
        components: list[str] = []
        for _key, event in ordered_trace:
            if event["component"] not in components:
                components.append(event["component"])
        trace = {
            "trace_id": trace_id,
            "count": trace_count,
            "truncated": trace_count > trace_limit,
            "components": components,
            "events": [event for _key, event in ordered_trace],
        }
    return _empty_response(
        filters,
        moment,
        segments,
        ignored_files,
        health_writes,
        partial=partial,
        partial_reason=partial_reason,
        scanned_segments=scanned_segments,
        skipped_segments=skipped_segments,
        scanned_bytes=scanned_bytes,
        scanned_events=scanned_events,
        matched_events=matched_events,
        corrupt_lines=corrupt_lines,
        by_level=by_level,
        by_component=by_component,
        errors_top=errors_top,
        errors_frequent=errors_frequent,
        models=models,
        trace=trace,
        items=items,
    )


def _meter(known_count: int, total: int, known_total) -> dict:
    if known_count == 0:
        return {"status": "unknown", "known_total": None, "known_count": 0, "unknown_count": total}
    return {
        "status": "partial" if known_count < total else "known",
        "known_total": known_total,
        "known_count": known_count,
        "unknown_count": max(total - known_count, 0),
    }
