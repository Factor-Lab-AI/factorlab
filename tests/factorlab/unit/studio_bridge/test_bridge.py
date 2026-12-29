"""Unit tests for the app-independent structured model handoff bridge."""

from __future__ import annotations

import json

import pytest

from factorlab.jobs import bridge

SECRET = "sk-SECRET-bridge-987"
RAW_SENTINEL = "RAW_DATA_SENTINEL_42"
PRIVATE_PATH = "/Users/mark/private/alpha_dataset.csv"


def _profile(**overrides):
    profile = {
        "id": "profile-1",
        "name": "Local research model",
        "model": "qwen2.5-7b",
        "mode": "compatible",
        "provider": "LOCAL",
    }
    profile.update(overrides)
    return profile


def _handoff(**overrides):
    handoff = {
        "handoff_id": "ho_001",
        "context": {
            "summary": "Tune the factor lookback on daily data.",
            "iteration": 2,
        },
        "allowed_params": {
            "lookback": {"type": "int", "min": 5, "max": 60},
            "weighting": {"type": "str", "enum": ["equal", "inverse_vol"]},
            "shrink": {"type": "float", "min": 0.0, "max": 1.0},
            "enabled": {"type": "bool"},
        },
    }
    handoff.update(overrides)
    return handoff


def _config(**overrides):
    config = {
        "layer": "L2",
        "dataset": "sp500_daily",
        "params": {
            "lookback": 20,
            "weighting": "equal",
            "shrink": 0.5,
            "enabled": True,
            "ignored_private": RAW_SENTINEL,
        },
        "seed": 7,
    }
    config.update(overrides)
    return config


LOCAL_KEY = "local-key-abc"


@pytest.fixture
def local_env(monkeypatch):
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("FACTORLAB_LOCAL_API_KEY", LOCAL_KEY)
    return monkeypatch


def _completion(content: str) -> bytes:
    return json.dumps(
        {
            "id": "cmpl-1",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": content},
                }
            ],
        }
    ).encode("utf-8")


def _install_transport(monkeypatch, content=None, raw=None, raises=None):
    calls = []

    def fake_post(scheme, host, port, path, headers, body, timeout):
        calls.append(
            {
                "scheme": scheme,
                "host": host,
                "port": port,
                "path": path,
                "headers": dict(headers),
                "body": body,
                "timeout": timeout,
            }
        )
        if raises is not None:
            raise raises
        if raw is not None:
            return raw
        return _completion(content)

    monkeypatch.setattr(bridge, "_post_json", fake_post)
    return calls


def _install_fake_http(monkeypatch, *, status=200, body=b"{}", request_error=None):
    created = []

    class FakeResponse:
        def __init__(self, status_code, payload):
            self.status = status_code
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

    def make_class(scheme):
        class FakeConnection:
            def __init__(self, host, port, timeout=None, context=None):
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
                return FakeResponse(status, body)

            def close(self):
                self.closed = True

        return FakeConnection

    monkeypatch.setattr(bridge.http.client, "HTTPConnection", make_class("http"))
    monkeypatch.setattr(bridge.http.client, "HTTPSConnection", make_class("https"))
    return created


# ---------------------------------------------------------------------------
# Happy path and request shaping
# ---------------------------------------------------------------------------


