"""Unit tests for pure Studio 2.1 call log rules."""

from __future__ import annotations

import math
from datetime import date, datetime, timezone, tzinfo

from factorlab.jobs.call_log_rules import (
    ERROR_FALLBACK,
    PROFILE_MODES,
    ROLE_KEYS,
    ROLE_LEGACY,
    elapsed_ms,
    parse_actor,
    parse_call_id,
    parse_command_id,
    parse_previous_id,
    parse_profile,
    parse_run,
    parse_run_id,
    sanitize_error,
    valid_cost,
)


class _Str(str):
    pass


def test_sanitize_error_keeps_empty_and_safe_codes():
    assert sanitize_error("") == ""
    for code in ("A1", "E_", "MODEL_ERROR", "TOKEN_LIMIT_EXCEEDED", "A" + "B" * 80):
        assert sanitize_error(code) == code


def test_sanitize_error_redacts_unsafe_text():
    unsafe = (
        None,
        0,
        123,
        True,
        "A",
        "a",
        "model_error",
        "Model_Error",
        " MODEL_ERROR",
        "MODEL_ERROR ",
        "MODEL ERROR",
        "ERR:HTTP",
        "E-PATH",
        "/tmp/secret.py",
        "secret-token-123",
        "sk-live-abcdef",
        "E\tX",
        "E\nX",
        "E\x00X",
        "E\x7fX",
        "E" + "A" * 81,
        "错误",
        _Str(""),
        _Str("MODEL_ERROR"),
    )
    for value in unsafe:
        assert sanitize_error(value) == ERROR_FALLBACK
    assert "secret-token-123" not in sanitize_error("secret-token-123")
    assert "/tmp" not in sanitize_error("/tmp/secret.py")


def _error_code(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc)
    return None


def test_valid_cost_handles_edges():
    assert valid_cost(None) is None
    assert valid_cost(0) == 0.0
    assert type(valid_cost(0)) is float
    assert valid_cost(0.0) == 0.0
    assert valid_cost(-0.0) == 0.0
    assert math.copysign(1.0, valid_cost(-0.0)) == 1.0
    assert math.copysign(1.0, valid_cost(-0)) == 1.0
    assert valid_cost(7) == 7.0
    assert type(valid_cost(7)) is float
    assert valid_cost(1.25) == 1.25
    assert valid_cost(1e-9) == 1e-9
    assert valid_cost(1e308) == 1e308
    assert valid_cost(10**20) == float(10**20)


def test_valid_cost_rejects_invalid_values():
    invalid = (
        True,
        False,
        "0",
        "1.5",
        [],
        {},
        object(),
        -1,
        -0.01,
        float("nan"),
        float("inf"),
        float("-inf"),
        10**400,
        -(10**400),
        1 + 2j,
    )
    for value in invalid:
        assert _error_code(lambda value=value: valid_cost(value)) == "INVALID_COST"


def _run(**overrides):
    data = {
        "run_id": "run_001",
        "revision": 2,
        "config": {"name": "job"},
        "handoff": {"handoff_id": "ho_001"},
    }
    data.update(overrides)
    return data


def test_parse_run_v1_defaults():
    result = parse_run(_run())
    assert result == {
        "run_id": "run_001",
        "handoff_id": "ho_001",
        "role": "legacy",
        "revision": 2,
        "shared_limit": None,
        "role_limits": {},
    }
    assert type(result) is dict
    assert set(result) == {
        "run_id",
        "handoff_id",
        "role",
        "revision",
        "shared_limit",
        "role_limits",
    }


def test_parse_run_context_role_variants():
    base = {
        "run_id": "run_001",
        "handoff_id": "ho_001",
        "revision": 2,
        "shared_limit": None,
        "role_limits": {},
    }
    for handoff in (
        {"handoff_id": "ho_001"},
        {"handoff_id": "ho_001", "context": None},
        {"handoff_id": "ho_001", "context": {}},
        {"handoff_id": "ho_001", "context": {"role": None}},
        {"handoff_id": "ho_001", "context": {"role": ""}},
    ):
        assert parse_run(_run(handoff=handoff)) == {**base, "role": ROLE_LEGACY}
    for role in ("lead", "researcher", "LEAD", "custom_role"):
        handoff = {"handoff_id": "ho_001", "context": {"role": role, "extra": "ignored"}}
        assert parse_run(_run(handoff=handoff)) == {**base, "role": role}
    assert ROLE_KEYS == ("lead", "researcher", "engineer", "reviewer", "analyst")
    assert ROLE_LEGACY == "legacy"


