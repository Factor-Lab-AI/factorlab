"""Same-origin Studio routes, mounted only by the Studio composition root."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .diagnostics import command_fields, mount_diagnostics, received
from .errors import SixError
from .artifacts import Artifact, read_table_page


def _command_object(pairs: list[tuple[str, object]]) -> dict:
    """Reject ambiguous command fields, including repeated nested consent."""
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("INVALID_COMMAND")
    return result


# Collector protocol errors reuse existing public codes at the Studio boundary.
_COLLECTOR_CODES = {
    "INVALID_SPEC": "PRODUCTION_INPUT_INVALID",
    "INVALID_SCRIPT": "PRODUCTION_INPUT_INVALID",
    "SOURCE_CONFLICT": "REQUEST_CONFLICT",
    "SOURCE_NOT_FOUND": "NOT_FOUND",
    "SOURCE_INTEGRITY": "ARTIFACT_UNAVAILABLE",
    "COLLECTION_BUSY": "STATE_LOCKED",
    "COLLECTION_FAILED": "PRODUCTION_UNAVAILABLE",
    "INVALID_OUTPUT": "PRODUCTION_UNAVAILABLE",
    "INCOMPLETE_OUTPUT": "PRODUCTION_UNAVAILABLE",
}


def _public(exc: Exception, diagnostics, *, scope_conflict: bool = True) -> SixError:
    raw = str(exc)
    if raw == "ARTIFACT_INTEGRITY":
        return SixError(raw, "采集版本已损坏或不可读。", 422)
    code = _COLLECTOR_CODES.get(raw, raw)
    code = diagnostics.public_code(code) if diagnostics else "INVALID_REQUEST"
    conflict = (
        "CONFLICT" in code
        or code.startswith("STALE")
        or code == "AGENT_SETTINGS_STALE"
        or (scope_conflict and code == "PRODUCTION_SCOPE")
    )
    messages = {
        "AGENT_INVALID": "请核对智能体、模型和推理强度。",
        "AGENT_SETTINGS_STALE": "智能体设置已由其他页面修改，请刷新后重试。",
        "AGENT_DISABLED": "此智能体已停用，请在模型与角色中启用或选择其他配置。",
        "MODEL_CALLS_DISABLED": "宿主已禁用模型调用或当前处于演示模式。请使用离线规则、脚本或人工交接。",
        "MODEL_CONFIRMATION_REQUIRED": "本次操作尚未获准调用模型。请先核对调用范围。",
        "ASSISTANT_SCOPE": "层级、来源或版本不匹配，请从当前项目重新选择。",
        "ASSISTANT_INPUT_INVALID": "请检查需求和参数，移除路径、凭据及越权操作。",
        "ASSISTANT_UNSUPPORTED": "离线规则无法解析该需求，请从示例开始修改。",
        "ASSISTANT_INVALID_DRAFT": "草稿已失效，请重新生成后再启动。",
        "ASSISTANT_UNKNOWN": "操作结果尚未确认，请先核对操作记录和对应列表。",
        "ASSISTANT_SKILL_UNAVAILABLE": "该层 Skill 缺失或校验失败，请检查安装包。",
        "STATE_LOCKED": "状态正由其他操作使用。请稍后重新确认启动。",
        "MODEL_UNAVAILABLE": "请在模型与角色中检查配置和连接，或切换为人工交接。",
        "CHANNEL_REVISION_STALE": "通道已更新，请刷新后重新选择模型。",
        "CHANNEL_OUTPUT_PARSE_FAILED": "未能解析单个 JSON 回复。请简化需求后手动重新发送。",
        "CHANNEL_OUTPUT_SCHEMA_INVALID": "回复不符合行情配方或澄清问题格式。请明确来源和操作后手动重新发送。",
        "CALL_LIMIT": "已达到调用上限，请人工接管。",
        "NOT_FOUND": "未找到采集脚本或采集版本。",
        "ARTIFACT_UNAVAILABLE": "采集脚本或采集版本已损坏或不可读。",
        "PRODUCTION_SCOPE": "当前运行已变化，请刷新后重试。",
        "STALE_REVISION": "草稿修订已过期，请重新生成。",
        "PRODUCTION_UNKNOWN": "上次调用结果未确认，请核对记录，不要重复发送。",
        "PRODUCTION_INVALID_DRAFT": "草稿不可保存。",
        "PRODUCTION_SKILL_UNAVAILABLE": "数据生成 Skill 缺失或校验失败，请检查安装包。",
        "PRODUCTION_FILES_REQUIRED": "请补齐交易日历、成分和行情三份 CSV。",
        "PRODUCTION_INPUT_INVALID": "请核对需求、附件及日频数据格式。",
        "PRODUCTION_WINDOW": "请核对研究窗口、基准开盘价与因子所需的财报。",
        "PRODUCTION_UNSUPPORTED": "当前来源或内置规则不支持这项操作。",
        "ENDPOINT_CHANGED": "服务地址已更改，请重新确认模型配置。",
        "INVALID_REVIEW": "请明确选择通过或退回。",
        "INVALID_NOTE": "请填写交接说明，最多 500 字。",
        "PREFERENCE_INVALID": "请核对偏好设置和选择。",
        "STALE_PREFERENCE": "偏好设置已改变，请刷新后重新保存。",
        "PREFERENCE_VERSION_NOT_FOUND": "未找到该偏好版本。",
        "PREFERENCE_CONFLICT": "偏好库与当前项目或路径不匹配。",
        "PREFERENCE_CORRUPT": "偏好库校验失败，请检查项目备份。",
        "PREFERENCE_UNAVAILABLE": "偏好库不可用，请检查权限和可用空间。",
        "HYPOTHESIS_INPUT_INVALID": "请检查研究假设和参数，移除敏感信息及脚本。",
        "HYPOTHESIS_SCOPE": "研究层级、会话或项目已改变，请重新进入研究页。",
        "HYPOTHESIS_INVALID_DRAFT": "草稿或输入版本已失效，请重新生成插件。",
        "HYPOTHESIS_UNKNOWN": "设计或启动结果待核实，请先查看研究任务和操作记录。",
        "HYPOTHESIS_BUDGET_INVALID": "每次明确生成只允许一次设计调用。",
        "HYPOTHESIS_REPLY_INVALID": "模型回复无法解析，请核对假设后手动重新发送。",
        "HYPOTHESIS_SPEC_INVALID": "模型提出的算子或参数范围不符合本层规则，请修改说明。",
        "HYPOTHESIS_UNAVAILABLE": "本地插件存储暂时不可用。",
    }
    return SixError(
        code,
        messages.get(code, "请求与当前状态冲突" if conflict else "请核对任务参数和版本"),
        404 if code == "NOT_FOUND" else 409 if conflict else 422,
    )


async def _events(
    request: Request, runtime: object, cursor: int
) -> AsyncIterator[str]:
    yield "retry: 2000\n\n"
    idle = 0
    while not runtime.stopping() and not await request.is_disconnected():
        try:
            await run_in_threadpool(runtime.check_scope)
        except ValueError:
            return
        batch = await run_in_threadpool(runtime.registry.changes, cursor)
        for row in batch:
            cursor = row["seq"]
            yield f"id: {cursor}\ndata: {row['resource']}\n\n"
        if len(batch) < 100:
            await run_in_threadpool(threading.Event().wait, 0.75)
            idle = (idle + 1) % 20
            if not idle:
                yield ": keepalive\n\n"


def mount(app: FastAPI, runtime: object, dist: Path | None = None) -> None:
    """Keep prior URLs and request guards. Vue uses a hash router under /studio/."""
    app.state.studio = runtime
    diagnostics = getattr(runtime, "diagnostics", None)
    if diagnostics is not None:
        mount_diagnostics(app, diagnostics)
    if dist:
        app.mount("/studio", StaticFiles(directory=dist, html=True), name="studio")

    @app.get("/api/studio/events")
    async def events(request: Request):
        cursor = request.headers.get("last-event-id", "0")
        if not re.fullmatch("[0-9]{1,18}", cursor):
            raise SixError("INVALID_CURSOR", "事件游标无效")
        return StreamingResponse(
            _events(request, runtime, int(cursor)),
            media_type="text/event-stream",
        )

    @app.get("/api/studio/assistant")
    def conversation_scope(request: Request):
        from .app import _query

        fields = _query(request, {"layer", "source", "target"})
        try:
            return runtime.assistant.listing(**fields)
        except (ValueError, OSError) as exc:
            raise _public(exc, diagnostics) from exc

    @app.get("/api/studio/hypotheses")
    def hypotheses(request: Request):
        from .app import _query

        fields = _query(request, {"layer"})
        try:
            return runtime.hypotheses.listing(fields.get("layer", ""))
        except (ValueError, OSError) as exc:
            raise _public(exc, diagnostics) from None

    @app.get("/api/studio/preferences")
    def preferences(request: Request):
        from .app import _query

        _query(request, set())
        try:
            return runtime.registry.preferences()
        except (ValueError, OSError) as exc:
            raise _public(exc, diagnostics) from None

    @app.get("/api/studio/production")
    def daily_sources(request: Request):
        if request.query_params:
            raise SixError("INVALID_QUERY", "不接受额外查询参数。")
        try:
            return runtime.production.listing()
        except (OSError, ValueError) as exc:
            raise _public(exc, diagnostics) from exc

    @app.get("/api/studio/production/table")
    def daily_rows(request: Request):
        from .app import _page_number, _query

        fields = _query(request, {"release_sha256", "table", "page", "page_size"})
        page = _page_number(fields.get("page"), default=1, lower=1, upper=10_000_000)
        size = _page_number(fields.get("page_size"), default=15, lower=1, upper=100)
        try:
            version = runtime.production.snapshot(fields.get("release_sha256", ""))
            item = version.release
            artifact = Artifact(version.pin, "dataset", item["name"], item["version"],
                                version.prices, "", version.manifest())
            return read_table_page(artifact, fields.get("table", ""), page=page, page_size=size)
        except (OSError, ValueError) as exc:
            raise _public(exc, diagnostics, scope_conflict=False) from exc

    @app.get("/api/studio/production/sources/{pin}")
    def source_definition(pin: str, request: Request):
        if request.query_params:
            raise SixError("INVALID_QUERY", "不接受额外查询参数。")
        try:
            return runtime.production.source(pin)
        except (OSError, ValueError) as exc:
            raise _public(exc, diagnostics) from exc

    @app.get("/api/studio/production/{pin}")
    def daily_source(pin: str, request: Request):
        if request.query_params:
            raise SixError("INVALID_QUERY", "不接受额外查询参数。")
        try:
            return runtime.production.detail(pin)
        except (OSError, ValueError) as exc:
            raise _public(exc, diagnostics, scope_conflict=False) from exc

    @app.get("/api/studio/collectors")
    def collectors(request: Request):
        if request.query_params:
            raise SixError("INVALID_QUERY", "不接受额外查询参数。")
        try:
            return runtime.production.collectors()
        except (OSError, ValueError) as exc:
            raise _public(exc, diagnostics) from exc

    @app.get("/api/studio/collectors/{pin}")
    def collector_detail(pin: str, request: Request):
        if request.query_params:
            raise SixError("INVALID_QUERY", "不接受额外查询参数。")
        try:
            return runtime.production.collector(pin)
        except (OSError, ValueError) as exc:
            raise _public(exc, diagnostics) from exc

    @app.get("/api/studio/collectors/{pin}/rows")
    def collector_rows(pin: str, request: Request):
        from .app import _page_number, _query

        fields = _query(request, {"release_sha256", "page", "page_size"})
        page = _page_number(fields.get("page"), default=1, lower=1, upper=10_000_000)
        size = _page_number(fields.get("page_size"), default=50, lower=1, upper=100)
        try:
            return runtime.production.collector_rows(
                pin, page=page, page_size=size, release_sha256=fields.get("release_sha256", "")
            )
        except (OSError, ValueError) as exc:
            raise _public(exc, diagnostics) from exc

    @app.get("/api/studio/{resource}")
    def listing(resource: str, request: Request):
        if request.query_params:
            raise SixError("INVALID_QUERY", "不接受额外查询参数。", 422)
        if resource in ("jobs", "books"):
            return getattr(runtime, resource).list()
        if resource == "options":
            return runtime.public_options()
        if resource == "plans":
            return getattr(runtime, resource)
        if resource == "team":
            return runtime.team()
        if resource == "channels":
            return runtime.channels()
        if resource in ("profiles", "templates", "records", "teams"):
            return runtime.registry.list(resource)
        raise SixError("NOT_FOUND", "未知资源", 404)

    @app.get("/api/studio/{resource}/{identity}")
    def detail(resource: str, identity: str):
        if resource not in ("jobs", "books") or not re.fullmatch(
            "[a-zA-Z0-9_-]{1,128}", identity
        ):
            raise SixError("NOT_FOUND", "记录不存在", 404)
        try:
            result = getattr(runtime, resource).detail(identity)
            if resource == "jobs":
                result = runtime.model_detail(result)
            return result
        except (KeyError, ValueError) as exc:
            raise SixError("NOT_FOUND", "记录不存在", 404) from exc

    @app.put("/api/studio/preferences")
    async def preference_command(request: Request):
        return await command("preferences", request)

    @app.post("/api/studio/{resource}")
    async def command(resource: str, request: Request):
        if resource == "preferences" and request.method != "PUT":
            raise SixError("METHOD_NOT_ALLOWED", "请用 PUT 保存项目偏好。", 405)
        if request.query_params:
            raise SixError("INVALID_QUERY", "命令不接受额外查询参数。")
        raw = bytearray()
        async for block in request.stream():
            if len(raw) + len(block) > 1024 * 1024:
                raise SixError("TOO_LARGE", "请求过大", 413)
            raw.extend(block)
        try:
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=_command_object)
            if (
                not isinstance(body, dict)
                or set(body) != {"action", "command_id", "payload"}
                or not isinstance(body["payload"], dict)
                or not isinstance(body["action"], str)
                or not isinstance(body["command_id"], str)
                or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", body["command_id"])
            ):
                raise ValueError("INVALID_COMMAND")
            actor = (
                "browser-"
                + hashlib.sha256(
                    ("studio-actor:" + request.state.session.csrf_token).encode()
                ).hexdigest()[:16]
            )
            command_fields(request, resource, body)
            await run_in_threadpool(runtime.check_binding)
            if resource == "hypotheses":
                result = await run_in_threadpool(runtime.hypotheses.dispatch, actor=actor, **body)
            else:
                result = await run_in_threadpool(
                    runtime.registry.dispatch, runtime, resource, actor=actor, **body
                )
            received(request, result, diagnostics)
            return result
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise SixError("INVALID_JSON", "请求内容不是有效的 JSON。") from None
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
            raise _public(exc, diagnostics) from exc
