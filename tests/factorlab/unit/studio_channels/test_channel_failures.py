"""Supplement the migrated adapter suite without starting any installed CLI."""
from io import BytesIO
from unittest.mock import Mock, call

import pytest

from factorlab.jobs import channels_cli as cli, channels_runner as runner


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(runner, "run", Mock(side_effect=OSError("PRIVATE_SENTINEL")))
    return tmp_path / "codex"


def test_discovery_ignores_unreadable_and_oversized_files(sandbox, monkeypatch):
    assert cli._resolve(str(sandbox)) is None
    assert cli._identity(str(sandbox)) is None
    assert cli.probe("CODEX", str(sandbox), "") == {"ready": False, "reason": "PROBE_FAILED"}
    assert cli._file_sha256(str(sandbox)) is None
    cache = sandbox.with_name("models_cache.json")
    cache.write_text('{"models":[]}')
    monkeypatch.setattr(cli, "_MAX_CACHE_BYTES", 4)
    assert cli._codex_models() == []
    sandbox.write_text("fake")
    sandbox.chmod(0o600)
    assert cli._resolve(str(sandbox)) is None
    sandbox.chmod(0o700)
    monkeypatch.setattr(cli, "_file_sha256", lambda _: None)
    assert cli._identity(str(sandbox)) is None
    entries = cli.discover()
    assert all(not entry["installed"] for entry in entries)
    assert not runner.run.called


def test_every_probe_checks_the_current_version_with_a_timeout(sandbox, monkeypatch):
    sandbox.write_text("first")
    path = str(sandbox)
    assert cli._read_version(path, "CODEX") == ("", b"")
    assert cli.probe("CODEX", path, str(sandbox.parent))["reason"] == "PROBE_FAILED"
    assert cli._reported_version("CODEX", b"  \n /private/bin/test\n  build 92 ") == ""
    assert cli._reported_version("CODEX", b"/private/path") == ""
    success = runner.RunResult(0, b"v3.4.5", b"PRIVATE_SENTINEL", False, False)
    version = Mock(return_value=success)
    monkeypatch.setattr(cli, "_run_simple", version)
    sandbox.write_text("changed program")
    assert cli.probe("CODEX", path, "")["ready"]
    version.return_value = None
    assert cli.probe("CODEX", path, "") == dict(ready=False, reason="PROBE_FAILED")
    version.return_value = success
    assert cli.probe("CODEX", path, "")["ready"]
    check = call([path, "--version"], cli.VERSION_TIMEOUT_S)
    login = call([path, "login", "status"], cli.PROBE_TIMEOUT_S)
    assert version.call_args_list == [check, login, check, check, login]


def test_known_executable_required_before_any_inference(sandbox):
    sandbox.write_text("first")
    path = str(sandbox)
    before = cli._identity(path)
    sandbox.write_text("modified")
    for provider in ("CODEX", "CODEBUDDY"):
        with pytest.raises(ValueError, match="CHANNEL_REVISION_STALE"):
            cli.invoke(provider, path, "m", "", "{}", timeout_s=1, expected_identity=before)
        assert not runner.run.called
        with pytest.raises(ValueError, match="^CHANNEL_RUN_FAILED$"):
            cli.invoke(provider, path, "m", "", "{}", timeout_s=1)
        runner.run.assert_called_once()
        runner.run.reset_mock()
    with pytest.raises(ValueError, match="^CHANNEL_UNSAFE$"):
        cli.invoke("UNKNOWN", path, "m", "", "{}", timeout_s=1)
    assert not runner.run.called


def test_result_file_is_checked_after_open_as_well(sandbox, monkeypatch):
    sandbox.write_bytes(b"{}")
    inaccessible = Mock(side_effect=OSError("PRIVATE_SENTINEL"))
    monkeypatch.setattr(cli, "open", inaccessible, raising=False)
    with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_INVALID$"):
        cli._read_result_file(sandbox, 8)
    monkeypatch.setattr(cli, "open", lambda *_: BytesIO(b"012345678"))
    with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_TOO_LARGE$"):
        cli._read_result_file(sandbox, 8)


@pytest.mark.parametrize("raw", [b'{"ok":NaN}', b'{"ok":1,"ok":1}', b"\xff", b'[]'])
def test_untrusted_command_result_is_not_a_json_object(raw):
    from factorlab.jobs import channels

    result = runner.RunResult(0, raw, b"PRIVATE_SENTINEL", False, False)
    with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_INVALID$"):
        channels._command_output(result)


def test_missing_or_invalid_command_registration(sandbox, monkeypatch):
    from factorlab.jobs import channels

    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(sandbox))
    assert channels._load_commands() == []
    assert channels._file_sha256(str(sandbox)) is None
    for raw in ("{}", '{"commands":42}', '{"commands":[],"extra":2}'):
        sandbox.write_text(raw)
        assert channels._load_commands() == []
    assert not runner.run.called


def test_command_identity_rechecked_immediately_before_launch(sandbox, monkeypatch):
    from factorlab.jobs import channels

    spec = dict(provider="LAB", name="Sample", executable=str(sandbox),
                args=["{model}"], timeout_s=1, models=[dict(id="unit", efforts=[])])
    sandbox.write_text("v1")
    sandbox.chmod(0o700)
    source = channels._command_record(spec)
    monkeypatch.setattr(channels, "_validated_entry", lambda _: source)
    target = dict(model="unit", effort="")
    with pytest.raises(ValueError, match="^CHANNEL_RUN_FAILED$"):
        channels.invoke(target, "{}")
    sandbox.write_text("v2")
    with pytest.raises(ValueError, match="^CHANNEL_REVISION_STALE$"):
        channels.invoke(target, "{}")
    sandbox.unlink()
    with pytest.raises(ValueError, match="^CHANNEL_NOT_INSTALLED$"):
        channels.invoke(target, "{}")
    assert runner.run.call_count == 1


