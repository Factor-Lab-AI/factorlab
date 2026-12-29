"""Validated, idempotent local simulation commands and their in-memory audit."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from .errors import SixError
from .sessions import LOCAL_OPERATOR

ACTIONS = ("start", "pause", "resume", "stop")
START_REQUIRED = (
    "strategy", "initial_cash", "symbols", "start", "end_excl", "frequency", "benchmark",
)
START_ALLOWED = frozenset(START_REQUIRED) | {
    "account", "expected_revision", "fee_bps", "slippage_bps", "currency",
}
CONTROL_ALLOWED = frozenset({"account", "expected_revision"})
_COMMAND_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_SEGMENT_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")
_FREQUENCY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,31}")
_CURRENCY_RE = re.compile(r"[A-Za-z0-9_.-]{1,16}")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MAX_BODY_BYTES = 1_048_576


def _invalid(message: str) -> SixError:
    return SixError("INVALID_COMMAND", message, 422)


def _printable(value: Any, *, max_length: int, allow_space: bool = True) -> bool:
    if not isinstance(value, str) or not value or len(value) > max_length:
        return False
    if not value.strip():
        return False
    for char in value:
        code = ord(char)
        if code < 32 or code == 127:
            return False
        if not allow_space and char.isspace():
            return False
    return True


def _validate_command_id(value: Any) -> None:
    if not isinstance(value, str) or not _COMMAND_ID_RE.fullmatch(value):
        raise _invalid("幂等键格式无效。")


def _validate_strategy(value: Any) -> None:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise _invalid("策略库路径无效。")
    if value.startswith("/") or value.endswith("/") or "\\" in value or "\x00" in value:
        raise _invalid("策略库路径必须是安全的相对路径。")
    segments = value.split("/")
    if len(segments) > 16:
        raise _invalid("策略库路径层级过深。")
    for segment in segments:
        if segment in {"", ".", ".."} or not _SEGMENT_RE.fullmatch(segment):
            raise _invalid("策略库路径必须是安全的相对路径。")


def _parse_instant(value: Any) -> datetime:
    if not isinstance(value, str) or not value or len(value) > 40:
        raise _invalid("起止时间格式无效。")
    if _DATE_RE.fullmatch(value):
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise _invalid("起止时间格式无效。") from exc
        return datetime(parsed.year, parsed.month, parsed.day, tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _invalid("起止时间格式无效。") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _invalid("时间戳必须带有明确时区。")
    return parsed.astimezone(timezone.utc)


def _validate_number(value: Any, *, minimum: float, strict: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _invalid("数值参数无效。")
    if value < minimum or (strict and value == minimum):
        raise _invalid("数值参数超出允许范围。")


def _validate_common(key: str, value: Any) -> None:
    if key == "account":
        if not _printable(value, max_length=128, allow_space=False):
            raise _invalid("账户标识无效。")
    elif key == "expected_revision":
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise _invalid("期望修订号必须为非负整数。")


def validate_command(command_id: Any, action: Any, payload: Any) -> None:
    _validate_command_id(command_id)
    if not isinstance(action, str) or action not in ACTIONS:
        raise _invalid("只允许启动、暂停、恢复和停止本地模拟。")
    if not isinstance(payload, dict):
        raise _invalid("命令参数必须是 JSON 对象。")
    if action != "start":
        keys = set(payload)
        if keys - CONTROL_ALLOWED:
            raise _invalid("命令参数包含不支持的字段。")
        for key in keys:
            _validate_common(key, payload[key])
        return
    keys = set(payload)
    missing = [key for key in START_REQUIRED if key not in payload]
    if missing:
        raise _invalid("启动参数缺少必填字段。")
    if keys - START_ALLOWED:
        raise _invalid("启动参数包含不支持的字段。")
    _validate_strategy(payload["strategy"])
    _validate_number(payload["initial_cash"], minimum=0, strict=True)
    symbols = payload["symbols"]
    if not isinstance(symbols, list) or not symbols:
        raise _invalid("证券列表必须为非空字符串数组。")
    seen: set[str] = set()
    for item in symbols:
        if not _printable(item, max_length=64, allow_space=False):
            raise _invalid("证券列表包含无效代码。")
        if item in seen:
            raise _invalid("证券列表不能包含重复代码。")
        seen.add(item)
    start = _parse_instant(payload["start"])
    end_excl = _parse_instant(payload["end_excl"])
    if start >= end_excl:
        raise _invalid("结束时间必须严格晚于开始时间。")
    frequency = payload["frequency"]
    if not isinstance(frequency, str) or not _FREQUENCY_RE.fullmatch(frequency):
        raise _invalid("数据频率格式无效。")
    if not _printable(payload["benchmark"], max_length=128):
        raise _invalid("基准标识无效。")
    for key in ("fee_bps", "slippage_bps"):
        if key in payload:
            _validate_number(payload[key], minimum=0)
    if "currency" in payload:
        if not isinstance(payload["currency"], str) or not _CURRENCY_RE.fullmatch(payload["currency"]):
            raise _invalid("币种代码无效。")
    for key in ("account", "expected_revision"):
        if key in payload:
            _validate_common(key, payload[key])


def command_digest(action: str, payload: dict[str, Any]) -> str:
    raw = json.dumps(
        {"action": action, "payload": payload},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def decode_command_body(raw: bytes) -> tuple[str, str, dict[str, Any]]:
    if len(raw) > _MAX_BODY_BYTES:
        raise SixError("INVALID_COMMAND", "命令请求内容过大。", 413)
    def reject_constant(token: str):
        raise ValueError(token)
    try:
        decoded = json.loads(raw.decode("utf-8"), parse_constant=reject_constant)
    except (UnicodeDecodeError, ValueError):
        raise SixError("INVALID_JSON", "请求内容不是有效的 JSON。", 400) from None
    if not isinstance(decoded, dict) or set(decoded) != {"command_id", "action", "payload"}:
        raise _invalid("命令请求必须包含且仅包含 command_id、action 与 payload。")
    return decoded["command_id"], decoded["action"], decoded["payload"]


@dataclass(frozen=True, slots=True)
class _CommandRecord:
    action: str
    request_sha256: str
    response: dict[str, Any]


class CommandLedger:
    """Thread-safe idempotency ledger plus a public audit trail."""

    def __init__(self, controller) -> None:
        self._controller = controller
        self._lock = threading.Lock()
        self._records: dict[str, _CommandRecord] = {}
        self._audit: list[dict[str, Any]] = []
        self._seq = 0

    def count(self) -> int:
        with self._lock:
            return len(self._audit)

    def _now(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def _append_audit(
        self,
        command_id: str,
        action: str,
        digest: str,
        status: str,
        task_id: str | None,
        error_code: str | None,
    ) -> None:
        self._seq += 1
        self._audit.append({
            "seq": self._seq,
            "command_id": command_id,
            "action": action,
            "operator": LOCAL_OPERATOR,
            "status": status,
            "at": self._now(),
            "request_sha256": digest,
            "task_id": task_id,
            "error_code": error_code,
        })

    def execute(self, command_id: Any, action: Any, payload: Any) -> dict[str, Any]:
        validate_command(command_id, action, payload)
        digest = command_digest(action, payload)
        with self._lock:
            existing = self._records.get(command_id)
            if existing is not None:
                if existing.action != action or existing.request_sha256 != digest:
                    raise SixError(
                        "COMMAND_CONFLICT",
                        "该幂等键已用于另一条命令，请刷新后重新操作。",
                        409,
                    )
                return {**copy.deepcopy(existing.response), "replayed": True}
            try:
                result = self._controller.command(action, copy.deepcopy(payload), command_id)
            except Exception:
                self._append_audit(
                    command_id, action, digest, "failed", None, "CONTROLLER_ERROR"
                )
                raise SixError(
                    "CONTROLLER_ERROR", "模拟服务暂时不可用，请稍后重试。", 502
                ) from None
            if not isinstance(result, dict):
                self._append_audit(
                    command_id, action, digest, "failed", None, "CONTROLLER_INVALID_RESPONSE"
                )
                raise SixError(
                    "CONTROLLER_INVALID_RESPONSE", "模拟服务返回了无法识别的回执。", 502
                )
            try:
                receipt = json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False))
            except (TypeError, ValueError):
                self._append_audit(
                    command_id, action, digest, "failed", None, "CONTROLLER_INVALID_RESPONSE"
                )
                raise SixError(
                    "CONTROLLER_INVALID_RESPONSE", "模拟服务返回了无法识别的回执。", 502
                ) from None
            if not isinstance(receipt, dict):
                self._append_audit(
                    command_id, action, digest, "failed", None, "CONTROLLER_INVALID_RESPONSE"
                )
                raise SixError(
                    "CONTROLLER_INVALID_RESPONSE", "模拟服务返回了无法识别的回执。", 502
                )
            ok = receipt.get("ok", True)
            if not isinstance(ok, bool):
                self._append_audit(
                    command_id, action, digest, "failed", None, "CONTROLLER_INVALID_RESPONSE"
                )
                raise SixError(
                    "CONTROLLER_INVALID_RESPONSE", "模拟服务返回了无法识别的回执。", 502
                )
            error_raw = receipt.get("error")
            error_code = error_raw if isinstance(error_raw, str) else None
            task_id = receipt.get("task_id") if isinstance(receipt.get("task_id"), str) else None
            if task_id is None and isinstance(receipt.get("task"), str):
                task_id = receipt["task"]
            status = "accepted" if ok is True else "rejected"
            self._append_audit(command_id, action, digest, status, task_id, error_code)
            response = {
                "command_id": command_id,
                "action": action,
                "replayed": False,
                "receipt": receipt,
            }
            self._records[command_id] = _CommandRecord(
                action=action,
                request_sha256=digest,
                response=copy.deepcopy(response),
            )
            return response

    def audit_page(self, *, page: int, page_size: int) -> dict[str, Any]:
        with self._lock:
            total = len(self._audit)
            newest = list(reversed(self._audit))
            offset = (page - 1) * page_size
            items = copy.deepcopy(newest[offset:offset + page_size])
        return {"page": page, "page_size": page_size, "total": total, "items": items}
