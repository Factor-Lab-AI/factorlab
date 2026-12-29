"""Same-origin project diagnostics. Browser data is treated as untrusted input."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections import deque

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool

from .errors import SixError

PATH = "/api/studio/diagnostics"
_FILTERS = {"level", "component", "code", "trace_id", "since", "limit", "offset", "layer", "status"}
_RESOURCES = frozenset(
    """
    agents assistant books channels hypotheses jobs models options plans preferences
    production profiles records team teams templates
""".split()
)
_ACTIONS = frozenset(
    """
    start stop pause resume retry reply cancel generate confirm save save_source
    enable default defaults check probe test restore chat
""".split()
)
_PAGES = frozenset(
    "workbench data produce research compose books settings records help other".split()
)
_EVENTS = {
    "browser.page": {"": "INFO"},
    "browser.action": {"": "INFO"},
    "browser.network": {"UI_NETWORK_FAILED": "WARN", "UI_RESPONSE_INVALID": "ERROR"},
    "browser.error": {
        "UI_RENDER_FAILED": "ERROR",
        "UI_SCRIPT_FAILED": "ERROR",
        "UI_RESOURCE_FAILED": "ERROR",
        "UI_UNHANDLED_REJECTION": "ERROR",
        "UI_ROUTE_FAILED": "ERROR",
    },
    "browser.stream": {"UI_STREAM_DISCONNECTED": "WARN", "UI_STREAM_RECONNECTED": "INFO"},
}


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


def _route(request: Request) -> str:
    # The router's path template never contains actual IDs or query string values.
    template = getattr(request.scope.get("route"), "path", "")
    if template.startswith("/api/"):
        resource = request.path_params.get("resource", "")
        if resource in _RESOURCES:
            return template.replace("{resource}", resource)
        return template
    return "/studio" if request.url.path.startswith("/studio") else "/unknown"


def command_fields(request: Request, resource: str, body: dict) -> None:
    fields = {
        "resource": resource if resource in _RESOURCES else "unknown",
        "action": body["action"] if body["action"] in _ACTIONS else "unknown",
        "command_ref": _hash(body["command_id"]),
    }
    layer = body["payload"].get("layer")
    if layer in ("L1", "L2", "L3", "L4", "L5"):
        fields["layer"] = layer
    request.state.command_fields = fields


def received(request: Request, reply: dict, diagnostics) -> None:
    if reply.get("ready") is False or reply.get("ok") is False:
        request.state.failure = diagnostics.public_code(
            reply.get("reason") or reply.get("error"), "COMMAND_REJECTED"
        )
    elif reply.get("status") in ("ready", "source_ready", "clarify", "cancelled"):
        request.state.command_fields["status"] = reply["status"]
    obj = (
        reply.get("run_id") or reply.get("account_id") or reply.get("id") or reply.get("source_id")
    )
    if isinstance(obj, str) and obj:
        request.state.command_fields["object_ref"] = _hash(obj)


def _record(diagnostics, request: Request, status: int, start: float, error: str) -> None:
    args = dict(
        http_status=status,
        duration_ms=int((diagnostics.now() - start) * 1000),
        status="failed" if error else "success",
        level="ERROR" if error else "INFO",
        code=error,
    )
    fields = getattr(request.state, "command_fields", None)
    if fields:
        diagnostics.emit("api.command", **(args | fields))
    path = _route(request)
    if path == "/api/studio/events":
        diagnostics.emit("api.stream", **args)
    else:
        diagnostics.emit("api.request", method=request.method, route=path, **args)


def _event(obj: object) -> dict:
    if (
        not isinstance(obj, dict)
        or set(obj) - {"event", "page", "code", "trace_id", "duration_ms"}
        or not all(type(obj.get(k, "")) is str for k in ("event", "page", "code", "trace_id"))
    ):
        raise ValueError
    event, page = obj.get("event"), obj.get("page")
    code = obj.get("code", "")
    level = _EVENTS.get(event, {}).get(code)
    tid = obj.get("trace_id", "")
    ms = obj.get("duration_ms", 0)
    if (
        page not in _PAGES
        or not level
        or type(ms) is not int
        or not 0 <= ms <= 86_400_000
        or (tid and not re.fullmatch("[0-9a-f]{32}", tid))
    ):
        raise ValueError
    return dict(event=event, page=page, level=level, code=code, trace_id=tid, duration_ms=ms)


def _accept(diagnostics, items: list[dict]) -> int:
    accepted = 0
    for entry in items:
        trace_id = entry.pop("trace_id")
        with diagnostics.bind(trace_id):
            if diagnostics.emit(**entry):
                accepted += 1
    return accepted


def mount_diagnostics(app: FastAPI, diagnostics) -> None:
    """Install outside the session guard to trace denials and unexpected errors too."""
    from .app import _error, _query
    from .studio import _command_object

    recent: deque[float] = deque()

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        return _error("INVALID_REQUEST")

    @app.middleware("http")
    async def observe(request: Request, call_next):
        start = diagnostics.now()
        trace = secrets.token_hex(16)
        with diagnostics.bind(trace):
            try:
                response = await call_next(request)
            except Exception:
                # No raw exception or stack reaches the browser or Uvicorn's console.
                response = _error("INTERNAL_ERROR", status=500)
            response.headers["X-Trace-Id"] = trace
            code = getattr(request.state, "failure", "") or response.headers.get("X-Error-Code", "")
            if response.status_code >= 400 and not code:
                code = "HTTP_ERROR"
            if code:
                response.headers["X-Error-Code"] = code
            if request.url.path not in (PATH, PATH + "/events") and request.url.path.startswith(
                "/api/"
            ):
                await run_in_threadpool(
                    _record, diagnostics, request, response.status_code, start, code
                )
            return response

    @app.get(PATH)
    def report(request: Request):
        filters = _query(request, _FILTERS)
        try:
            return diagnostics.query(**filters)
        except ValueError as exc:
            code = diagnostics.public_code(str(exc), "LOG_UNAVAILABLE")
            status = {"LOG_FILTER_INVALID": 422, "LOG_PATH_UNSAFE": 409}.get(code, 503)
            raise SixError(code, "无法查询项目日志，请核对筛选条件与日志目录。", status) from None

    @app.put(PATH + "/events")
    async def ingest(request: Request):
        _query(request, set())
        raw = bytearray()
        async for block in request.stream():
            if len(raw) + len(block) > 16_384:
                raise SixError("TOO_LARGE", "诊断批次过大。", 413)
            raw.extend(block)
        try:
            body = json.loads(raw.decode(), object_pairs_hook=_command_object)
            if (
                not isinstance(body, dict)
                or set(body) != {"events"}
                or not isinstance(body["events"], list)
                or not 1 <= len(body["events"]) <= 20
            ):
                raise ValueError
            items = [_event(item) for item in body["events"]]
        except (ValueError, TypeError, RecursionError):
            raise SixError("LOG_EVENT_INVALID", "页面事件格式无效。") from None
        # Mutate the small window only on the app event loop, with no intervening await.
        now = diagnostics.now()
        while recent and recent[0] <= now - 60:
            recent.popleft()
        if len(recent) + len(items) > 180:
            raise SixError("LOG_RATE_LIMITED", "页面事件过于频繁。", 429)
        recent.extend([now] * len(items))
        accepted = await run_in_threadpool(_accept, diagnostics, items)
        return {"ok": True, "accepted": accepted}
