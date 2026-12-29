"""Unit tests for the Studio channel catalog, validation and checks."""

from __future__ import annotations

import json
import os
import re
import sys

from factorlab.jobs import channels, channels_cli


def _script(tmp_path, name: str = "tool.py", body: str = "") -> str:
    path = tmp_path / name
    text = body or (
        "import json, sys\n"
        "data = json.loads(sys.stdin.read())\n"
        "sys.stdout.write(json.dumps({'echo': data}))\n"
    )
    path.write_text(f"#!{sys.executable}\n{text}\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def _base_env(tmp_path, monkeypatch):
    bin_dir = tmp_path / "empty-bin"
    bin_dir.mkdir(exist_ok=True)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("FACTORLAB_CHANNELS_CATALOG", raising=False)
    monkeypatch.delenv("FACTORLAB_CHANNELS_FILE", raising=False)
    return bin_dir, home


def _command(**overrides):
    command = {
        "provider": "MYLOCAL",
        "name": "本机",
        "executable": "/bin/true",
        "args": ["--model", "{model}"],
        "models": [{"id": "qwen", "efforts": ["low", "high"]}],
        "timeout_s": 60,
    }
    command.update(overrides)
    return command


def test_catalog_lists_valid_command_channels_only(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch)
    tool = _script(tmp_path)
    cfg = tmp_path / "channels.json"
    cfg.write_text(
        json.dumps(
            {
                "commands": [
                    _command(executable=tool),
                    _command(provider="CODEX", name="shadow"),
                    _command(provider="BAD", executable="relative/tool"),
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(cfg))
    entries = channels.catalog()
    by_provider = {entry["provider"]: entry for entry in entries}
    entry = by_provider.get("MYLOCAL")
    assert entry is not None
    assert set(entry) == {
        "provider",
        "name",
        "mode",
        "installed",
        "auth",
        "models",
        "revision",
        "description",
    }
    assert entry["name"] == "本机"
    assert entry["mode"] == "command"
    assert entry["installed"] is True
    assert entry["auth"] == "unknown"
    assert entry["models"] == [{"id": "qwen", "efforts": ["low", "high"]}]
    assert re.fullmatch(r"[0-9a-f]{64}", entry["revision"])
    assert str(tmp_path) not in json.dumps(entry, ensure_ascii=False)
    assert "BAD" not in by_provider
    codex_entry = by_provider.get("CODEX")
    assert codex_entry is not None
    assert codex_entry["mode"] == "cli"
    assert codex_entry["installed"] is False

    missing = tmp_path / "missing.json"
    missing.write_text(
        json.dumps(
            {
                "commands": [
                    _command(
                        provider="GONE", executable=str(tmp_path / "nope")
                    )
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(missing))
    gone = {entry["provider"]: entry for entry in channels.catalog()}.get("GONE")
    assert gone is not None
    assert gone["installed"] is False
    assert re.fullmatch(r"[0-9a-f]{64}", gone["revision"])

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(bad))
    assert all(entry["provider"] != "MYLOCAL" for entry in channels.catalog())

    monkeypatch.delenv("FACTORLAB_CHANNELS_FILE")
    assert all(entry["mode"] != "command" for entry in channels.catalog())


CODEX_BODY = (
    "import sys\n"
    "if len(sys.argv) == 2 and sys.argv[1] == '--version':\n"
    "    sys.stdout.write('codex-cli test-1.2.3\\n')\n"
    "    sys.exit(0)\n"
    "if sys.argv[1:] == ['login', 'status']:\n"
    "    sys.stdout.write('Logged in using test\\n')\n"
    "    sys.exit(0)\n"
    "sys.exit(2)\n"
)

CODEBUDDY_BODY = (
    "import sys\n"
    "if len(sys.argv) == 2 and sys.argv[1] == '--version':\n"
    "    sys.stdout.write('2.0-test\\n')\n"
    "    sys.exit(0)\n"
    "sys.exit(2)\n"
)


def test_catalog_discovers_clis_models_and_revisions(tmp_path, monkeypatch):
    bin_dir, home = _base_env(tmp_path, monkeypatch)
    _script(bin_dir, "codex", CODEX_BODY)
    _script(bin_dir, "codebuddy", CODEBUDDY_BODY)
    _script(bin_dir, "cursor-agent", "import sys\nsys.exit(0)\n")
    monkeypatch.setenv("PATH", str(bin_dir))
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    cache = codex_home / "models_cache.json"
    cache.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "slug": "gpt-6-luna",
                        "visibility": "list",
                        "supported_reasoning_levels": [
                            {"effort": "low"},
                            {"effort": "high"},
                        ],
                    },
                    {
                        "slug": "gpt-hidden",
                        "visibility": "hide",
                        "supported_reasoning_levels": [{"effort": "max"}],
                    },
                    {
                        "slug": "gpt-6-sol",
                        "visibility": "list",
                        "supported_reasoning_levels": [{"effort": "medium"}],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv(
        "FACTORLAB_CHANNELS_CATALOG",
        json.dumps(
            {
                "CODEX": [
                    {"id": "gpt-6-luna", "efforts": ["high", "xhigh"]},
                    {"id": "extra-model", "efforts": ["low"]},
                ],
                "CODEBUDDY": [{"id": "buddy-extra", "efforts": ["max"]}],
            }
        ),
    )

    entries = {entry["provider"]: entry for entry in channels.catalog()}
    codex = entries.get("CODEX")
    assert codex is not None
    assert codex["mode"] == "cli"
    assert codex["installed"] is True
    assert codex["auth"] == "unknown"
    assert codex["models"] == [
        {"id": "gpt-6-luna", "efforts": ["low", "high", "xhigh"]},
        {"id": "gpt-6-sol", "efforts": ["medium"]},
        {"id": "extra-model", "efforts": ["low"]},
    ]
    assert re.fullmatch(r"[0-9a-f]{64}", codex["revision"])
    assert str(tmp_path) not in json.dumps(entries, ensure_ascii=False)
    buddy = entries.get("CODEBUDDY")
    assert buddy is not None
    assert buddy["installed"] is True
    assert any(
        item["id"] == "buddy-extra" and item["efforts"] == ["max"]
        for item in buddy["models"]
    )
    cursor = entries.get("CURSOR")
    assert cursor is not None
    assert cursor["installed"] is True
    assert cursor["models"][0] == {"id": "auto", "efforts": []}
    assert cursor["agent"]["adapter"] == "native"
    claude = entries.get("CLAUDE")
    assert claude is not None
    assert claude["installed"] is False

    old_revision = codex["revision"]
    _script(bin_dir, "codex", CODEX_BODY.replace("test-1.2.3", "test-2.0.0"))
    changed = {entry["provider"]: entry for entry in channels.catalog()}
    assert changed["CODEX"]["revision"] != old_revision

    cache.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "slug": "gpt-7-new",
                        "visibility": "list",
                        "supported_reasoning_levels": [{"effort": "high"}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    after_cache = {entry["provider"]: entry for entry in channels.catalog()}
    assert after_cache["CODEX"]["models"][0] == {
        "id": "gpt-7-new",
        "efforts": ["high"],
    }
    assert after_cache["CODEX"]["revision"] != changed["CODEX"]["revision"]

    cache.write_text("{broken", encoding="utf-8")
    broken = {entry["provider"]: entry for entry in channels.catalog()}
    assert broken["CODEX"]["installed"] is True
    assert any(
        item["id"] == "extra-model" for item in broken["CODEX"]["models"]
    )

    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG", "{not json")
    tolerated = {entry["provider"]: entry for entry in channels.catalog()}
    assert tolerated.get("CODEX") is not None
    assert [item["id"] for item in tolerated["CODEX"]["models"]] == []


def _error(call):
    try:
        call()
    except ValueError as exc:
        return str(exc)
    raise AssertionError("expected ValueError")


def _profile(entry, **overrides):
    profile = {
        "id": "profile-1",
        "name": "Profile",
        "mode": entry["mode"],
        "provider": entry["provider"],
        "model": entry["models"][0]["id"] if entry["models"] else "test-model",
        "effort": "",
        "revision": entry["revision"],
    }
    profile.update(overrides)
    return profile


def _setup_clis(tmp_path, monkeypatch):
    bin_dir, home = _base_env(tmp_path, monkeypatch)
    _script(bin_dir, "codex", CODEX_BODY)
    _script(bin_dir, "codebuddy", CODEBUDDY_BODY)
    _script(bin_dir, "cursor-agent", "import sys\nsys.exit(0)\n")
    monkeypatch.setenv("PATH", str(bin_dir))
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    (codex_home / "models_cache.json").write_text(
        json.dumps(
            {
                "models": [
                    {
                        "slug": "gpt-6-luna",
                        "visibility": "list",
                        "supported_reasoning_levels": [
                            {"effort": "low"},
                            {"effort": "high"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    return bin_dir, home


def test_validate_and_static_check_enforce_catalog_contract(tmp_path, monkeypatch):
    _base_env(tmp_path, monkeypatch)
    tool = _script(tmp_path)
    cfg = tmp_path / "channels.json"
    cfg.write_text(
        json.dumps({"commands": [_command(executable=tool)]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(cfg))
    entries = {entry["provider"]: entry for entry in channels.catalog()}
    command = entries.get("MYLOCAL")
    assert command is not None
    valid = _profile(command)
    assert channels.validate(valid) is None
    assert channels.validate({**valid, "extra": "allowed"}) is None
    assert channels.validate({**valid, "effort": "high"}) is None
    assert channels.check(valid) == {"ready": True, "reason": "CONFIGURED"}
    assert channels.check(valid, probe=False) == {
        "ready": True,
        "reason": "CONFIGURED",
    }

    invalid_profiles = [
        None,
        [],
        "profile",
        {},
        {**valid, "mode": "manual"},
        {**valid, "mode": "compatible"},
        {**valid, "provider": "mylocal"},
        {**valid, "provider": "bad provider"},
        {**valid, "model": "bad model"},
        {**valid, "effort": "bad effort"},
        {**valid, "revision": "A" * 64},
        {**valid, "revision": "0" * 63},
        {**valid, "revision": 123},
        {k: v for k, v in valid.items() if k != "effort"},
        {k: v for k, v in valid.items() if k != "revision"},
    ]
    for profile in invalid_profiles:
        assert _error(lambda p=profile: channels.validate(p)) == "PROFILE_INVALID"
        assert channels.check(profile) == {
            "ready": False,
            "reason": "PROFILE_INVALID",
        }
    assert channels.check(None, probe=True) == {
        "ready": False,
        "reason": "PROFILE_INVALID",
    }

    assert _error(lambda: channels.validate({**valid, "provider": "NOPE"})) == (
        "CHANNEL_UNKNOWN"
    )
    assert _error(lambda: channels.validate({**valid, "mode": "cli"})) == (
        "CHANNEL_UNKNOWN"
    )
    assert channels.check({**valid, "mode": "cli"}) == {
        "ready": False,
        "reason": "CHANNEL_UNKNOWN",
    }
    assert _error(lambda: channels.validate({**valid, "model": "other"})) == (
        "CHANNEL_MODEL_UNAVAILABLE"
    )
    assert _error(lambda: channels.validate({**valid, "effort": "max"})) == (
        "CHANNEL_EFFORT_UNAVAILABLE"
    )
    assert _error(
        lambda: channels.validate({**valid, "revision": "0" * 64})
    ) == "CHANNEL_REVISION_STALE"
    assert channels.check({**valid, "revision": "0" * 64}) == {
        "ready": False,
        "reason": "CHANNEL_REVISION_STALE",
    }

    cfg.write_text(
        json.dumps(
            {
                "commands": [
                    _command(
                        provider="GONE", executable=str(tmp_path / "absent")
                    )
                ]
            }
        ),
        encoding="utf-8",
    )
    gone_entry = {
        entry["provider"]: entry for entry in channels.catalog()
    }.get("GONE")
    assert gone_entry is not None and gone_entry["installed"] is False
    gone_profile = _profile(gone_entry)
    assert _error(lambda: channels.validate(gone_profile)) == "CHANNEL_NOT_INSTALLED"
    assert channels.check(gone_profile) == {
        "ready": False,
        "reason": "CHANNEL_NOT_INSTALLED",
    }

    monkeypatch.delenv("FACTORLAB_CHANNELS_FILE")
    bin_dir, _home = _setup_clis(tmp_path, monkeypatch)
    cli_entries = {entry["provider"]: entry for entry in channels.catalog()}
    codex = cli_entries.get("CODEX")
    assert codex is not None and codex["installed"] is True
    cli_profile = _profile(codex, model="gpt-6-luna", effort="high")
    assert channels.validate(cli_profile) is None
    assert channels.validate({**cli_profile, "effort": ""}) is None
    assert _error(
        lambda: channels.validate({**cli_profile, "model": "gpt-nope"})
    ) == "CHANNEL_MODEL_UNAVAILABLE"
    assert _error(
        lambda: channels.validate({**cli_profile, "effort": "max"})
    ) == "CHANNEL_EFFORT_UNAVAILABLE"

    cursor = cli_entries.get("CURSOR")
    assert cursor is not None and cursor["installed"] is True
    cursor_profile = _profile(cursor, model="anything", effort="")
    assert channels.validate(dict(cursor_profile, model="auto")) is None
    assert _error(lambda: channels.validate(cursor_profile)) == "CHANNEL_MODEL_UNAVAILABLE"
    assert channels.check(cursor_profile) == {
        "ready": False,
        "reason": "CHANNEL_MODEL_UNAVAILABLE",
    }
    claude = cli_entries.get("CLAUDE")
    assert claude is not None and claude["installed"] is False
    assert _error(lambda: channels.validate(_profile(claude))) == (
        "CHANNEL_NOT_INSTALLED"
    )


def test_catalog_discovers_copilot_and_validates_before_execution(
    tmp_path, monkeypatch
):
    bin_dir, _home = _base_env(tmp_path, monkeypatch)
    marker = tmp_path / "ran.txt"
    body = (
        "import sys\n"
        f"open({str(marker)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        "sys.exit(0)\n"
    )
    _script(bin_dir, "copilot", body)
    _script(bin_dir, "cursor-agent", body)
    monkeypatch.setenv("PATH", str(bin_dir))
    entries = {entry["provider"]: entry for entry in channels.catalog()}
    copilot = entries.get("COPILOT")
    assert copilot is not None
    assert copilot["mode"] == "cli"
    assert copilot["installed"] is True
    assert copilot["models"] == [{"id": "@agent-default", "efforts": []}]
    assert copilot["auth"] == "unknown"
    assert re.fullmatch(r"[0-9a-f]{64}", copilot["revision"])
    assert copilot["agent"]["adapter"] == "unbound"
    assert channels.check(_profile(copilot, model="@agent-default", effort=""))["reason"] == "CHANNEL_ADAPTER_REQUIRED"
    cursor = entries.get("CURSOR")
    assert cursor is not None and cursor["installed"] is True
    for entry in (copilot, cursor):
        profile = {
            "mode": "cli",
            "provider": entry["provider"],
            "model": "anything",
            "effort": "",
            "revision": entry["revision"],
        }
        assert _error(lambda p=profile: channels.validate(p)) == "CHANNEL_MODEL_UNAVAILABLE"
        assert channels.check(profile, probe=True) == {
            "ready": False,
            "reason": "CHANNEL_MODEL_UNAVAILABLE",
        }
    assert marker.exists() is False


def test_catalog_stays_passive_and_each_probe_checks_the_executable(
    tmp_path, monkeypatch
):
    bin_dir, _home = _base_env(tmp_path, monkeypatch)
    log = tmp_path / "version.log"

    def body(version: str) -> str:
        return (
            "import sys\n"
            f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "if len(sys.argv) == 2 and sys.argv[1] == '--version':\n"
            f"    print('codex-cli {version}')\n"
            "    sys.exit(0)\n"
            "sys.exit(2)\n"
        )

    codex = bin_dir / "codex"
    codex.write_text(
        f"#!{sys.executable}\n{body('1.2.3')}\n", encoding="utf-8"
    )
    codex.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))
    first = {entry["provider"]: entry for entry in channels.catalog()}
    assert not log.exists()
    channels_cli.probe("CODEX", str(codex), str(_home))
    assert log.read_text().splitlines() == ["--version", "login status"]
    second = {entry["provider"]: entry for entry in channels.catalog()}
    channels_cli.probe("CODEX", str(codex), str(_home))
    assert log.read_text().splitlines() == ["--version", "login status"] * 2
    assert second["CODEX"]["revision"] == first["CODEX"]["revision"]

    before = os.stat(codex)
    staged = bin_dir / "codex.staged"
    replacement = body("9.9.9")
    assert len(replacement) == len(body("1.2.3"))
    assert len(
        f"#!{sys.executable}\n{replacement}\n".encode()
    ) == before.st_size
    staged.write_text(
        f"#!{sys.executable}\n{replacement}\n", encoding="utf-8"
    )
    staged.chmod(0o755)
    os.utime(staged, ns=(before.st_atime_ns, before.st_mtime_ns))
    os.replace(staged, codex)
    after = os.stat(codex)
    assert after.st_size == before.st_size
    assert after.st_mtime_ns == before.st_mtime_ns
    assert (after.st_ino, after.st_ctime_ns) != (
        before.st_ino,
        before.st_ctime_ns,
    )
    third = {entry["provider"]: entry for entry in channels.catalog()}
    assert log.read_text().splitlines() == ["--version", "login status"] * 2
    channels_cli.probe("CODEX", str(codex), str(_home))
    assert log.read_text().splitlines() == ["--version", "login status"] * 3
    assert third["CODEX"]["revision"] != first["CODEX"]["revision"]
    assert str(tmp_path) not in json.dumps(third, ensure_ascii=False)


def test_probe_checks_codex_login_and_marks_unverified_unready(
    tmp_path, monkeypatch
):
    bin_dir, _home = _base_env(tmp_path, monkeypatch)
    log = tmp_path / "probe.log"
    status = tmp_path / "status.txt"
    status.write_text("0", encoding="utf-8")

    def codex_body(login_sleep: float = 0.0) -> str:
        return (
            "import sys, time\n"
            f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1:] == ['--version']:\n"
            "    print('codex-cli 3.0.0')\n"
            "    sys.exit(0)\n"
            "if sys.argv[1:] == ['login', 'status']:\n"
            f"    time.sleep({login_sleep!r})\n"
            f"    sys.exit(int(open({str(status)!r}).read()))\n"
            "sys.exit(2)\n"
        )

    _script(bin_dir, "codex", codex_body())
    _script(bin_dir, "codebuddy", CODEBUDDY_BODY)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv(
        "FACTORLAB_CHANNELS_CATALOG",
        json.dumps({"CODEX": [{"id": "anything", "efforts": ["high"]}]}),
    )
    entries = {entry["provider"]: entry for entry in channels.catalog()}
    codex_entry = entries.get("CODEX")
    assert codex_entry is not None
    profile = _profile(codex_entry, model="anything", effort="")
    assert channels.check(profile) == {"ready": True, "reason": "CONFIGURED"}
    assert channels.check(profile, probe=True) == {
        "ready": True,
        "reason": "READY",
    }
    lines = log.read_text(encoding="utf-8").splitlines()
    assert "login status" in lines
    assert all(line in ("--version", "login status") for line in lines)

    status.write_text("1", encoding="utf-8")
    assert channels.check(profile, probe=True) == {
        "ready": False,
        "reason": "AUTH_MISSING",
    }

    buddy = entries.get("CODEBUDDY")
    assert buddy is not None
    buddy_profile = _profile(buddy)
    assert channels.check(buddy_profile) == {
        "ready": True,
        "reason": "CONFIGURED",
    }
    assert channels.check(buddy_profile, probe=True) == {
        "ready": False,
        "reason": "PROBE_UNVERIFIED",
    }

    tool = _script(tmp_path)
    cfg = tmp_path / "channels.json"
    cfg.write_text(
        json.dumps({"commands": [_command(executable=tool)]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(cfg))
    command = {entry["provider"]: entry for entry in channels.catalog()}.get(
        "MYLOCAL"
    )
    assert command is not None
    assert channels.check(_profile(command), probe=True) == {
        "ready": False,
        "reason": "PROBE_UNVERIFIED",
    }
    monkeypatch.delenv("FACTORLAB_CHANNELS_FILE")

    _script(bin_dir, "codex", codex_body(login_sleep=5))
    codex_entry = {
        entry["provider"]: entry for entry in channels.catalog()
    }.get("CODEX")
    assert codex_entry is not None
    slow_profile = _profile(codex_entry, model="anything", effort="")
    monkeypatch.setattr(channels_cli, "PROBE_TIMEOUT_S", 0.2)
    assert channels.check(slow_profile, probe=True) == {
        "ready": False,
        "reason": "PROBE_TIMEOUT",
    }
