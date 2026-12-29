"""Unit tests for restricted command and CLI invocation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from factorlab.jobs import channels, channels_cli

_SENTINEL = object()


def _script(tmp_path, name: str, body: str, mode: int = 0o755) -> str:
    path = tmp_path / name
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(mode)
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
    monkeypatch.delenv("CHANNELS_SECRET", raising=False)
    return bin_dir, home


def _error(call):
    try:
        call()
    except ValueError as exc:
        return str(exc)
    raise AssertionError("expected ValueError")


COMMAND_BODY = (
    "import json, os, sys, time\n"
    "mode_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mode.txt')\n"
    "mode = open(mode_path, encoding='utf-8').read().strip()\n"
    "raw = sys.stdin.read()\n"
    "if mode == 'fail':\n"
    "    sys.stderr.write('boom')\n"
    "    sys.exit(7)\n"
    "if mode == 'empty':\n"
    "    sys.exit(0)\n"
    "if mode == 'badjson':\n"
    "    sys.stdout.write('not json')\n"
    "    sys.exit(0)\n"
    "if mode == 'list':\n"
    "    sys.stdout.write('[1, 2]')\n"
    "    sys.exit(0)\n"
    "if mode == 'dupe':\n"
    "    sys.stdout.write('{\"a\":1,\"a\":2}')\n"
    "    sys.exit(0)\n"
    "if mode == 'large':\n"
    "    sys.stdout.write('x' * 300000)\n"
    "    sys.exit(0)\n"
    "if mode == 'sleep':\n"
    "    time.sleep(5)\n"
    "    sys.exit(0)\n"
    "sys.stdout.write(json.dumps({\n"
    "    'prompt': raw,\n"
    "    'args': sys.argv[1:],\n"
    "    'cwd': os.getcwd(),\n"
    "    'home': os.environ.get('HOME'),\n"
    "    'tmp': os.environ.get('TMPDIR'),\n"
    "    'secret': os.environ.get('CHANNELS_SECRET'),\n"
    "}))\n"
)


def test_invoke_command_protocol_errors_and_isolation(tmp_path, monkeypatch):
    bin_dir, home = _base_env(tmp_path, monkeypatch)
    tool = _script(tmp_path, "tool.py", COMMAND_BODY)
    mode_file = tmp_path / "mode.txt"
    mode_file.write_text("ok", encoding="utf-8")
    cfg = tmp_path / "channels.json"
    cfg.write_text(
        json.dumps(
            {
                "commands": [
                    {
                        "provider": "MYLOCAL",
                        "name": "本机",
                        "executable": tool,
                        "args": [
                            "--model",
                            "{model}",
                            "--effort",
                            "{effort}",
                        ],
                        "models": [
                            {"id": "qwen", "efforts": ["low", "high"]}
                        ],
                        "timeout_s": 1,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(cfg))
    monkeypatch.setenv("CHANNELS_SECRET", "top-secret")
    entry = {
        entry["provider"]: entry for entry in channels.catalog()
    }.get("MYLOCAL")
    assert entry is not None
    profile = {
        "mode": "command",
        "provider": "MYLOCAL",
        "model": "qwen",
        "effort": "high",
        "revision": entry["revision"],
    }
    prompt = '{"message": "hello"}'
    text = channels.invoke(profile, prompt)
    assert isinstance(text, str) and text.strip()
    result = json.loads(text)
    assert result["prompt"] == prompt
    assert result["args"] == ["--model", "qwen", "--effort", "high"]
    assert result["secret"] is None
    assert result["home"] != str(home)
    assert result["cwd"] != str(Path.cwd())
    assert Path(result["cwd"]).is_absolute()
    assert Path(result["cwd"]).exists() is False
    assert Path(result["home"]).exists() is False
    assert Path(result["tmp"]).exists() is False

    default_effort = {**profile, "effort": ""}
    default_result = json.loads(channels.invoke(default_effort, prompt))
    assert default_result["args"] == ["--model", "qwen"]

    for bad_prompt in ("", None, 7, ["x"], "x" * (32 * 1024 + 1)):
        assert _error(
            lambda p=bad_prompt: channels.invoke(profile, p)
        ) == "CHANNEL_PROMPT_INVALID"

    for mode, code in [
        ("fail", "CHANNEL_EXIT_FAILED"),
        ("empty", "CHANNEL_EMPTY_RESPONSE"),
        ("badjson", "CHANNEL_OUTPUT_INVALID"),
        ("list", "CHANNEL_OUTPUT_INVALID"),
        ("dupe", "CHANNEL_OUTPUT_INVALID"),
        ("large", "CHANNEL_OUTPUT_TOO_LARGE"),
        ("sleep", "CHANNEL_TIMEOUT"),
    ]:
        mode_file.write_text(mode, encoding="utf-8")
        assert _error(lambda: channels.invoke(profile, prompt)) == code

    mode_file.write_text("ok", encoding="utf-8")
    Path(tool).write_text(
        Path(tool).read_text(encoding="utf-8") + "\n# drift\n",
        encoding="utf-8",
    )
    assert _error(lambda: channels.invoke(profile, prompt)) == (
        "CHANNEL_REVISION_STALE"
    )


def _codex_body(log: Path, mode: Path) -> str:
    return (
        "import json, os, sys, time\n"
        f"LOG = {str(log)!r}\n"
        f"MODE = {str(mode)!r}\n"
        "if sys.argv[1:] == ['--version']:\n"
        "    print('codex-cli 4.5.6')\n"
        "    sys.exit(0)\n"
        "if len(sys.argv) > 1 and sys.argv[1] == 'exec':\n"
        "    data = sys.stdin.read()\n"
        "    with open(LOG, 'a', encoding='utf-8') as handle:\n"
        "        handle.write(json.dumps({\n"
        "            'argv': sys.argv[1:], 'stdin': data, 'cwd': os.getcwd(),\n"
        "            'home': os.environ.get('HOME'), 'tmp': os.environ.get('TMPDIR'),\n"
        "            'secret': os.environ.get('CHANNELS_SECRET'),\n"
        "        }) + '\\n')\n"
        "    mode = open(MODE, encoding='utf-8').read().strip()\n"
        "    args = sys.argv[1:]\n"
        "    out = args[args.index('-o') + 1] if '-o' in args else ''\n"
        "    if mode == 'fail':\n"
        "        sys.stderr.write('fail')\n"
        "        sys.exit(3)\n"
        "    if mode == 'sleep':\n"
        "        time.sleep(5)\n"
        "        sys.exit(0)\n"
        "    if mode == 'empty':\n"
        "        open(out, 'w', encoding='utf-8').write('')\n"
        "        sys.exit(0)\n"
        "    if mode == 'missing':\n"
        "        sys.exit(0)\n"
        "    if mode == 'badutf8':\n"
        "        open(out, 'wb').write(b'\\xff\\xfe')\n"
        "        sys.exit(0)\n"
        "    if mode == 'large':\n"
        "        open(out, 'w', encoding='utf-8').write('x' * 300000)\n"
        "        sys.exit(0)\n"
        "    if mode == 'stdoutlarge':\n"
        "        open(out, 'w', encoding='utf-8').write('{\"ok\": true}')\n"
        "        sys.stdout.write('y' * 300000)\n"
        "        sys.exit(0)\n"
        "    open(out, 'w', encoding='utf-8').write('{\"approve\": true}\\n')\n"
        "    sys.exit(0)\n"
        "sys.exit(2)\n"
    )


def test_invoke_codex_flags_protocol_and_errors(tmp_path, monkeypatch):
    bin_dir, home = _base_env(tmp_path, monkeypatch)
    log = tmp_path / "codex.log"
    mode = tmp_path / "codex_mode.txt"
    mode.write_text("ok", encoding="utf-8")
    script = _script(bin_dir, "codex", _codex_body(log, mode))
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("CHANNELS_SECRET", "top-secret")
    monkeypatch.setenv(
        "FACTORLAB_CHANNELS_CATALOG",
        json.dumps({"CODEX": [{"id": "m1", "efforts": ["low", "high"]}]}),
    )
    entry = {
        entry["provider"]: entry for entry in channels.catalog()
    }.get("CODEX")
    assert entry is not None and entry["installed"] is True
    profile = {
        "id": "p1",
        "name": "Codex",
        "mode": "cli",
        "provider": "CODEX",
        "model": "m1",
        "effort": "high",
        "revision": entry["revision"],
    }
    prompt = '{"task": "propose"}'
    assert channels.invoke(profile, prompt) == '{"approve": true}'
    record = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    argv = record["argv"]
    assert argv[0] == "exec"
    assert argv[-1] == "-"
    assert argv[argv.index("--model") + 1] == "m1"
    options = {argv[i+1] for i,value in enumerate(argv) if value == "-c"}
    assert 'model_reasoning_effort="high"' in options
    assert not {"--effort","--no-subagents","--web-search"} & set(argv)
    assert argv[argv.index("--sandbox") + 1] == "read-only"
    assert 'web_search="disabled"' in options and 'mcp_servers={}' in options
    for flag in (
        "--ignore-user-config",
        "--ignore-rules",
        "--skip-git-repo-check",
        "--ephemeral",
    ):
        assert flag in argv
    for feature in ("multi_agent", "shell_tool", "unified_exec", "shell_snapshot",
                    "browser_use", "computer_use", "in_app_browser", "apps"):
        assert f"features.{feature}=false" in options
    workdir = Path(argv[argv.index("-C") + 1])
    assert workdir.is_absolute()
    assert str(workdir) != str(Path.cwd())
    assert workdir.exists() is False
    assert "-o" in argv
    assert record["stdin"] == prompt
    assert record["secret"] is None
    assert record["home"] == str(home)
    assert record["cwd"] == str(workdir)
    assert record["tmp"] != str(workdir)
    assert Path(record["tmp"]).exists() is False

    default_effort = {**profile, "effort": ""}
    assert json.loads(channels.invoke(default_effort, prompt)) == {
        "approve": True
    }
    second = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert "--effort" not in second["argv"]
    assert not any(a.startswith("model_reasoning_effort=") for a in second["argv"])

    for mode_name, code in [
        ("fail", "CHANNEL_EXIT_FAILED"),
        ("empty", "CHANNEL_EMPTY_RESPONSE"),
        ("missing", "CHANNEL_OUTPUT_INVALID"),
        ("badutf8", "CHANNEL_OUTPUT_INVALID"),
        ("large", "CHANNEL_OUTPUT_TOO_LARGE"),
        ("stdoutlarge", "CHANNEL_OUTPUT_TOO_LARGE"),
    ]:
        mode.write_text(mode_name, encoding="utf-8")
        assert _error(lambda: channels.invoke(profile, prompt)) == code

    mode.write_text("sleep", encoding="utf-8")
    monkeypatch.setattr(channels_cli, "CLI_TIMEOUT_S", 0.3)
    assert _error(lambda: channels.invoke(profile, prompt)) == "CHANNEL_TIMEOUT"
    monkeypatch.setattr(channels_cli, "CLI_TIMEOUT_S", 120.0)

    mode.write_text("ok", encoding="utf-8")
    Path(script).write_text(
        Path(script).read_text(encoding="utf-8") + "\n# drift\n",
        encoding="utf-8",
    )
    assert _error(lambda: channels.invoke(profile, prompt)) == (
        "CHANNEL_REVISION_STALE"
    )


def _codebuddy_body(log: Path, mode: Path) -> str:
    return (
        "import json, os, sys, time\n"
        f"LOG = {str(log)!r}\n"
        f"MODE = {str(mode)!r}\n"
        "if sys.argv[1:] == ['--version']:\n"
        "    print('2.191.6')\n"
        "    sys.exit(0)\n"
        "data = sys.stdin.read()\n"
        "with open(LOG, 'a', encoding='utf-8') as handle:\n"
        "    handle.write(json.dumps({\n"
        "        'argv': sys.argv[1:], 'stdin': data, 'cwd': os.getcwd(),\n"
        "        'home': os.environ.get('HOME'), 'tmp': os.environ.get('TMPDIR'),\n"
        "        'secret': os.environ.get('CHANNELS_SECRET'),\n"
        "    }) + '\\n')\n"
        "mode = open(MODE, encoding='utf-8').read().strip()\n"
        "if mode == 'fail':\n"
        "    sys.stderr.write('fail')\n"
        "    sys.exit(4)\n"
        "if mode == 'sleep':\n"
        "    time.sleep(5)\n"
        "    sys.exit(0)\n"
        "if mode == 'empty':\n"
        "    sys.exit(0)\n"
        "if mode == 'badutf8':\n"
        "    sys.stdout.buffer.write(b'\\xff\\xfe')\n"
        "    sys.exit(0)\n"
        "if mode == 'large':\n"
        "    sys.stdout.write('x' * 300000)\n"
        "    sys.exit(0)\n"
        "sys.stdout.write('{\"approve\": true}\\n')\n"
        "sys.exit(0)\n"
    )


def test_invoke_codebuddy_flags_protocol_and_errors(tmp_path, monkeypatch):
    bin_dir, home = _base_env(tmp_path, monkeypatch)
    log = tmp_path / "buddy.log"
    mode = tmp_path / "buddy_mode.txt"
    mode.write_text("ok", encoding="utf-8")
    script = _script(bin_dir, "codebuddy", _codebuddy_body(log, mode))
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("CHANNELS_SECRET", "top-secret")
    monkeypatch.setenv(
        "FACTORLAB_CHANNELS_CATALOG",
        json.dumps(
            {"CODEBUDDY": [{"id": "buddy-model", "efforts": ["high"]}]}
        ),
    )
    entry = {
        entry["provider"]: entry for entry in channels.catalog()
    }.get("CODEBUDDY")
    assert entry is not None and entry["installed"] is True
    profile = {
        "mode": "cli",
        "provider": "CODEBUDDY",
        "model": "buddy-model",
        "effort": "high",
        "revision": entry["revision"],
    }
    prompt = '{"task": "propose"}'
    assert channels.invoke(profile, prompt) == '{"approve": true}'
    record = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    argv = record["argv"]
    assert "--print" in argv
    assert argv[argv.index("--output-format") + 1] == "text"
    assert "--input-format" in argv
    assert argv[argv.index("--input-format") + 1] == "text"
    tools_index = argv.index("--tools")
    assert argv[tools_index + 1] == ""
    assert "--no-session-persistence" in argv
    assert "--strict-mcp-config" in argv
    assert argv[argv.index("--mcp-config") + 1] == '{"mcpServers":{}}'
    assert argv[argv.index("--model") + 1] == "buddy-model"
    assert argv[argv.index("--effort") + 1] == "high"
    assert argv[argv.index("--max-turns") + 1] == "1"
    assert prompt not in argv
    assert all(prompt not in arg for arg in argv)
    assert record["stdin"] == prompt
    assert record["secret"] is None
    assert record["home"] == str(home)
    assert record["cwd"] != str(Path.cwd())
    assert Path(record["cwd"]).is_absolute()
    assert Path(record["cwd"]).exists() is False
    assert record["tmp"] != record["cwd"]
    assert Path(record["tmp"]).exists() is False

    default_effort = {**profile, "effort": ""}
    assert json.loads(channels.invoke(default_effort, prompt)) == {
        "approve": True
    }
    second = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert "--effort" not in second["argv"]
    assert second["stdin"] == prompt
    assert all(prompt not in arg for arg in second["argv"])

    for mode_name, code in [
        ("fail", "CHANNEL_EXIT_FAILED"),
        ("empty", "CHANNEL_EMPTY_RESPONSE"),
        ("badutf8", "CHANNEL_OUTPUT_INVALID"),
        ("large", "CHANNEL_OUTPUT_TOO_LARGE"),
    ]:
        mode.write_text(mode_name, encoding="utf-8")
        assert _error(lambda: channels.invoke(profile, prompt)) == code

    mode.write_text("sleep", encoding="utf-8")
    monkeypatch.setattr(channels_cli, "CLI_TIMEOUT_S", 0.3)
    assert _error(lambda: channels.invoke(profile, prompt)) == "CHANNEL_TIMEOUT"
    monkeypatch.setattr(channels_cli, "CLI_TIMEOUT_S", 120.0)

    mode.write_text("ok", encoding="utf-8")
    Path(script).write_text(
        Path(script).read_text(encoding="utf-8") + "\n# drift\n",
        encoding="utf-8",
    )
    assert _error(lambda: channels.invoke(profile, prompt)) == (
        "CHANNEL_REVISION_STALE"
    )
