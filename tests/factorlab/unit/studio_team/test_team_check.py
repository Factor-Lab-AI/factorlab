"""Unit tests for team profile connection checks using local doubles only."""

from __future__ import annotations

import http.client
import json

import pytest

from factorlab.jobs import team

SECRET = "sk-team-SECRET-4242"
BASE_URL = "https://api.example.test/v1"


def _profile(**overrides):
    profile = {
        "id": "profile-1",
        "name": "Team model",
        "model": "qwen2.5-7b",
        "mode": "compatible",
        "provider": "EXAMPLE",
    }
    profile.update(overrides)
    return profile


@pytest.fixture
def example_env(monkeypatch):
    monkeypatch.setenv("FACTORLAB_EXAMPLE_BASE_URL", BASE_URL)
    monkeypatch.setenv("FACTORLAB_EXAMPLE_API_KEY", SECRET)
    return monkeypatch


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload
        self._offset = 0

    def read(self, amount=-1):
        if amount is None or amount < 0:
            data = self._payload[self._offset :]
            self._offset = len(self._payload)
            return data
        data = self._payload[self._offset : self._offset + amount]
        self._offset += len(data)
        return data


def _install_http(
    monkeypatch,
    *,
    status=200,
    body=b'{"object":"list","data":[{"id":"qwen2.5-7b"}]}',
    request_error=None,
    response_error=None,
    close_error=None,
):
    created = []

    def make(scheme):
        class FakeConnection:
            def __init__(self, host, port=None, timeout=None, context=None):
                self.scheme = scheme
                self.host = host
                self.port = port
                self.timeout = timeout
                self.context = context
                self.requests = []
                self.closed = False
                created.append(self)

            def request(self, method, path, body=None, headers=None):
                if request_error is not None:
                    raise request_error
                self.requests.append((method, path, body, dict(headers or {})))

            def getresponse(self):
                if response_error is not None:
                    raise response_error
                return FakeResponse(status, body)

            def close(self):
                self.closed = True
                if close_error is not None:
                    raise close_error

        return FakeConnection

    monkeypatch.setattr(http.client, "HTTPConnection", make("http"))
    monkeypatch.setattr(http.client, "HTTPSConnection", make("https"))
    return created


def test_manual_profile_ready_without_service_or_network(monkeypatch):
    created = _install_http(monkeypatch)
    for probe in (False, True):
        assert team.check(_profile(mode="manual"), probe=probe) == {
            "ready": True,
            "reason": "MANUAL",
        }
    assert created == []


@pytest.mark.parametrize(
    "profile",
    [
        None,
        [],
        "profile",
        {},
        _profile(id=""),
        _profile(name=""),
        _profile(mode="other"),
        _profile(provider="lower"),
        _profile(model="bad model"),
        _profile(model="../escape"),
        _profile(mode="manual", id=" bad"),
        _profile(mode="manual", name="bad\nname"),
    ],
)
def test_invalid_profile_returns_profile_invalid(profile, monkeypatch):
    created = _install_http(monkeypatch)
    assert team.check(profile) == {"ready": False, "reason": "PROFILE_INVALID"}
    assert team.check(profile, probe=True) == {
        "ready": False,
        "reason": "PROFILE_INVALID",
    }
    assert created == []


def test_config_only_checks_environment_without_network(example_env):
    created = _install_http(example_env)
    assert team.check(_profile()) == {"ready": True, "reason": "CONFIGURED"}
    assert team.check(_profile(), probe=False) == {
        "ready": True,
        "reason": "CONFIGURED",
    }
    assert created == []


def test_config_only_is_distinct_from_actual_probe(example_env):
    _install_http(example_env)
    assert team.check(_profile()) == {"ready": True, "reason": "CONFIGURED"}
    assert team.check(_profile(), probe=True) == {
        "ready": True,
        "reason": "MODEL_AVAILABLE",
    }


@pytest.mark.parametrize(
    "base_url",
    [
        "http://api.example.test/v1",
        "https://api.example.test/v2",
        "https://api.example.test/v1?x=1",
        "ftp://api.example.test/v1",
        "not a url",
    ],
)
def test_config_only_invalid_endpoint(example_env, base_url):
    example_env.setenv("FACTORLAB_EXAMPLE_BASE_URL", base_url)
    created = _install_http(example_env)
    assert team.check(_profile()) == {"ready": False, "reason": "ENDPOINT_INVALID"}
    assert created == []


def test_missing_endpoint_and_credentials_are_reported_before_probe(example_env):
    example_env.delenv("FACTORLAB_EXAMPLE_BASE_URL")
    created = _install_http(example_env)
    assert team.check(_profile()) == {"ready": False, "reason": "ENDPOINT_MISSING"}
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "ENDPOINT_MISSING",
    }
    example_env.setenv("FACTORLAB_EXAMPLE_BASE_URL", BASE_URL)
    example_env.delenv("FACTORLAB_EXAMPLE_API_KEY")
    assert team.check(_profile()) == {
        "ready": False,
        "reason": "CREDENTIALS_MISSING",
    }
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "CREDENTIALS_MISSING",
    }
    assert created == []


@pytest.mark.parametrize("key", ["bad key", "line\nbreak", "x" * 4097])
def test_config_only_invalid_credentials(example_env, key):
    example_env.setenv("FACTORLAB_EXAMPLE_API_KEY", key)
    created = _install_http(example_env)
    assert team.check(_profile()) == {
        "ready": False,
        "reason": "CREDENTIALS_INVALID",
    }
    assert created == []