def test_local_request_builds_sanitized_request_and_returns_proposal(
    local_env, monkeypatch
):
    calls = _install_transport(
        monkeypatch,
        content='{"lookback": 30, "weighting": "inverse_vol", "shrink": 0.25, "enabled": false}',
    )

    result = bridge.request_proposal(_profile(), _handoff(), _config())

    assert result == {
        "lookback": 30,
        "weighting": "inverse_vol",
        "shrink": 0.25,
        "enabled": False,
    }
    assert len(calls) == 1
    call = calls[0]
    assert call["scheme"] == "http"
    assert call["host"] == "127.0.0.1"
    assert call["port"] == 11434
    assert call["path"] == "/v1/chat/completions"
    assert call["timeout"] == 30.0
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["headers"]["Accept"] == "application/json"
    assert call["headers"]["Authorization"] == f"Bearer {LOCAL_KEY}"

    body = json.loads(call["body"].decode("utf-8"))
    assert set(body) == {
        "model",
        "messages",
        "temperature",
        "max_tokens",
        "response_format",
        "stream",
    }
    assert body["model"] == "qwen2.5-7b"
    assert body["temperature"] == 0
    assert body["stream"] is False
    assert body["response_format"] == {"type": "json_object"}
    for banned in ("tools", "functions", "tool_choice"):
        assert banned not in body

    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert "JSON" in body["messages"][0]["content"]
    user_text = body["messages"][1]["content"]
    user = json.loads(user_text)
    assert user == {
        "allowed_params": {
            "lookback": {"type": "int", "min": 5, "max": 60},
            "weighting": {"type": "str", "enum": ["equal", "inverse_vol"]},
            "shrink": {"type": "float", "min": 0.0, "max": 1.0},
            "enabled": {"type": "bool"},
        },
        "current_params": {
            "lookback": 20,
            "weighting": "equal",
            "shrink": 0.5,
            "enabled": True,
        },
        "dataset": "sp500_daily",
        "iteration": 2,
        "layer": "L2",
        "seed": 7,
        "summary": "Tune the factor lookback on daily data.",
    }
    assert RAW_SENTINEL not in user_text
    assert RAW_SENTINEL not in call["body"].decode("utf-8")
    assert "ignored_private" not in user_text
    assert "profile-1" not in user_text
    assert "ho_001" not in user_text
    assert LOCAL_KEY not in body["messages"][1]["content"]


def test_remote_https_provider_requires_key_and_uses_port_443(monkeypatch):
    monkeypatch.setenv("FACTORLAB_OPENAI_BASE_URL", "https://api.example.test/v1/")
    monkeypatch.setenv("FACTORLAB_OPENAI_API_KEY", SECRET)
    calls = _install_transport(monkeypatch, content='{"lookback": 10}')

    result = bridge.request_proposal(
        _profile(provider="OPENAI", model="gpt-4o-mini"), _handoff(), _config()
    )

    assert result == {"lookback": 10}
    call = calls[0]
    assert call["scheme"] == "https"
    assert call["host"] == "api.example.test"
    assert call["port"] == 443
    assert call["path"] == "/v1/chat/completions"
    assert call["headers"]["Authorization"] == f"Bearer {SECRET}"
    assert SECRET not in call["body"].decode("utf-8")


def test_local_provider_without_api_key_sends_no_authorization(monkeypatch):
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://localhost:8080/v1")
    monkeypatch.delenv("FACTORLAB_LOCAL_API_KEY", raising=False)
    calls = _install_transport(monkeypatch, content='{"enabled": true}')

    assert bridge.request_proposal(_profile(), _handoff(), _config()) == {
        "enabled": True
    }
    assert "Authorization" not in calls[0]["headers"]
    assert calls[0]["host"] == "localhost"
    assert calls[0]["port"] == 8080


def test_https_localhost_and_ipv6_loopback_are_accepted(monkeypatch):
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "https://[::1]:9443/proxy/v1")
    monkeypatch.setenv("FACTORLAB_LOCAL_API_KEY", "k")
    calls = _install_transport(monkeypatch, content='{"lookback": 11}')

    assert bridge.request_proposal(_profile(), _handoff(), _config()) == {
        "lookback": 11
    }
    assert calls[0]["scheme"] == "https"
    assert calls[0]["host"] == "::1"
    assert calls[0]["port"] == 9443
    assert calls[0]["path"] == "/proxy/v1/chat/completions"


def test_http_loopback_ip_and_localhost_variants_are_accepted(monkeypatch):
    for url, host, port in (
        ("http://127.0.0.2:9000/v1", "127.0.0.2", 9000),
        ("http://localhost:11434/openai/v1", "localhost", 11434),
    ):
        monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", url)
        calls = _install_transport(monkeypatch, content='{"lookback": 12}')
        assert bridge.request_proposal(_profile(), _handoff(), _config()) == {
            "lookback": 12
        }
        assert calls[0]["host"] == host
        assert calls[0]["port"] == port