def test_parse_run_design_limits():
    expected = {
        "run_id": "run_001",
        "handoff_id": "ho_001",
        "role": "legacy",
        "revision": 2,
    }
    result = parse_run(_run(config={"design": {"max_calls": 40}}))
    assert result == {**expected, "shared_limit": 40, "role_limits": {}}
    assert type(result["shared_limit"]) is int

    result = parse_run(_run(config={"design": {"max_calls": 0}}))
    assert result == {**expected, "shared_limit": 0, "role_limits": {}}

    limits = {"analyst": 10000, "lead": 0, "reviewer": 7}
    config = {
        "name": "job",
        "design": {"max_calls": 500, "role_limits": limits, "extra": True, "version": 2},
    }
    result = parse_run(_run(config=config))
    assert result == {**expected, "shared_limit": 500, "role_limits": limits}
    limits["lead"] = 999
    assert result["role_limits"] == {"analyst": 10000, "lead": 0, "reviewer": 7}
    assert result["role_limits"] is not limits

    result = parse_run(_run(config={"design": {"max_calls": 5, "role_limits": {}}}))
    assert result == {**expected, "shared_limit": 5, "role_limits": {}}

    full = {role: 1 for role in ROLE_KEYS}
    result = parse_run(_run(config={"design": {"max_calls": 1, "role_limits": full}}))
    assert result == {**expected, "shared_limit": 1, "role_limits": full}


def test_parse_run_rejects_invalid_structure():
    for value in (None, [], "run", 1, True):
        assert _error_code(lambda value=value: parse_run(value)) == "INVALID_RUN"

    assert parse_run(_run(run_id="r" * 200)) == {
        "run_id": "r" * 200,
        "handoff_id": "ho_001",
        "role": "legacy",
        "revision": 2,
        "shared_limit": None,
        "role_limits": {},
    }

    for key in ("run_id", "revision", "config", "handoff"):
        run = _run()
        del run[key]
        assert _error_code(lambda run=run: parse_run(run)) == "INVALID_RUN"

    bad_runs = (
        _run(run_id=None),
        _run(run_id=""),
        _run(run_id=" run"),
        _run(run_id="run "),
        _run(run_id=123),
        _run(run_id="r" * 201),
        _run(run_id="a\nb"),
        _run(revision=-1),
        _run(revision=True),
        _run(revision=1.0),
        _run(revision="1"),
        _run(revision=None),
        _run(config=None),
        _run(config=[]),
        _run(config="x"),
        _run(handoff=None),
        _run(handoff=[]),
        _run(handoff="x"),
        _run(handoff={}),
        _run(handoff={"handoff_id": None}),
        _run(handoff={"handoff_id": " ho_001"}),
        _run(config={"design": None}),
        _run(config={"design": []}),
        _run(config={"design": "x"}),
        _run(config={"design": {}}),
        _run(config={"design": {"max_calls": None}}),
        _run(config={"design": {"max_calls": True}}),
        _run(config={"design": {"max_calls": -1}}),
        _run(config={"design": {"max_calls": 1.0}}),
        _run(config={"design": {"max_calls": "1"}}),
        _run(config={"design": {"max_calls": 1, "role_limits": None}}),
        _run(config={"design": {"max_calls": 1, "role_limits": []}}),
        _run(config={"design": {"max_calls": 1, "role_limits": "x"}}),
        _run(config={"design": {"max_calls": 1, "role_limits": {"boss": 1}}}),
        _run(config={"design": {"max_calls": 1, "role_limits": {1: 1}}}),
        _run(config={"design": {"max_calls": 1, "role_limits": {"lead": -1}}}),
        _run(config={"design": {"max_calls": 1, "role_limits": {"lead": 10001}}}),
        _run(config={"design": {"max_calls": 1, "role_limits": {"lead": True}}}),
        _run(config={"design": {"max_calls": 1, "role_limits": {"lead": 1.0}}}),
        _run(config={"design": {"max_calls": 1, "role_limits": {"lead": "1"}}}),
        _run(config={"design": {"max_calls": 1, "role_limits": {"lead": None}}}),
    )
    for run in bad_runs:
        assert _error_code(lambda run=run: parse_run(run)) == "INVALID_RUN"


