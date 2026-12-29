"""FL Studio team defaults, connection checks and local persistence."""

from __future__ import annotations

import contextlib
import fcntl
import http.client
import json
import os
import ssl
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from factorlab.jobs import bridge
from factorlab.jobs.team_roles import default_roles, normalize_roles

_PROBE_TIMEOUT_S = 10.0
_MAX_RESPONSE_BYTES = 256 * 1024
_STATE_FILE = "team.json"
_LOCK_FILE = "team.json.lock"
_STATE_VERSION = 1
_REGISTRY_LOCK = threading.Lock()
_MUTEXES: dict[str, threading.RLock] = {}


class _ProbeError(Exception):
    """Internal probe failure carrying only a public reason code."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _mutex_for(key: str) -> threading.RLock:
    with _REGISTRY_LOCK:
        lock = _MUTEXES.get(key)
        if lock is None:
            lock = threading.RLock()
            _MUTEXES[key] = lock
        return lock


def _ready(ready: bool, reason: str) -> dict[str, Any]:
    return {"ready": ready, "reason": reason}


def check(profile: dict, *, probe: bool = False) -> dict[str, Any]:
    """Check profile configuration; optionally probe GET /models with a local-safe request."""
    if not isinstance(profile, dict):
        return _ready(False, "PROFILE_INVALID")
    if profile.get("mode") == "manual":
        try:
            bridge._clean_label(profile.get("id"), "profile id")
            bridge._clean_label(profile.get("name"), "profile name")
        except ValueError:
            return _ready(False, "PROFILE_INVALID")
        return _ready(True, "MANUAL")
    try:
        provider, _model = bridge._validate_profile(profile)
    except ValueError:
        return _ready(False, "PROFILE_INVALID")

    env_prefix = f"FACTORLAB_{provider}"
    if not os.environ.get(f"{env_prefix}_BASE_URL"):
        return _ready(False, "ENDPOINT_MISSING")
    try:
        endpoint = bridge._resolve_endpoint(provider)
    except ValueError:
        return _ready(False, "ENDPOINT_INVALID")
    if provider != "LOCAL" and not os.environ.get(f"{env_prefix}_API_KEY"):
        return _ready(False, "CREDENTIALS_MISSING")
    try:
        api_key = bridge._resolve_api_key(provider)
    except ValueError:
        return _ready(False, "CREDENTIALS_INVALID")
    if not probe:
        return _ready(True, "CONFIGURED")

    scheme, host, port, completion_path = endpoint
    models_path = completion_path.removesuffix("/chat/completions") + "/models"
    headers = {"Accept": "application/json"}
    if api_key is not None:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        raw = _fetch_models(scheme, host, port, models_path, headers)
        model_ids = _model_ids(raw)
    except _ProbeError as exc:
        return _ready(False, exc.reason)
    if profile["model"] in model_ids:
        return _ready(True, "MODEL_AVAILABLE")
    return _ready(False, "MODEL_UNAVAILABLE")


def _fetch_models(
    scheme: str,
    host: str,
    port: int,
    path: str,
    headers: dict[str, str],
) -> bytes:
    if scheme == "https":
        conn = http.client.HTTPSConnection(
            host,
            port,
            timeout=_PROBE_TIMEOUT_S,
            context=ssl.create_default_context(),
        )
    else:
        conn = http.client.HTTPConnection(host, port, timeout=_PROBE_TIMEOUT_S)
    try:
        try:
            conn.request("GET", path, headers=headers)
            response = conn.getresponse()
            status = response.status
            if 300 <= status < 400:
                raise _ProbeError("REDIRECT_BLOCKED")
            if not 200 <= status < 300:
                raise _ProbeError("HTTP_ERROR")
            data = response.read(_MAX_RESPONSE_BYTES + 1)
        except _ProbeError:
            raise
        except TimeoutError:
            raise _ProbeError("TIMEOUT") from None
        except Exception:
            raise _ProbeError("CONNECTION_FAILED") from None
    finally:
        try:
            conn.close()
        except Exception:
            pass
    if not isinstance(data, (bytes, bytearray)):
        raise _ProbeError("INVALID_RESPONSE")
    if len(data) > _MAX_RESPONSE_BYTES:
        raise _ProbeError("RESPONSE_TOO_LARGE")
    return bytes(data)


def _model_ids(raw: bytes) -> list[str]:
    try:
        data = bridge._strict_json(raw)
    except (ValueError, TypeError, RecursionError):
        raise _ProbeError("INVALID_RESPONSE") from None
    if not isinstance(data, dict):
        raise _ProbeError("INVALID_RESPONSE")
    entries = data.get("data")
    if not isinstance(entries, list):
        raise _ProbeError("INVALID_RESPONSE")
    ids = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise _ProbeError("INVALID_RESPONSE")
        model_id = entry.get("id")
        if not isinstance(model_id, str):
            raise _ProbeError("INVALID_RESPONSE")
        ids.append(model_id)
    return ids


def _valid_command_id(command_id: object) -> bool:
    return (
        isinstance(command_id, str)
        and bool(command_id.strip())
        and len(command_id) <= 200
        and not any(ord(ch) < 32 or ord(ch) == 127 for ch in command_id)
    )


def _state_dir(state: Path) -> Path:
    path = Path(state)
    if path.exists() and not path.is_dir():
        raise ValueError("TEAM_STATE_INVALID")
    return path


def _empty_state() -> dict[str, Any]:
    return {"roles": default_roles(), "receipts": {}}


def _validate_state(data: object) -> dict[str, Any]:
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data["version"] != _STATE_VERSION
    ):
        raise ValueError("TEAM_STATE_INVALID")
    try:
        roles = normalize_roles(data.get("roles"))
    except ValueError:
        raise ValueError("TEAM_STATE_INVALID") from None
    raw_receipts = data.get("receipts")
    if not isinstance(raw_receipts, dict):
        raise ValueError("TEAM_STATE_INVALID")
    receipts: dict[str, dict[str, str]] = {}
    for command_id, entry in raw_receipts.items():
        if (
            not _valid_command_id(command_id)
            or not isinstance(entry, dict)
            or set(entry) != {"roles"}
        ):
            raise ValueError("TEAM_STATE_INVALID")
        try:
            receipts[command_id] = normalize_roles(entry["roles"])
        except ValueError:
            raise ValueError("TEAM_STATE_INVALID") from None
    return {"roles": roles, "receipts": receipts}


def _read_state(state: Path) -> dict[str, Any] | None:
    path = _state_dir(state)
    file_path = path / _STATE_FILE
    if not file_path.exists():
        return None
    if not file_path.is_file():
        raise ValueError("TEAM_STATE_INVALID")
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("TEAM_STATE_INVALID") from None
    return _validate_state(raw)


def _write_state(path: Path, state: dict[str, Any]) -> None:
    payload = {
        "version": _STATE_VERSION,
        "roles": state["roles"],
        "receipts": {
            command_id: {"roles": roles}
            for command_id, roles in sorted(state["receipts"].items())
        },
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
    try:
        fd, temp_name = tempfile.mkstemp(prefix=".team.", suffix=".tmp", dir=path)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path / _STATE_FILE)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(temp_name)
            raise
    except OSError:
        raise ValueError("TEAM_STATE_INVALID") from None


@contextlib.contextmanager
def _state_lock(path: Path) -> Iterator[None]:
    with open(path / _LOCK_FILE, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def load(state: Path) -> dict[str, str]:
    """Return saved role defaults or an all-script default without creating files."""
    from .preferences import bound_team_load

    bound = bound_team_load(Path(state))
    if bound is not None:
        return dict(bound)
    stored = _read_state(state)
    if stored is None:
        return default_roles()
    return dict(stored["roles"])


def save(state: Path, roles: dict, command_id: str) -> dict[str, Any]:
    """Persist roles once per command id; replay returns the original receipt."""
    if not _valid_command_id(command_id):
        raise ValueError("INVALID_COMMAND_ID")
    canonical = normalize_roles(roles)
    from .preferences import bound_team_save

    bound = bound_team_save(Path(state), canonical, command_id)
    if bound is not None:
        return bound
    path = _state_dir(state)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise ValueError("TEAM_STATE_INVALID") from None
    mutex = _mutex_for(str(path.resolve()))
    with mutex, _state_lock(path):
        stored = _read_state(path)
        if stored is None:
            stored = _empty_state()
        receipt = stored["receipts"].get(command_id)
        if receipt is not None:
            if receipt != canonical:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return {"ok": True, "roles": dict(receipt)}
        stored["roles"] = canonical
        stored["receipts"][command_id] = dict(canonical)
        _write_state(path, stored)
        return {"ok": True, "roles": dict(canonical)}