def test_list_and_shorthand_allowed_params_and_config_fallback(local_env, monkeypatch):
    calls = _install_transport(monkeypatch, content='{"lookback": 33, "shrink": 2}')
    handoff = _handoff()
    handoff.pop("allowed_params")
    handoff["context"] = {}
    config = _config(
        params={"lookback": 20, "shrink": 0.5, "other": 1},
        allowed_params=["lookback", "shrink"],
    )

    assert bridge.request_proposal(_profile(), handoff, config) == {
        "lookback": 33,
        "shrink": 2.0,
    }
    user = json.loads(calls[0]["body"].decode("utf-8"))["messages"][1]["content"]
    user = json.loads(user)
    assert user["allowed_params"] == {
        "lookback": {"type": "int"},
        "shrink": {"type": "float"},
    }
    assert user["current_params"] == {"lookback": 20, "shrink": 0.5}
    assert user["iteration"] == 0
    assert "summary" not in user
    assert "history" not in user

    calls = _install_transport(monkeypatch, content='{"top_n": 8}')
    handoff = _handoff(allowed_params={"top_n": "int"})
    config = _config(params={"top_n": 5})
    assert bridge.request_proposal(_profile(), handoff, config) == {"top_n": 8}
    user = json.loads(calls[0]["body"].decode("utf-8"))["messages"][1]["content"]
    assert json.loads(user)["allowed_params"] == {"top_n": {"type": "int"}}


def test_context_summary_and_history_are_projected_and_iteration_prefers_config(
    local_env, monkeypatch
):
    calls = _install_transport(monkeypatch, content='{"lookback": 15}')
    handoff = _handoff(
        context={
            "summary": "Refine lookback after two rounds.",
            "history": ["round 0: lookback=10", "round 1: lookback=20"],
            "iteration": 2,
        }
    )
    config = _config(iteration=4)

    bridge.request_proposal(_profile(), handoff, config)
    user = json.loads(
        json.loads(calls[0]["body"].decode("utf-8"))["messages"][1]["content"]
    )
    assert user["iteration"] == 4
    assert user["summary"] == "Refine lookback after two rounds."
    assert user["history"] == ["round 0: lookback=10", "round 1: lookback=20"]


def test_context_raw_fields_and_unsafe_current_values_are_never_sent(
    local_env, monkeypatch
):
    calls = _install_transport(monkeypatch, content='{"lookback": 25}')
    handoff = _handoff(
        context={
            "summary": "Generic parameter tuning summary.",
            "raw_rows": [["AAPL", 1.23]],
            "private_path": PRIVATE_PATH,
        },
        allowed_params={
            "lookback": {"type": "int", "min": 5, "max": 60},
            "tag": {"type": "str"},
            "note": {"type": "str"},
        },
        debug={"raw": RAW_SENTINEL},
    )
    config = _config(
        params={
            "lookback": 20,
            "tag": PRIVATE_PATH,
            "note": "line1\nline2",
            "api_key": SECRET,
            "rows": [RAW_SENTINEL],
        },
        data_path=PRIVATE_PATH,
        raw_data=[RAW_SENTINEL],
    )

    assert bridge.request_proposal(_profile(name=RAW_SENTINEL), handoff, config) == {
        "lookback": 25
    }
    body_text = calls[0]["body"].decode("utf-8")
    user = json.loads(json.loads(body_text)["messages"][1]["content"])
    assert user["current_params"] == {"lookback": 20}
    assert user["allowed_params"] == {
        "lookback": {"type": "int", "min": 5, "max": 60},
        "tag": {"type": "str"},
        "note": {"type": "str"},
    }
    for leaked in (
        RAW_SENTINEL,
        PRIVATE_PATH,
        SECRET,
        "raw_rows",
        "api_key",
        "data_path",
        "line1",
    ):
        assert leaked not in body_text


def test_custom_timeout_and_local_empty_key_behaviour(local_env, monkeypatch):
    local_env.setenv("FACTORLAB_LOCAL_API_KEY", "")
    calls = _install_transport(monkeypatch, content='{"lookback": 9}')

    bridge.request_proposal(_profile(), _handoff(), _config(timeout_s=5))
    assert calls[0]["timeout"] == 5.0
    assert "Authorization" not in calls[0]["headers"]


# ---------------------------------------------------------------------------
# Profile and endpoint validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value", ["", "  ", 5, None, "bad\nname", "x" * 129, " sentinel "]
)
def test_profile_rejects_invalid_id_or_name(local_env, monkeypatch, value):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(id=value), _handoff(), _config())
    assert "sentinel" not in str(excinfo.value)
    with pytest.raises(ValueError):
        bridge.request_proposal(_profile(name=value), _handoff(), _config())


