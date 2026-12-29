"""Literal executable forwarding is part of the passive channel revision."""

import json
import os
import shlex
from unittest.mock import Mock

import pytest

from factorlab.jobs import channels, channels_cli as cli, channels_runner


def _write(path, text):
    path.write_text("#!/bin/sh\n" + text + "\n")
    path.chmod(0o700)


def _forward(path, target):
    _write(path, f'exec {shlex.quote(str(target))} "$@"')


@pytest.fixture
def wrapper(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG", json.dumps({"CODEX": [{"id":"unit", "efforts":[]}]}))
    runner = Mock(side_effect=AssertionError("must remain passive"))
    monkeypatch.setattr(channels_runner, "run", runner)
    target = tmp_path / "program with spaces"
    _write(target, "echo 1.0.0")
    entry = tmp_path / "codex"
    _forward(entry, target)
    return entry, target, runner


def test_static_revision_and_probe_identity_include_the_literal_target(wrapper):
    entry, target, runner = wrapper
    before = cli._identity(str(entry))
    first = next(row for row in channels.catalog() if row["provider"] == "CODEX")
    assert first["installed"]
    old = dict(mode="cli", provider="CODEX", model="unit", effort="", revision=first["revision"])
    assert channels.check(old)["ready"]
    original = target.stat()
    new = target.with_suffix(".replacement")
    _write(new, "echo 1.0.0")
    os.utime(new, ns=(original.st_atime_ns, original.st_mtime_ns))
    new.replace(target)
    after = cli._identity(str(entry))
    assert after != before and after["target"] != before["target"]
    assert channels.check(old) == {"ready": False, "reason": "CHANNEL_REVISION_STALE"}
    with pytest.raises(ValueError, match="CHANNEL_REVISION_STALE"):
        cli.invoke("CODEX", str(entry), "unit", "", "{}", timeout_s=1, expected_identity=before)
    assert str(target) not in str(channels.catalog())
    runner.assert_not_called()


def test_rejects_missing_and_cyclic_literal_targets(wrapper):
    entry, target, runner = wrapper
    target.unlink()
    assert cli._identity(str(entry)) is None
    _forward(target, entry)
    assert cli._identity(str(entry)) is None
    runner.assert_not_called()


def test_ambiguous_scripts_are_never_interpreted_during_discovery(wrapper):
    entry, target, runner = wrapper
    for body in ("exec 'unclosed", 'exec "$TARGET" "$@"', 'exec "/$dynamic" "$@"'):
        _write(entry, body)
        assert cli._literal_target(str(entry)) is None
    assert cli._literal_target(str(entry.parent / "missing")) is None
    entry.write_bytes(b"\xff")
    assert cli._literal_target(str(entry)) is None
    runner.assert_not_called()


def test_version_pin_refuses_unusable_results_and_a_mid_probe_change(wrapper, monkeypatch):
    entry, target, runner = wrapper
    path = str(entry)
    identity = cli._identity(path)
    for result in (None, channels_runner.RunResult(0, b"", b"", False, False),
                   channels_runner.RunResult(0, b"unknown", b"", False, False),
                   channels_runner.RunResult(0, b"v2.0", b"", False, True),
                   channels_runner.RunResult(0, b"v2.0", b"", True, False)):
        monkeypatch.setattr(cli, "_run_simple", lambda *args: result)
        with pytest.raises(ValueError, match="MODEL_UNAVAILABLE"):
            cli.version_pin(path, identity)

    def change(*args):
        _write(target, "echo changed")
        return channels_runner.RunResult(0, b"v2.0", b"", False, False)

    monkeypatch.setattr(cli, "_run_simple", change)
    with pytest.raises(ValueError, match="CHANNEL_REVISION_STALE"):
        cli.version_pin(path, identity)
    runner.assert_not_called()


def test_an_invalid_version_stream_cannot_authorize_a_target(wrapper, monkeypatch):
    entry, _, runner = wrapper
    path = str(entry)
    identity = cli._identity(path)
    result = channels_runner.RunResult(0, b"\xff\ncodex-cli 1.2.3\n", b"", False, False)
    monkeypatch.setattr(cli, "_run_simple", lambda *args: result)
    try:
        outcome = cli.version_pin(path, identity)
    except ValueError as exc:
        outcome = str(exc)
    assert outcome == "MODEL_UNAVAILABLE"
    runner.assert_not_called()


def test_explicit_probe_rejects_replacement_before_during_and_after_version(wrapper, monkeypatch):
    entry, target, runner = wrapper
    profile = dict(mode="cli", provider="CODEX", model="unit", effort="")
    for phase, calls in [("before", []), ("--version", ["--version"]), ("login", ["--version", "login"])]:
        seen = []
        current = next(row for row in channels.catalog() if row["provider"] == "CODEX")
        profile["revision"] = current["revision"]
        validated = channels._validated_entry(profile)

        def execute(argv, timeout):
            seen.append(argv[1])
            if argv[1] == phase:
                _write(target, "echo changed-" + phase)
            return channels_runner.RunResult(0, b"codex-cli 1.0.0", b"", False, False)

        with monkeypatch.context() as patch:
            patch.setattr(cli, "_run_simple", execute)
            if phase == "before":
                _write(target, "echo changed-before")
                patch.setattr(channels, "_validated_entry", lambda _: validated)
            result = channels.check(profile, probe=True)
        assert result == {"ready": False, "reason": "CHANNEL_REVISION_STALE"}, phase
        assert seen == calls
    runner.assert_not_called()
