"""The single host switch for model calls: default on, explicit off, demo always off."""

import json
import sys
from pathlib import Path

import pytest

from factorlab.jobs import channels, providers

ENABLED = "FACTORLAB_ENABLE_MODEL_CALLS"
DEMO = "FACTORLAB_DEMO_AGENT_DIRS"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    home = tmp_path / "home"
    empty = tmp_path / "empty-bin"
    home.mkdir()
    empty.mkdir()
    for name in (ENABLED, DEMO, "FACTORLAB_CHANNELS_FILE", "FACTORLAB_CHANNELS_CATALOG",
                 "FACTORLAB_AGENT_BRIDGE", "FACTORLAB_AGENT_EXECUTABLES", "FACTORLAB_HTTP_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setenv("PATH", str(empty))
    return tmp_path


def test_switch_defaults_on_and_only_explicit_one_enables(isolated, monkeypatch):
    assert providers.calls_enabled() is True
    for value, expected in (
        ("1", True), ("0", False), ("", False), ("banana", False),
        ("2", False), ("true", False), (" 1", False), ("1 ", False), ("01", False),
    ):
        monkeypatch.setenv(ENABLED, value)
        assert providers.calls_enabled() is expected, value
    monkeypatch.setenv(ENABLED, "1")
    for demo in ("[]", "invalid", "null", '["/nonexistent"]'):
        monkeypatch.setenv(DEMO, demo)
        assert providers.calls_enabled() is False, demo


def command_profile(root: Path, monkeypatch) -> tuple[dict, Path]:
    exe = root / "合成 命令"
    log = root / "invocation-log"
    exe.write_text(f"""#!{sys.executable}
import json, sys
from pathlib import Path
with open({str(log)!r}, "a") as out:
    print(json.dumps([sys.argv[1:], "called"]), file=out)
print(json.dumps({{"ok": True}}))
""")
    exe.chmod(0o700)
    config = root / "commands.json"
    config.write_text(json.dumps({"commands": [dict(
        provider="LAB", name="Synthetic", executable=str(exe), args=["{model}"],
        models=[dict(id="unit", efforts=["low", "high"])], timeout_s=5)]}))
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(config))
    row = next(item for item in channels.catalog() if item["provider"] == "LAB")
    profile = dict(name="lab", mode="command", provider="LAB", model="unit", effort="high",
                   revision=row["revision"])
    return profile, log


def test_command_channel_allows_by_default_and_disables_without_launch(isolated, monkeypatch):
    profile, log = command_profile(isolated, monkeypatch)
    assert providers.check(profile) == {"ready": True, "reason": "CONFIGURED"}
    assert providers.smoke(profile) == {"ok": True, "ready": True, "reason": "TEST_PASSED"}
    assert len(log.read_text().splitlines()) == 1
    assert json.loads(channels.invoke(profile, "hello")) == {"ok": True}
    assert len(log.read_text().splitlines()) == 2

    before = len(log.read_text().splitlines())
    for value in ("0", "", "banana", "2", "true", " 1"):
        monkeypatch.setenv(ENABLED, value)
        assert providers.calls_enabled() is False
        # Static checks stay passive while the host switch is closed.
        assert providers.check(profile) == {"ready": True, "reason": "CONFIGURED"}
        assert providers.check(profile, probe=True) == {
            "ready": False, "reason": "MODEL_CALLS_DISABLED"}
        assert providers.smoke(profile) == {
            "ok": True, "ready": False, "reason": "MODEL_CALLS_DISABLED"}
        with pytest.raises(ValueError, match="^MODEL_CALLS_DISABLED$"):
            channels.cli_pin(profile)
        with pytest.raises(ValueError, match="^MODEL_CALLS_DISABLED$"):
            channels.invoke(profile, "hello")
        assert len(log.read_text().splitlines()) == before, value

    monkeypatch.setenv(ENABLED, "1")
    assert providers.smoke(profile)["ready"] is True
    assert len(log.read_text().splitlines()) == before + 1

    monkeypatch.setenv(DEMO, json.dumps([str(isolated)]))
    before = len(log.read_text().splitlines())
    assert providers.calls_enabled() is False
    assert providers.smoke(profile)["reason"] == "MODEL_CALLS_DISABLED"
    with pytest.raises(ValueError, match="^MODEL_CALLS_DISABLED$"):
        channels.invoke(profile, "hello")
    assert len(log.read_text().splitlines()) == before


@pytest.mark.parametrize("provider,cli", [("CODEX", "codex"), ("CODEBUDDY", "codebuddy"),
                                          ("CURSOR", "cursor-agent")])
def test_native_clis_metadata_and_zero_process_when_disabled(isolated, monkeypatch, provider, cli):
    folder = isolated / "bin"
    folder.mkdir()
    marker = isolated / "executed"
    entry = folder / cli
    entry.write_text(f"""#!{sys.executable}
import json, sys
from pathlib import Path
Path({str(marker)!r}).write_text("called")
if "--version" in sys.argv:
    print("codex-cli 1.2.3" if {provider!r} == "CODEX" else
          ("2026.12.10-abc" if {provider!r} == "CURSOR" else "1.2.3"))
elif "status" in sys.argv:
    print("Logged in as synthetic")
else:
    if "-o" in sys.argv:
        Path(sys.argv[sys.argv.index("-o") + 1]).write_text('{{"ok":true}}')
    else:
        print('{{"ok":true}}')
""")
    entry.chmod(0o700)
    monkeypatch.setenv("PATH", str(folder))

    def row():
        return next(item for item in channels.catalog() if item["provider"] == provider)

    monkeypatch.delenv(ENABLED, raising=False)
    current = row()
    assert current["agent"]["calls_enabled"] is True
    model = current["models"][0]
    profile = dict(name=cli, mode="cli", provider=provider, model=model["id"],
                   effort=next(iter(model["efforts"]), ""), revision=current["revision"])
    assert providers.smoke(profile) == {"ok": True, "ready": True, "reason": "TEST_PASSED"}
    assert marker.exists()

    marker.unlink()
    for value in ("0", "", "banana", "2"):
        monkeypatch.setenv(ENABLED, value)
        current = row()
        assert current["agent"]["calls_enabled"] is False
        disabled = dict(profile, revision=current["revision"])
        assert providers.check(disabled) == {"ready": True, "reason": "CONFIGURED"}
        assert providers.check(disabled, probe=True) == {
            "ready": False, "reason": "MODEL_CALLS_DISABLED"}
        assert providers.smoke(disabled) == {
            "ok": True, "ready": False, "reason": "MODEL_CALLS_DISABLED"}
        with pytest.raises(ValueError, match="^MODEL_CALLS_DISABLED$"):
            channels.cli_pin(disabled)
        with pytest.raises(ValueError, match="^MODEL_CALLS_DISABLED$"):
            channels.invoke(disabled, '{{"ok": true}}')
        assert not marker.exists(), value

    monkeypatch.setenv(ENABLED, "1")
    monkeypatch.setenv(DEMO, json.dumps([str(folder)]))
    current = row()
    assert current["agent"]["preview"] is True and current["agent"]["calls_enabled"] is False
    preview = dict(profile, revision=current["revision"])
    assert providers.smoke(preview)["reason"] == "MODEL_CALLS_DISABLED"
    assert not marker.exists()