@pytest.mark.parametrize(
    "overrides",
    [
        {"mode": "proxy"},
        {"mode": None},
        {"mode": ""},
        {"provider": "openai"},
        {"provider": "LOCAL;rm -rf"},
        {"provider": "../LOCAL"},
        {"provider": ""},
        {"provider": "A" * 33},
        {"model": "bad model"},
        {"model": "bad\nmodel"},
        {"model": ""},
        {"model": "a" * 129},
        {"model": "x..y"},
        {"model": "../escape"},
    ],
)
def test_profile_rejects_invalid_mode_provider_model(local_env, monkeypatch, overrides):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError):
        bridge.request_proposal(_profile(**overrides), _handoff(), _config())


@pytest.mark.parametrize("missing", ["id", "name", "model", "mode", "provider"])
def test_profile_rejects_missing_fields(local_env, monkeypatch, missing):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    profile = _profile()
    profile.pop(missing)
    with pytest.raises(ValueError):
        bridge.request_proposal(profile, _handoff(), _config())


@pytest.mark.parametrize(
    "base_url",
    [
        "http://api.example.test/v1",
        "http://localhost.evil.test/v1",
        "http://127.0.0.1.evil.test/v1",
        "ftp://127.0.0.1/v1",
        "https://user:pass@api.example.test/v1",
        "https://api.example.test/v1?x=1",
        "https://api.example.test/v1#frag",
        "https://api.example.test",
        "https://api.example.test/v2",
        "https://api.example.test/v1/chat",
        "https://api.example.test/../v1",
        "https://api.example.test/a//v1",
        "https:///v1",
        " https://api.example.test/v1",
        "https://api.example.test:99999/v1",
        "",
    ],
)
def test_endpoint_url_policy_rejects_unsafe_or_malformed_urls(monkeypatch, base_url):
    monkeypatch.setenv("FACTORLAB_OPENAI_BASE_URL", base_url)
    monkeypatch.setenv("FACTORLAB_OPENAI_API_KEY", SECRET)
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(provider="OPENAI"), _handoff(), _config())
    message = str(excinfo.value)
    for leaked in ("api.example.test", "evil", "pass", SECRET, base_url):
        if leaked:
            assert leaked not in message


def test_missing_endpoint_configuration_is_sanitized(monkeypatch):
    monkeypatch.delenv("FACTORLAB_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("FACTORLAB_LOCAL_BASE_URL", raising=False)
    monkeypatch.delenv("FACTORLAB_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("FACTORLAB_LOCAL_API_KEY", raising=False)
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError):
        bridge.request_proposal(_profile(), _handoff(), _config())
    with pytest.raises(ValueError):
        bridge.request_proposal(_profile(provider="OPENAI"), _handoff(), _config())


def test_remote_provider_requires_api_key_and_rejects_unsafe_keys(monkeypatch):
    monkeypatch.setenv("FACTORLAB_OPENAI_BASE_URL", "https://api.example.test/v1")
    monkeypatch.delenv("FACTORLAB_OPENAI_API_KEY", raising=False)
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(provider="OPENAI"), _handoff(), _config())
    assert "FACTORLAB" not in str(excinfo.value)

    for bad_key in (
        "",
        "   ",
        "pad " + SECRET,
        SECRET + "\nX-Injected: 1",
        "k" * 5000,
        "bad\x7fkey",
    ):
        monkeypatch.setenv("FACTORLAB_OPENAI_API_KEY", bad_key)
        with pytest.raises(ValueError) as excinfo:
            bridge.request_proposal(_profile(provider="OPENAI"), _handoff(), _config())
        if bad_key.strip():
            assert bad_key.strip() not in str(excinfo.value)


def test_non_dict_arguments_are_rejected(local_env, monkeypatch):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError):
        bridge.request_proposal([], _handoff(), _config())
    with pytest.raises(ValueError):
        bridge.request_proposal(_profile(), "handoff", _config())
    with pytest.raises(ValueError):
        bridge.request_proposal(_profile(), _handoff(), None)


# ---------------------------------------------------------------------------
# Handoff and config validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_id",
    ["", 5, None, "../escape", "a/b", "x" * 129, "bad id", "a..b", "ho\n1"],
)
def test_handoff_id_is_validated(local_env, monkeypatch, bad_id):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(), _handoff(handoff_id=bad_id), _config())
    if isinstance(bad_id, str) and bad_id:
        assert bad_id not in str(excinfo.value)
    with pytest.raises(ValueError):
        bridge.request_proposal(_profile(), {"context": {}}, _config())


