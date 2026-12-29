"""In-memory local session and same-origin helpers for L6."""
from __future__ import annotations

import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from urllib.parse import urlsplit

SESSION_COOKIE = "fl6_session"
CSRF_HEADER = "X-CSRF-Token"
LOCAL_OPERATOR = "local"
_ALLOWED_SITES = {"same-origin", "none"}


@dataclass(frozen=True, slots=True)
class LocalSession:
    csrf_token: str = field(repr=False)


class SessionStore:
    """Bounded in-memory sessions; restarting the local process invalidates them."""

    def __init__(self, *, max_sessions: int = 256) -> None:
        if max_sessions < 1:
            raise ValueError("max_sessions must be positive")
        self._max_sessions = max_sessions
        self._lock = threading.Lock()
        self._sessions: OrderedDict[str, LocalSession] = OrderedDict()

    def create(self) -> tuple[str, LocalSession]:
        token = secrets.token_urlsafe(32)
        session = LocalSession(csrf_token=secrets.token_urlsafe(32))
        with self._lock:
            self._sessions[token] = session
            self._sessions.move_to_end(token)
            while len(self._sessions) > self._max_sessions:
                self._sessions.popitem(last=False)
        return token, session

    def get(self, token: str | None) -> LocalSession | None:
        if not isinstance(token, str) or not token:
            return None
        with self._lock:
            session = self._sessions.get(token)
            if session is not None:
                self._sessions.move_to_end(token)
            return session


def request_origin(request) -> tuple[str, str]:
    return (request.url.scheme.lower(), request.url.netloc.lower())


def _parse_origin(value: str) -> tuple[str, str] | None:
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"}:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.path not in {"", "/"} or parts.query or parts.fragment:
        return None
    if not parts.netloc:
        return None
    return (parts.scheme.lower(), parts.netloc.lower())


def _parse_referer(value: str) -> tuple[str, str] | None:
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return None
    return (parts.scheme.lower(), parts.netloc.lower())


def origin_rejected(request) -> bool:
    """Reject cross-site evidence on API requests (Origin/Referer/Sec-Fetch-Site)."""
    if not request.url.path.startswith("/api/"):
        return False
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site and fetch_site.strip().lower() not in _ALLOWED_SITES:
        return True
    expected = request_origin(request)
    origin = request.headers.get("origin")
    if origin is not None:
        return _parse_origin(origin) != expected
    referer = request.headers.get("referer")
    if referer is not None:
        return _parse_referer(referer) != expected
    return False