def test_probe_does_not_login_on_diagnostic_output(sandbox, monkeypatch):
    sandbox.write_text("stub")
    result = runner.RunResult(
        0, b"Starting Codex\nUsing proxy at 127.0.0.1\n", b"", False, False
    )
    invoke = Mock(return_value=result)
    monkeypatch.setattr(cli, "_run_simple", invoke)
    checked = cli.probe("CODEX", str(sandbox), "")
    assert checked == {"ready": False, "reason": "PROBE_FAILED"}
    invoke.assert_called_once_with([str(sandbox), "--version"], cli.VERSION_TIMEOUT_S)


def test_version_contract_requires_a_full_line_for_the_selected_adapter():
    recognize = cli._reported_version
    assert recognize("CODEX", b"Start\r\n codex-cli 1.2.3-alpha.4+local.1 \r\n") == "1.2.3-alpha.4+local.1"
    assert recognize("CODEX", b"CodeBuddy CLI 2.191.6") == ""
    assert recognize("CODEX", b"codex-cli 10.20.30.40") == ""
    assert recognize("CODEX", b"codex-cli 1.2.3 (proxy)") == ""
    assert recognize("CODEBUDDY", b"starting...\n2.191.6") == "2.191.6"
    assert recognize("CODEBUDDY", b"CodeBuddy CLI v2.0-test") == "2.0-test"
    assert recognize("CODEBUDDY", b"codebuddy-cli 2.1.0\ncodebuddy-cli 2.1.0") == "2.1.0"
    assert recognize("CODEBUDDY", b"codex-cli 1.2.3") == ""
    assert recognize("CODEBUDDY", b"Using proxy at 127.0.0.1") == ""
    assert recognize("CODEBUDDY", b"127.0.0.1") == ""
    assert recognize("CODEBUDDY", b"2.0.0\n3.0.0") == ""
    assert recognize("OTHER", b"v2.0.0") == ""


def test_probe_checks_the_selected_adapter_even_with_one_launcher(sandbox, monkeypatch):
    sandbox.write_text("multiplexer")
    result = runner.RunResult(0, b"codex-cli 1.2.3", b"", False, False)
    monkeypatch.setattr(cli, "_run_simple", Mock(return_value=result))
    assert cli.probe("CODEX", str(sandbox), "")["ready"]
    assert cli.probe("CODEBUDDY", str(sandbox), "")["reason"] == "PROBE_FAILED"

    # The shared launcher changes its output without changing its entry file.
    cli._run_simple.return_value = runner.RunResult(0, b"2.1.0", b"", False, False)
    assert cli.probe("CODEBUDDY", str(sandbox), "")["reason"] == "PROBE_UNVERIFIED"
    assert cli.probe("CODEX", str(sandbox), "")["reason"] == "PROBE_FAILED"
    cli._run_simple.return_value = runner.RunResult(0, b"proxy at 127.0.0.1", b"", False, False)
    assert cli.probe("CODEBUDDY", str(sandbox), "")["reason"] == "PROBE_FAILED"
    assert [args.args[0][1] for args in cli._run_simple.call_args_list] == [
        "--version", "login", "--version", "--version", "--version", "--version"
    ]


@pytest.mark.parametrize("login", [
    None,
    runner.RunResult(0, b"ok", b"PRIVATE_SENTINEL", False, True),
])
def test_missing_or_oversized_login_result_fails_after_a_valid_version(sandbox, monkeypatch, login):
    sandbox.write_text("stub")
    version = runner.RunResult(0, b"codex-cli 1.2.3", b"", False, False)
    invoke = Mock(side_effect=[version, login])
    monkeypatch.setattr(cli, "_run_simple", invoke)
    assert cli.probe("CODEX", str(sandbox), "") == {"ready": False, "reason": "PROBE_FAILED"}
    assert invoke.call_args_list == [
        call([str(sandbox), "--version"], cli.VERSION_TIMEOUT_S),
        call([str(sandbox), "login", "status"], cli.PROBE_TIMEOUT_S),
    ]


def test_large_cli_and_non_executable_command_are_checked_without_running(sandbox, monkeypatch):
    from factorlab.jobs import channels

    sandbox.write_bytes(b"x" * (cli._SMALL_HASH_LIMIT + 1))
    sandbox.chmod(0o700)
    hash_file = Mock(side_effect=AssertionError("unbounded file read"))
    monkeypatch.setattr(cli, "_file_sha256", hash_file)
    identity = cli._identity(str(sandbox))
    assert identity["sha256"] == "" and identity["size"] == sandbox.stat().st_size
    hash_file.assert_not_called()

    sandbox.chmod(0o600)
    spec = dict(provider="LAB", name="Test", executable=str(sandbox), args=[],
                timeout_s=1, models=[dict(id="unit", efforts=[])])
    entry = channels._command_record(spec)
    assert not entry["installed"] and not entry["usable"]
    runner.run.assert_not_called()