@pytest.mark.parametrize(
    "context",
    [
        [],
        "summary",
        5,
        {"summary": 5},
        {"summary": ""},
        {"summary": "x" * 501},
        {"summary": "see /Users/mark/private/data.csv"},
        {"summary": "read file:///etc/passwd"},
        {"summary": "open ~/secret/notes.txt"},
        {"summary": "open C:\\Users\\mark\\data.csv"},
        {"summary": "path ../private/file"},
        {"summary": "bad\nsummary"},
        {"history": "not-a-list"},
        {"history": ["ok", 5]},
        {"history": ["x" * 201]},
        {"history": ["ok", "/Users/mark/private/x"]},
        {"history": ["h"] * 21},
        {"history": [""]},
        {"iteration": -1},
        {"iteration": True},
        {"iteration": 1.5},
        {"iteration": 1_000_001},
    ],
)
def test_handoff_context_is_validated(local_env, monkeypatch, context):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(), _handoff(context=context), _config())
    assert "/Users/mark" not in str(excinfo.value)
    assert "secret" not in str(excinfo.value).lower()


def test_handoff_context_may_be_absent_or_none(local_env, monkeypatch):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    handoff = _handoff()
    handoff.pop("context")
    assert bridge.request_proposal(_profile(), handoff, _config()) == {"lookback": 10}
    assert bridge.request_proposal(_profile(), _handoff(context=None), _config()) == {
        "lookback": 10
    }


@pytest.mark.parametrize(
    "allowed",
    [
        None,
        {},
        [],
        "lookback",
        ["lookback", "lookback"],
        ["lookback", "missing"],
        ["Bad-Name"],
        ["a" * 49],
        {"Bad-Name": {"type": "int"}},
        {"__private": {"type": "int"}},
        {"lookback": {}},
        {"lookback": {"type": "number"}},
        {"lookback": {"type": "int", "bogus": 1}},
        {"lookback": {"type": "int", "min": "5"}},
        {"lookback": {"type": "int", "min": True}},
        {"lookback": {"type": "float", "min": float("nan")}},
        {"lookback": {"type": "int", "min": 10, "max": 5}},
        {"enabled": {"type": "bool", "min": 0, "max": 1}},
        {"lookback": {"type": "int", "enum": []}},
        {"lookback": {"type": "int", "enum": ["x"]}},
        {"lookback": {"type": "int", "enum": [True]}},
        {"shrink": {"type": "float", "enum": ["x"]}},
        {"enabled": {"type": "bool", "enum": [1]}},
        {"weighting": {"type": "str", "enum": [1]}},
        {"weighting": {"type": "str", "enum": ["/Users/mark/private/x"]}},
        {"weighting": {"type": "str", "enum": ["bad`code"]}},
        {"lookback": 5},
        {"lookback": None},
        {"tag": {"type": "str", "enum": ["x"] * 65}},
        {f"p{i}": {"type": "int"} for i in range(65)},
    ],
)
def test_allowed_params_schema_is_validated(local_env, monkeypatch, allowed):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    handoff = _handoff(allowed_params=allowed)
    config = _config(
        params={"lookback": 20, "shrink": 0.5, "enabled": True, "tag": "x"}
    )
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(), handoff, config)
    assert "/Users/mark" not in str(excinfo.value)


def test_allowed_params_required_when_missing_everywhere(local_env, monkeypatch):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    handoff = _handoff()
    handoff.pop("allowed_params")
    with pytest.raises(ValueError):
        bridge.request_proposal(_profile(), handoff, _config())


@pytest.mark.parametrize(
    "config_overrides",
    [
        {"layer": ""},
        {"layer": "../L2"},
        {"layer": "L2/x"},
        {"layer": "2layer"},
        {"layer": "x" * 65},
        {"layer": 2},
        {"dataset": ""},
        {"dataset": "sp500/daily"},
        {"dataset": "sp500..x"},
        {"dataset": PRIVATE_PATH},
        {"dataset": "~sp500"},
        {"dataset": 5},
        {"params": []},
        {"params": None},
        {"seed": True},
        {"seed": 1.0},
        {"seed": "7"},
        {"seed": 2**63},
        {"iteration": -1},
        {"iteration": True},
        {"iteration": 1.5},
        {"timeout_s": 0},
        {"timeout_s": 0.5},
        {"timeout_s": 121},
        {"timeout_s": True},
        {"timeout_s": "30"},
    ],
)
def test_config_is_validated(local_env, monkeypatch, config_overrides):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(), _handoff(), _config(**config_overrides))
    assert "/Users/mark" not in str(excinfo.value)


