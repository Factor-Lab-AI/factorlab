"""Local FastAPI management UI for the six-layer FactorLab system."""
from __future__ import annotations

import hmac
import re
from collections.abc import Mapping
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from .artifacts import (
    KINDS,
    WORKSPACES,
    artifact_detail,
    artifact_summary,
    is_sha,
    load_catalog,
    read_table_page,
)
from .commands import CommandLedger, decode_command_body
from .errors import SixError
from .sessions import (
    CSRF_HEADER,
    LOCAL_OPERATOR,
    SESSION_COOKIE,
    SessionStore,
    origin_rejected,
)
from .status import normalize_status
from .trace import artifact_trace, fill_trace

STATIC = Path(__file__).parent / "static"
_ALLOWED_HOSTS = {"testserver", "127.0.0.1", "localhost", "::1"}
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'"
)
_ERROR_MESSAGES = {
    "NOT_FOUND": "请求的页面或接口不存在。",
    "METHOD_NOT_ALLOWED": "该接口不支持此请求方法。",
    "SESSION_REQUIRED": "本地会话已失效，请刷新页面后重试。",
    "ORIGIN_REJECTED": "请求来源校验失败，仅允许本机同源访问。",
    "HOST_REJECTED": "仅允许通过本机回环地址访问管理台。",
    "CSRF_REJECTED": "安全校验令牌缺失或无效，请刷新页面后重试。",
    "UNSUPPORTED_MEDIA_TYPE": "请求内容必须使用 JSON 格式。",
    "INVALID_QUERY": "请求参数无效或不受支持。",
    "INVALID_COLUMNS": "请求的列不存在或重复。",
    "ARTIFACT_NOT_FOUND": "找不到对应的已发布版本。",
    "ARTIFACT_AMBIGUOUS": "存在多个同名版本，请使用发布摘要精确选择。",
    "ARTIFACT_UNAVAILABLE": "该发布版本已损坏或不可读。",
    "TABLE_NOT_FOUND": "该版本没有所请求的公开数据表。",
    "TABLE_UNAVAILABLE": "数据表暂时无法读取。",
    "INVALID_COMMAND": "模拟命令参数无效。",
    "INVALID_JSON": "请求内容不是有效的 JSON。",
    "COMMAND_CONFLICT": "该幂等键已用于另一条命令，请刷新后重新操作。",
    "CONTROLLER_ERROR": "模拟服务暂时不可用，请稍后重试。",
    "CONTROLLER_INVALID_RESPONSE": "模拟服务返回了无法识别的回执。",
    "FILL_NOT_FOUND": "找不到指定的成交记录。",
    "TRACE_INVALID": "版本血缘信息无效，无法完成追溯。",
    "INTERNAL_ERROR": "服务器内部错误，请稍后重试。",
}
_PAGE_RE = re.compile(r"[0-9]{1,9}")


