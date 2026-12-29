"""Project-local structured diagnostics logs."""

from __future__ import annotations

import json
import os
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from . import clock, limits, schema, storage

_TRACE_RE = re.compile(r"[0-9a-f]{32}")
_RUN_RE = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class _Bound:
    root: Path
    run_id: str
    trace_id: str


_CURRENT: ContextVar[_Bound | None] = ContextVar("factorlab_diagnostics_binding", default=None)


@contextmanager
def bind(root: Path, *, run_id: str = "", trace_id: str = "") -> Iterator[str]:
    try:
        if not isinstance(root, (str, os.PathLike)) or not os.fspath(root):
            raise ValueError
        root_path = Path(root)
    except (TypeError, ValueError):
        raise ValueError("LOG_BIND_INVALID") from None
    if not isinstance(run_id, str) or (run_id and not _RUN_RE.fullmatch(run_id)):
        raise ValueError("LOG_BIND_INVALID")
    if not isinstance(trace_id, str) or (trace_id and not _TRACE_RE.fullmatch(trace_id)):
        raise ValueError("LOG_BIND_INVALID")
    identifier = trace_id or uuid.uuid4().hex
    token = _CURRENT.set(_Bound(root=root_path, run_id=run_id, trace_id=identifier))
    try:
        yield identifier
    finally:
        _CURRENT.reset(token)


def current_trace_id() -> str:
    bound = _CURRENT.get()
    return bound.trace_id if bound is not None else ""


def emit(event: str, *, level: str = "INFO", code: str = "", **fields: object) -> bool:
    bound = _CURRENT.get()
    if bound is None:
        return False
    error = ""
    try:
        if (not isinstance(event, str) or event not in schema.EVENTS
                or not isinstance(level, str) or level not in schema.LEVELS):
            error = "LOG_INVALID_EVENT"
        else:
            document: dict[str, object] = {
                "v": 1,
                "ts": schema.format_ms(clock.now()),
                "trace_id": bound.trace_id,
                "run_id": bound.run_id,
                "component": event.split(".", 1)[0],
                "event": event,
                "level": level,
                "code": schema.clean_code(code),
            }
            cleaned = schema.clean_fields(fields)
            for key in schema.OPTIONAL_KEYS:
                if key in cleaned:
                    document[key] = cleaned[key]
            try:
                line = json.dumps(document, ensure_ascii=False, allow_nan=False,
                                  separators=(",", ":")).encode("utf-8") + b"\n"
            except (TypeError, ValueError, UnicodeEncodeError):
                error = "LOG_INVALID_EVENT"
            else:
                if len(line) > limits.MAX_LINE_BYTES:
                    error = "LOG_TOO_LARGE"
                else:
                    error = storage.append_line(bound.root, line)
    except Exception:
        error = "LOG_WRITE_FAILED"
    if not error:
        return True
    try:
        storage.record_failure(bound.root, error)
    except Exception:
        pass
    return False


from .reader import query as query  # noqa: E402
from . import cli as cli  # noqa: E402

__all__ = ["bind", "current_trace_id", "emit", "sweep", "query", "cli"]


def sweep(root: Path) -> dict:
    return storage.sweep(root)