@pytest.mark.parametrize("missing", ["layer", "dataset", "params", "seed"])
def test_config_requires_core_fields(local_env, monkeypatch, missing):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    config = _config()
    config.pop(missing)
    with pytest.raises(ValueError):
        bridge.request_proposal(_profile(), _handoff(), config)


def test_config_iteration_and_handoff_iteration_are_both_validated(
    local_env, monkeypatch
):
    _install_transport(monkeypatch, content='{"lookback": 10}')
    with pytest.raises(ValueError):
        bridge.request_proposal(
            _profile(),
            _handoff(context={"iteration": -1}),
            _config(iteration=1),
        )


# ---------------------------------------------------------------------------
# Response validation, tool rejection and sanitized errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [
        "",
        "   ",
        "not json " + RAW_SENTINEL,
        '```json\n{"lookback": 30}\n```',
        '{"lookback": 30} trailing',
        "[]",
        "null",
        "{}",
        '{"lookback": 30, "lookback": 31}',
        '{"lookback": 30, "evil": 1}',
        '{"lookback": 30, "evil": "' + RAW_SENTINEL + '"}',
        '{"shrink": NaN}',
        '{"shrink": Infinity}',
        '{"lookback": 999}',
        '{"lookback": 30.0}',
        '{"lookback": true}',
        '{"enabled": 1}',
        '{"weighting": "momentum"}',
        '{"weighting": "/Users/mark/private"}',
        '{"lookback": 30, "__proto__": {}}',
    ],
)
def test_invalid_model_proposals_are_rejected_without_leaking_content(
    local_env, monkeypatch, content
):
    _install_transport(monkeypatch, content=content)
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(), _handoff(), _config())
    message = str(excinfo.value)
    assert RAW_SENTINEL not in message
    assert "/Users/mark" not in message
    if content.strip():
        assert content not in message


@pytest.mark.parametrize(
    "raw",
    [
        b"not json " + RAW_SENTINEL.encode("utf-8"),
        b"[]",
        b"{}",
        b'{"choices": []}',
        b'{"choices": ["x"]}',
        b'{"choices": [{"message": null}]}',
        b'{"choices": [{"message": {"content": null}}]}',
        b'{"choices": [{"message": {"content": "{\\"lookback\\": 30}", "tool_calls": [{"id": "t1"}]}, "finish_reason": "stop"}]}',
        b'{"choices": [{"message": {"content": "{\\"lookback\\": 30}", "function_call": {"name": "x"}}, "finish_reason": "stop"}]}',
        b'{"choices": [{"message": {"content": "{\\"lookback\\": 30}", "tool_calls": []}, "finish_reason": "tool_calls"}]}',
        b'{"choices": [{"message": {"content": "{\\"lookback\\": 30, \\"lookback\\": 30}"}, "finish_reason": "stop"}], "choices": []}',
        b"x" * (bridge._MAX_RESPONSE_BYTES + 1),
    ],
)
def test_invalid_model_response_envelopes_are_rejected(local_env, monkeypatch, raw):
    _install_transport(monkeypatch, raw=raw)
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(), _handoff(), _config())
    message = str(excinfo.value)
    assert RAW_SENTINEL not in message
    assert "lookback" not in message


def test_empty_tool_calls_list_and_extra_response_fields_are_tolerated(
    local_env, monkeypatch
):
    raw = json.dumps(
        {
            "id": "x",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": '{"lookback": 44}',
                        "tool_calls": [],
                    },
                }
            ],
        }
    ).encode("utf-8")
    _install_transport(monkeypatch, raw=raw)
    assert bridge.request_proposal(_profile(), _handoff(), _config()) == {
        "lookback": 44
    }


def test_transport_errors_are_wrapped_and_sanitized(local_env, monkeypatch):
    _install_transport(
        monkeypatch, raises=RuntimeError(f"boom {SECRET} {PRIVATE_PATH}")
    )
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(), _handoff(), _config())
    message = str(excinfo.value)
    assert SECRET not in message
    assert PRIVATE_PATH not in message
    assert "boom" not in message

    _install_transport(
        monkeypatch, raises=ValueError("bridge: model endpoint returned an error")
    )
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(), _handoff(), _config())
    assert str(excinfo.value) == "bridge: model endpoint returned an error"

    _install_transport(monkeypatch, raises=ValueError(f"leaky {SECRET}"))
    with pytest.raises(ValueError) as excinfo:
        bridge.request_proposal(_profile(), _handoff(), _config())
    assert SECRET not in str(excinfo.value)