def test_parse_run_rejects_bad_context():
    for context in ([], "x", 1, True):
        handoff = {"handoff_id": "ho_001", "context": context}
        assert _error_code(lambda h=handoff: parse_run(_run(handoff=h))) == "INVALID_RUN"
    for role in (" lead", "lead ", "   ", "a\nb", "r" * 201, 123, True, ["lead"]):
        handoff = {"handoff_id": "ho_001", "context": {"role": role}}
        assert _error_code(lambda h=handoff: parse_run(_run(handoff=h))) == "INVALID_RUN"


def _profile(**overrides):
    data = {
        "id": "prof_001",
        "mode": "cli",
        "provider": "ANTHROPIC",
        "model": "claude-3.5:sonnet/v1",
    }
    data.update(overrides)
    return data


def test_parse_profile_modes_and_effort():
    assert PROFILE_MODES == ("cli", "command", "compatible")
    base = {
        "profile_id": "prof_001",
        "provider": "ANTHROPIC",
        "model": "claude-3.5:sonnet/v1",
        "effort": "",
    }
    for mode in PROFILE_MODES:
        result = parse_profile(_profile(mode=mode))
        assert result == {**base, "mode": mode}
        assert type(result) is dict
        assert set(result) == {"profile_id", "provider", "model", "effort", "mode"}
    assert parse_profile(_profile(effort="")) == {**base, "mode": "cli"}
    assert parse_profile(_profile(effort="high")) == {
        **base,
        "mode": "cli",
        "effort": "high",
    }
    assert parse_profile(_profile(effort="e" * 200)) == {
        **base,
        "mode": "cli",
        "effort": "e" * 200,
    }


def test_parse_profile_boundaries():
    profile = _profile(id="p" * 200, provider="A" + "B" * 31, model="a" * 128)
    assert parse_profile(profile) == {
        "profile_id": "p" * 200,
        "provider": "A" + "B" * 31,
        "model": "a" * 128,
        "effort": "",
        "mode": "cli",
    }
    minimal = _profile(id="p", provider="A", model="0")
    assert parse_profile(minimal) == {
        "profile_id": "p",
        "provider": "A",
        "model": "0",
        "effort": "",
        "mode": "cli",
    }
    dotted = _profile(model="org/model_1.5:beta")
    assert parse_profile(dotted) == {
        "profile_id": "prof_001",
        "provider": "ANTHROPIC",
        "model": "org/model_1.5:beta",
        "effort": "",
        "mode": "cli",
    }


def test_parse_profile_rejects_invalid():
    for value in (None, [], "x", 1, True):
        assert _error_code(lambda value=value: parse_profile(value)) == "INVALID_PROFILE"
    bad = (
        _profile(id=None),
        _profile(id=""),
        _profile(id=" prof"),
        _profile(id="prof "),
        _profile(id="p" * 201),
        _profile(id="a\tb"),
        _profile(id=123),
        _profile(mode=None),
        _profile(mode=""),
        _profile(mode=123),
        _profile(mode="CLI"),
        _profile(mode="api"),
        _profile(mode="cli "),
        _profile(provider=None),
        _profile(provider=""),
        _profile(provider=123),
        _profile(provider="a"),
        _profile(provider="aB"),
        _profile(provider="1A"),
        _profile(provider="PROV-1"),
        _profile(provider="PROVIDER NAME"),
        _profile(provider="P" * 33),
        _profile(model=None),
        _profile(model=""),
        _profile(model=123),
        _profile(model="_a"),
        _profile(model="-a"),
        _profile(model=".a"),
        _profile(model=":a"),
        _profile(model="/a"),
        _profile(model="a b"),
        _profile(model="a..b"),
        _profile(model=".."),
        _profile(model="a" * 129),
        _profile(effort=None),
        _profile(effort=123),
        _profile(effort=" high"),
        _profile(effort="high "),
        _profile(effort="   "),
        _profile(effort="e" * 201),
        _profile(effort="a\nb"),
        _profile(effort="a\x7fb"),
        _profile(effort="a\tb"),
    )
    for profile in bad:
        assert (
            _error_code(lambda profile=profile: parse_profile(profile))
            == "INVALID_PROFILE"
        )
    for key in ("id", "mode", "provider", "model"):
        profile = _profile()
        del profile[key]
        assert (
            _error_code(lambda profile=profile: parse_profile(profile))
            == "INVALID_PROFILE"
        )