def test_local_profile_allows_missing_key_but_validates_present_key(monkeypatch):
    monkeypatch.delenv("FACTORLAB_LOCAL_API_KEY", raising=False)
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:11434/v1")
    created = _install_http(monkeypatch)
    local = _profile(provider="LOCAL", model="local-model")
    assert team.check(local) == {"ready": True, "reason": "CONFIGURED"}
    assert created == []
    monkeypatch.setenv("FACTORLAB_LOCAL_API_KEY", "bad key")
    assert team.check(local) == {"ready": False, "reason": "CREDENTIALS_INVALID"}


def test_probe_gets_models_with_bounded_timeout_and_no_user_input(example_env):
    created = _install_http(example_env)
    result = team.check(_profile(), probe=True)
    assert result == {"ready": True, "reason": "MODEL_AVAILABLE"}
    assert set(result) == {"ready", "reason"}
    serialized = json.dumps(result)
    assert SECRET not in serialized
    assert "api.example.test" not in serialized
    assert len(created) == 1
    conn = created[0]
    assert conn.scheme == "https"
    assert conn.host == "api.example.test"
    assert conn.port == 443
    assert conn.timeout == 10.0
    assert conn.closed is True
    assert conn.requests == [
        (
            "GET",
            "/v1/models",
            None,
            {"Accept": "application/json", "Authorization": f"Bearer {SECRET}"},
        )
    ]


def test_probe_local_omits_authorization_and_sends_no_body(monkeypatch):
    monkeypatch.delenv("FACTORLAB_LOCAL_API_KEY", raising=False)
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:11434/v1")
    created = _install_http(monkeypatch, body=b'{"data":[{"id":"local-model"}]}')
    local = _profile(provider="LOCAL", model="local-model")
    assert team.check(local, probe=True) == {
        "ready": True,
        "reason": "MODEL_AVAILABLE",
    }
    assert len(created) == 1
    conn = created[0]
    assert conn.scheme == "http"
    assert (conn.host, conn.port) == ("127.0.0.1", 11434)
    assert conn.timeout == 10.0
    assert conn.closed is True
    assert conn.requests == [
        ("GET", "/v1/models", None, {"Accept": "application/json"})
    ]


def test_probe_reports_model_unavailable(example_env):
    _install_http(example_env, body=b'{"data":[{"id":"other-model"}]}')
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "MODEL_UNAVAILABLE",
    }


def test_probe_empty_model_list_is_unavailable(example_env):
    _install_http(example_env, body=b'{"data":[]}')
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "MODEL_UNAVAILABLE",
    }


def test_probe_rejects_redirect_without_following(example_env):
    created = _install_http(example_env, status=302, body=b"")
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "REDIRECT_BLOCKED",
    }
    assert len(created) == 1
    assert len(created[0].requests) == 1
    assert created[0].closed is True


@pytest.mark.parametrize("status", [400, 401, 404, 500])
def test_probe_reports_http_error_without_leaking(example_env, status):
    _install_http(example_env, status=status, body=SECRET.encode())
    result = team.check(_profile(), probe=True)
    assert result == {"ready": False, "reason": "HTTP_ERROR"}
    assert SECRET not in json.dumps(result)


def test_probe_timeout(example_env):
    created = _install_http(example_env, request_error=TimeoutError("slow"))
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "TIMEOUT",
    }
    assert len(created) == 1
    assert created[0].closed is True


def test_probe_connection_failure_hides_detail(example_env):
    created = _install_http(
        example_env, request_error=OSError(f"{SECRET} at {BASE_URL}")
    )
    result = team.check(_profile(), probe=True)
    assert result == {"ready": False, "reason": "CONNECTION_FAILED"}
    assert SECRET not in json.dumps(result)
    assert len(created) == 1
    assert created[0].closed is True


def test_probe_response_stage_timeout_and_failure(example_env):
    _install_http(example_env, response_error=TimeoutError("slow"))
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "TIMEOUT",
    }
    _install_http(example_env, response_error=RuntimeError("boom"))
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "CONNECTION_FAILED",
    }


@pytest.mark.parametrize(
    "body",
    [
        b"{",
        b"\xff\xfe",
        b"[]",
        b'{"object":"list"}',
        b'{"data":"qwen2.5-7b"}',
        b'{"data":[{"id":7}]}',
        b'{"data":["qwen2.5-7b"]}',
        b'{"data":[{"name":"wire"}]}',
        b'{"data":[{"id":"qwen2.5-7b"}],"data":[]}',
        b'{"data":[{"id":"qwen2.5-7b"}],"other":NaN}',
    ],
)
def test_probe_invalid_response(example_env, body):
    _install_http(example_env, body=body)
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "INVALID_RESPONSE",
    }


def test_probe_response_too_large(example_env):
    _install_http(example_env, body=b"x" * 300_000)
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "RESPONSE_TOO_LARGE",
    }


def test_probe_non_bytes_response_and_close_failure(example_env):
    _install_http(
        example_env,
        body="qwen2.5-7b",
        close_error=RuntimeError("close failed"),
    )
    assert team.check(_profile(), probe=True) == {
        "ready": False,
        "reason": "INVALID_RESPONSE",
    }