# ---------------------------------------------------------------------------
# Underlying HTTP transport policy (no real network)
# ---------------------------------------------------------------------------


def test_post_json_https_uses_tls_context_and_closes_connection(monkeypatch):
    created = _install_fake_http(
        monkeypatch,
        status=200,
        body=_completion('{"lookback": 21}'),
    )
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {SECRET}"}

    raw = bridge._post_json(
        "https",
        "api.example.test",
        443,
        "/v1/chat/completions",
        headers,
        b'{"model":"m"}',
        7.5,
    )

    assert raw == _completion('{"lookback": 21}')
    assert len(created) == 1
    conn = created[0]
    assert conn.scheme == "https"
    assert conn.host == "api.example.test"
    assert conn.port == 443
    assert conn.timeout == 7.5
    assert conn.context is not None
    assert conn.requests == [
        ("POST", "/v1/chat/completions", b'{"model":"m"}', headers)
    ]
    assert conn.closed is True


def test_post_json_http_uses_plain_connection(monkeypatch):
    created = _install_fake_http(monkeypatch, status=200, body=b'{"ok": true}')
    raw = bridge._post_json(
        "http", "127.0.0.1", 11434, "/v1/chat/completions", {}, b"{}", 3.0
    )
    assert raw == b'{"ok": true}'
    conn = created[0]
    assert conn.scheme == "http"
    assert conn.host == "127.0.0.1"
    assert conn.port == 11434
    assert conn.context is None
    assert conn.closed is True


@pytest.mark.parametrize("status", [301, 302, 307, 308, 400, 401, 429, 500, 503])
def test_post_json_rejects_redirects_and_non_success_status(monkeypatch, status):
    created = _install_fake_http(monkeypatch, status=status, body=b"")
    with pytest.raises(ValueError) as excinfo:
        bridge._post_json(
            "https", "api.example.test", 443, "/v1/chat/completions", {}, b"{}", 5.0
        )
    message = str(excinfo.value)
    assert "api.example.test" not in message
    assert len(created) == 1
    assert len(created[0].requests) == 1
    assert created[0].closed is True


def test_post_json_rejects_oversized_response(monkeypatch):
    created = _install_fake_http(
        monkeypatch, status=200, body=b"x" * (bridge._MAX_RESPONSE_BYTES + 1)
    )
    with pytest.raises(ValueError):
        bridge._post_json(
            "https", "api.example.test", 443, "/v1/chat/completions", {}, b"{}", 5.0
        )
    assert created[0].closed is True


def test_post_json_network_failures_are_sanitized(monkeypatch):
    created = _install_fake_http(
        monkeypatch,
        status=200,
        body=b"{}",
        request_error=OSError(f"failed connecting to api.example.test with {SECRET}"),
    )
    with pytest.raises(ValueError) as excinfo:
        bridge._post_json(
            "https",
            "api.example.test",
            443,
            "/v1/chat/completions",
            {"Authorization": f"Bearer {SECRET}"},
            b"{}",
            5.0,
        )
    message = str(excinfo.value)
    assert "api.example.test" not in message
    assert SECRET not in message
    assert "failed connecting" not in message
    assert created[0].closed is True


def test_post_json_rejects_non_bytes_response_body(monkeypatch):
    _install_fake_http(monkeypatch, status=200, body="text-not-bytes")
    with pytest.raises(ValueError):
        bridge._post_json(
            "https", "api.example.test", 443, "/v1/chat/completions", {}, b"{}", 5.0
        )


def test_profile_cannot_override_endpoint_or_key_fields(local_env, monkeypatch):
    calls = _install_transport(monkeypatch, content='{"lookback": 14}')
    profile = _profile(
        base_url="http://evil.example.test/v1",
        baseUrl="http://evil.example.test/v1",
        api_key=SECRET,
        apiKey=SECRET,
        url="https://evil.example.test/v1",
    )
    assert bridge.request_proposal(profile, _handoff(), _config()) == {"lookback": 14}
    call = calls[0]
    assert call["host"] == "127.0.0.1"
    assert call["port"] == 11434
    assert call["headers"]["Authorization"] == f"Bearer {LOCAL_KEY}"
    body_text = call["body"].decode("utf-8")
    assert "evil.example.test" not in body_text
    assert SECRET not in body_text