def test_parse_command_id_valid():
    assert parse_command_id("") == ""
    assert parse_command_id("cmd-1") == "cmd-1"
    assert parse_command_id(" cmd ") == " cmd "
    assert parse_command_id("命 令_1") == "命 令_1"
    assert parse_command_id("c" * 200) == "c" * 200


def test_parse_command_id_invalid():
    for value in (None, 0, True, [], {}, _Str("")):
        assert (
            _error_code(lambda value=value: parse_command_id(value))
            == "INVALID_COMMAND_ID"
        )
    for value in (
        "   ",
        "\t",
        "\n",
        "\x00",
        "a\x00b",
        "a\tb",
        "a\nb",
        "a\rb",
        "a\x7fb",
        "c" * 201,
        " " * 201,
        "\tcmd",
    ):
        assert (
            _error_code(lambda value=value: parse_command_id(value))
            == "INVALID_COMMAND_ID"
        )


def test_parse_previous_id_and_actor():
    assert parse_previous_id("call_001") == "call_001"
    assert parse_previous_id("p" * 200) == "p" * 200
    assert parse_actor("lead") == "lead"
    assert parse_actor("u" * 200) == "u" * 200
    for value in (
        None,
        "",
        " x",
        "x ",
        "   ",
        1,
        True,
        "x\n",
        "x\x7fy",
        "x" * 201,
        _Str("x"),
    ):
        assert (
            _error_code(lambda value=value: parse_previous_id(value))
            == "INVALID_PREVIOUS_ID"
        )
        assert _error_code(lambda value=value: parse_actor(value)) == "INVALID_ACTOR"


def test_parse_call_id_and_run_id():
    assert parse_call_id("call_001") == "call_001"
    assert parse_call_id("c" * 200) == "c" * 200
    assert parse_run_id("run_001") == "run_001"
    assert parse_run_id("r" * 200) == "r" * 200
    for value in (
        None,
        "",
        " id",
        "id ",
        "   ",
        1,
        True,
        "a\x00b",
        "a\tb",
        "a" * 201,
        _Str("x"),
    ):
        assert (
            _error_code(lambda value=value: parse_call_id(value)) == "INVALID_CALL_ID"
        )
        assert _error_code(lambda value=value: parse_run_id(value)) == "INVALID_RUN"


class _NaiveTZ(tzinfo):
    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None


def test_elapsed_ms_positive_and_rounding():
    started = "2026-01-01T00:00:00+00:00"
    end = datetime(2026, 1, 1, 0, 0, 1, 250000, tzinfo=timezone.utc)
    assert elapsed_ms(started, end) == 1250
    assert type(elapsed_ms(started, end)) is int
    assert (
        elapsed_ms(
            "2026-01-01T08:00:00+08:00",
            datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        )
        == 1000
    )
    assert (
        elapsed_ms(
            "2026-01-01T00:00:00Z",
            datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        )
        == 0
    )
    assert (
        elapsed_ms(
            started,
            datetime(2026, 1, 1, 0, 0, 1, 234400, tzinfo=timezone.utc),
        )
        == 1234
    )
    assert (
        elapsed_ms(
            started,
            datetime(2026, 1, 1, 0, 0, 1, 234600, tzinfo=timezone.utc),
        )
        == 1235
    )
    assert (
        elapsed_ms(
            started,
            datetime(2026, 1, 1, 0, 0, 0, 2500, tzinfo=timezone.utc),
        )
        == 2
    )


def test_elapsed_ms_clamps_negative():
    finished = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    assert elapsed_ms("2026-01-01T00:00:05+00:00", finished) == 0
    assert elapsed_ms("2026-01-01T00:00:00.001000+00:00", finished) == 0


def test_elapsed_ms_rejects_invalid_inputs():
    finished = datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
    for started_at in (
        None,
        123,
        datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        "",
        "not-a-date",
        "2026-01-01T00:00:00",
        "2026-01-01",
        "2026-13-01T00:00:00+00:00",
    ):
        assert (
            _error_code(lambda s=started_at: elapsed_ms(s, finished))
            == "CALL_LOG_INVALID"
        )
    for end in (
        None,
        "2026-01-01T00:00:01+00:00",
        123,
        date(2026, 1, 1),
        datetime(2026, 1, 1, 0, 0, 1),
        datetime(2026, 1, 1, 0, 0, 1, tzinfo=_NaiveTZ()),
    ):
        assert (
            _error_code(
                lambda e=end: elapsed_ms("2026-01-01T00:00:00+00:00", e)
            )
            == "CALL_LOG_INVALID"
        )