def _query(request: Request, allowed: set[str] | frozenset[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in request.query_params.multi_items():
        if key not in allowed or key in result:
            raise SixError("INVALID_QUERY", "查询参数无效、重复或不受支持。", 422)
        result[key] = value
    return result


def _page_number(value: str | None, *, default: int, lower: int, upper: int) -> int:
    if value is None:
        return default
    if not _PAGE_RE.fullmatch(value):
        raise SixError("INVALID_QUERY", "分页参数必须为正整数且在允许范围内。", 422)
    number = int(value)
    if number < lower or number > upper:
        raise SixError("INVALID_QUERY", "分页参数必须为正整数且在允许范围内。", 422)
    return number


def _parse_columns(value: str | None) -> list[str] | None:
    if value is None:
        return None
    parts = [part.strip() for part in value.split(",")]
    if any(not part for part in parts) or len(set(parts)) != len(parts):
        raise SixError("INVALID_COLUMNS", "请求的列不存在或重复。", 422)
    return parts


def _selector(params: dict[str, str]) -> dict[str, str | None]:
    return {
        "release_sha256": params.get("release_sha256"),
        "kind": params.get("kind"),
        "name": params.get("name"),
        "version": params.get("version"),
    }


def _error(code: str, message: str | None = None, status: int = 422, **detail) -> JSONResponse:
    body = {"code": code, "message": message or _ERROR_MESSAGES.get(code, "请求无法完成。")}
    for key, value in detail.items():
        if value is not None:
            body[key] = value
    response = JSONResponse(body, status_code=status)
    response.headers["X-Error-Code"] = code
    response.headers.update({
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": _CSP,
    })
    return response


def create_app(root, controller, *, releases: dict[str, str] | None = None,
               project_id: str | None = None) -> FastAPI:
    """Build the local L6 admin app for an artifact root and injected controller."""
    if not callable(getattr(controller, "status", None)) or not callable(getattr(controller, "command", None)):
        raise TypeError("controller must provide status() and command(action, payload, command_id)")

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.root = Path(root).expanduser().absolute()
    app.state.controller = controller
    cookie = SESSION_COOKIE + ("_" + project_id if project_id else "")
    app.state.sessions = SessionStore()
    app.state.ledger = CommandLedger(controller)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = (request.url.hostname or "").lower()
        if host not in _ALLOWED_HOSTS or (project_id and host == "testserver"):
            return _error("HOST_REJECTED", status=403)
        if origin_rejected(request):
            return _error("ORIGIN_REJECTED", status=403)
        path = request.url.path
        if path.startswith("/api/"):
            session = app.state.sessions.get(request.cookies.get(cookie))
            if request.method not in _SAFE_METHODS:
                if session is None:
                    return _error("SESSION_REQUIRED", status=401)
                supplied = request.headers.get("x-csrf-token", "")
                if not supplied or not hmac.compare_digest(supplied, session.csrf_token):
                    return _error("CSRF_REJECTED", status=403)
                media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if media_type != "application/json":
                    return _error("UNSUPPORTED_MEDIA_TYPE", status=415)
            elif path != "/api/session" and session is None:
                return _error("SESSION_REQUIRED", status=401)
            if project_id:
                try:
                    await run_in_threadpool(app.state.studio.check_scope)
                except ValueError:
                    return _error("PROJECT_CONFLICT", "项目已更改，请重启 Studio。", status=409)
            request.state.session = session
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": _CSP,
        })
        return response

    @app.exception_handler(SixError)
    async def six_error(request: Request, exc: SixError):
        return _error(exc.code, exc.message, status=exc.status, **exc.detail)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            return _error("NOT_FOUND", status=404)
        if exc.status_code == 405:
            return _error("METHOD_NOT_ALLOWED", status=405)
        return _error("HTTP_ERROR", "请求无法完成。", status=exc.status_code)

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        return _error("INTERNAL_ERROR", status=500)

    @app.get("/")
    def home():
        if project_id:
            return RedirectResponse("/studio/")
        return FileResponse(STATIC / "index.html")

    @app.get("/api/session")
    def bootstrap_session(request: Request):
        current = request.state.session
        set_cookie = None
        if current is None:
            token, current = app.state.sessions.create()
            set_cookie = token
        response = JSONResponse({
            "operator": LOCAL_OPERATOR,
            "csrf_token": current.csrf_token,
            "csrf_header": CSRF_HEADER,
            "polling_ms": 2000,
            "simulation": "local-only",
        })
        if set_cookie is not None:
            response.set_cookie(
                cookie,
                set_cookie,
                httponly=True,
                samesite="strict",
                path="/",
                secure=False,
            )
        return response

    @app.get("/api/workspaces")
    def workspaces(request: Request):
        _query(request, frozenset())
        catalog = load_catalog(app.state.root, releases)
        ledger = getattr(app.state, "ledger", None)
        command_count = ledger.count() if ledger is not None else 0
        views = []
        for workspace_id, title, kind in WORKSPACES:
            if kind is None:
                views.append({
                    "id": workspace_id,
                    "title": title,
                    "kind": None,
                    "count": command_count,
                    "names": [],
                    "versions": [],
                })
                continue
            items = [item for item in catalog.artifacts if item.kind == kind]
            views.append({
                "id": workspace_id,
                "title": title,
                "kind": kind,
                "count": len(items),
                "names": sorted({item.name for item in items}),
                "versions": sorted({item.version for item in items}),
            })
        return JSONResponse({
            "workspaces": views,
            "diagnostics": [dict(item) for item in catalog.diagnostics],
        })

    @app.get("/api/artifacts")
    def list_artifacts(request: Request):
        params = _query(request, frozenset({"kind", "name", "version", "release_sha256", "page", "page_size"}))
        if "kind" in params and params["kind"] not in KINDS:
            raise SixError("INVALID_QUERY", "工作区类型无效。", 422)
        for key in ("name", "version"):
            if key in params and not params[key]:
                raise SixError("INVALID_QUERY", "筛选条件不能为空。", 422)
        if "release_sha256" in params and not is_sha(params["release_sha256"]):
            raise SixError("INVALID_QUERY", "发布摘要格式无效。", 422)
        page = _page_number(params.get("page"), default=1, lower=1, upper=10_000_000)
        page_size = _page_number(params.get("page_size"), default=25, lower=1, upper=100)
        catalog = load_catalog(app.state.root, releases)
        items = catalog.list(
            kind=params.get("kind"),
            name=params.get("name"),
            version=params.get("version"),
            release_sha256=params.get("release_sha256"),
        )
        offset = (page - 1) * page_size
        return JSONResponse({
            "page": page,
            "page_size": page_size,
            "total": len(items),
            "items": [artifact_summary(item) for item in items[offset:offset + page_size]],
        })

    @app.get("/api/artifacts/detail")
    def artifact_detail_view(request: Request):
        params = _query(request, frozenset({"release_sha256", "kind", "name", "version"}))
        catalog = load_catalog(app.state.root, releases)
        artifact = catalog.resolve(**_selector(params))
        return JSONResponse({"artifact": artifact_detail(artifact)})

    @app.get("/api/artifacts/table")
    def artifact_table(request: Request):
        params = _query(request, frozenset({
            "release_sha256", "kind", "name", "version", "table", "page", "page_size", "columns",
        }))
        table_name = params.get("table")
        if not table_name:
            raise SixError("INVALID_QUERY", "请指定要查看的公开数据表。", 422)
        page = _page_number(params.get("page"), default=1, lower=1, upper=10_000_000)
        page_size = _page_number(params.get("page_size"), default=25, lower=1, upper=100)
        columns = _parse_columns(params.get("columns"))
        catalog = load_catalog(app.state.root, releases)
        artifact = catalog.resolve(**_selector(params))
        return JSONResponse(read_table_page(
            artifact, table_name, page=page, page_size=page_size, columns=columns,
        ))

    def _controller_status() -> dict:
        try:
            raw = app.state.controller.status()
        except Exception:
            raise SixError("CONTROLLER_ERROR", "模拟服务暂时不可用，请稍后重试。", 502) from None
        if not isinstance(raw, Mapping):
            raise SixError("CONTROLLER_INVALID_RESPONSE", "模拟服务返回了无法识别的状态。", 502)
        return normalize_status(raw)

    @app.get("/api/simulation/status")
    def simulation_status(request: Request):
        _query(request, frozenset())
        return JSONResponse(_controller_status())

    @app.get("/api/trace")
    def artifact_trace_view(request: Request):
        params = _query(request, frozenset({"release_sha256", "kind", "name", "version"}))
        catalog = load_catalog(app.state.root, releases)
        return JSONResponse(artifact_trace(catalog, **_selector(params)))

    @app.get("/api/trace/fill")
    def fill_trace_view(request: Request):
        params = _query(request, frozenset({"fill_id", "fill_index"}))
        if ("fill_id" in params) == ("fill_index" in params):
            raise SixError("INVALID_QUERY", "请只提供成交标识或成交序号之一。", 422)
        fill_id: str | None = None
        fill_index: int | None = None
        if "fill_id" in params:
            fill_id = params["fill_id"]
            if not fill_id or len(fill_id) > 256 or any(ord(c) < 32 or ord(c) == 127 for c in fill_id):
                raise SixError("INVALID_QUERY", "成交标识无效。", 422)
        else:
            raw_index = params["fill_index"]
            if not _PAGE_RE.fullmatch(raw_index):
                raise SixError("INVALID_QUERY", "成交序号必须为非负整数。", 422)
            fill_index = int(raw_index)
        status = _controller_status()
        catalog = load_catalog(app.state.root, releases)
        return JSONResponse(fill_trace(catalog, status, fill_id=fill_id, fill_index=fill_index))

    @app.get("/api/simulation/commands")
    def simulation_commands(request: Request):
        params = _query(request, frozenset({"page", "page_size"}))
        page = _page_number(params.get("page"), default=1, lower=1, upper=10_000_000)
        page_size = _page_number(params.get("page_size"), default=25, lower=1, upper=100)
        return JSONResponse(app.state.ledger.audit_page(page=page, page_size=page_size))

    @app.post("/api/simulation/commands")
    async def run_command(request: Request):
        raw = bytearray()
        async for block in request.stream():
            if len(raw) + len(block) > 1024 * 1024:
                raise SixError("TOO_LARGE", "请求过大", 413)
            raw.extend(block)
        if project_id:
            raise SixError("USE_BOOKS", "请使用项目模拟账户入口。", 403)
        command_id, action, payload = decode_command_body(bytes(raw))
        return JSONResponse(app.state.ledger.execute(command_id, action, payload))

    if not project_id:
        app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
