"""Independent command matrix from the public Orca v1.4.322 agent picker."""
import json

from factorlab.jobs import providers
from test_agent_discovery import host

# Kept independent of runtime registration. Extra backwards-compatible aliases are tested separately.
ORCA = {
    "claude": ("CLAUDE", "claude", ""),
    "claude-agent-teams": ("CLAUDE_AGENT_TEAMS", "orca orca-dev orca-ide", "claude"),
    "codebuddy": ("CODEBUDDY", "codebuddy cbc", ""),
    "openclaude": ("OPENCLAUDE", "openclaude", ""),
    "codex": ("CODEX", "codex", ""),
    "autohand": ("AUTOHAND", "autohand", ""),
    "ante": ("ANTE", "ante", ""),
    "trae": ("TRAE", "traecli", ""),
    "opencode": ("OPENCODE", "opencode", ""),
    "opencode2": ("OPENCODE2", "opencode2", ""),
    "mimo-code": ("MIMO", "mimo", ""),
    "minimax-code": ("MINIMAX", "mcode", ""),
    "pi": ("PI", "pi", ""),
    "omp": ("OMP", "omp", ""),
    "prime-agent": ("PRIME", "prime-agent", ""),
    "qoder": ("QODER", "qodercli qoder", ""),
    "qoder-cn": ("QODER_CN", "qoderclicn qodercn", ""),
    "gemini": ("GEMINI", "gemini", ""),
    "antigravity": ("ANTIGRAVITY", "agy", ""),
    "aider": ("AIDER", "aider", ""),
    "goose": ("GOOSE", "goose", ""),
    "amp": ("AMP", "amp", ""),
    "kilo": ("KILO", "kilo", ""),
    "kiro": ("KIRO", "kiro-cli", ""),
    "crush": ("CRUSH", "crush", ""),
    "aug": ("AUGGIE", "auggie", ""),
    "cline": ("CLINE", "cline", ""),
    "freebuff": ("FREEBUFF", "freebuff", ""),
    "codebuff": ("CODEBUFF", "codebuff", ""),
    "command-code": ("COMMAND_CODE", "command-code", ""),
    "continue": ("CONTINUE", "cn", ""),
    "cursor": ("CURSOR", "cursor-agent", ""),
    "droid": ("DROID", "droid", ""),
    "kimi": ("KIMI", "kimi kimi-code", ""),
    "mistral-vibe": ("MISTRAL", "vibe mistral-vibe", ""),
    "qwen-code": ("QWEN", "qwen", ""),
    "rovo": ("ROVO", "acli", ""),
    "hermes": ("HERMES", "hermes", ""),
    "openclaw": ("OPENCLAW", "openclaw", ""),
    "copilot": ("COPILOT", "copilot", ""),
    "grok": ("GROK", "grok", ""),
    "muse": ("MUSE", "muse", ""),
    "dsh": ("DSH", "dsh-tui dst", "dsh"),
    "zcode": ("ZCODE", "zcode", ""),
    "devin": ("DEVIN", "devin", ""),
    "jcode": ("JCODE", "jcode", ""),
    "reasonix": ("REASONIX", "reasonix", ""),
}


def catalog():
    return {row["provider"]: row for row in providers.catalog() if row["mode"] == "cli"}


def test_all_published_orca_identities_and_compound_requirements(host, monkeypatch):
    first = catalog()
    assert {r["agent"].get("orca_id") for r in first.values()} == set(ORCA)
    assert len(first) == 47 and not any(r["installed"] for r in first.values())
    assert first["CLAUDE_AGENT_TEAMS"]["agent"]["source"] == "missing"
    tools = {names.split()[0] for _, names, _ in ORCA.values()}
    binaries = {key: host("path/" + key) for key in tools}
    entries = catalog()
    assert not entries["DSH"]["installed"]
    dsh = host("path/dsh")
    all_entries = catalog()
    for name, (provider, names, needs) in ORCA.items():
        row = all_entries[provider]
        assert row["agent"]["orca_id"] == name
        assert row["installed"] and row["agent"]["command"] == names.split()[0]
    assert all(r["auth"] == "unknown" for r in all_entries.values())
    binaries["claude"].unlink()
    assert not catalog()["CLAUDE_AGENT_TEAMS"]["installed"]
    host("path/claude")
    assert catalog()["CLAUDE_AGENT_TEAMS"]["revision"] != all_entries["CLAUDE_AGENT_TEAMS"]["revision"]
    dsh.chmod(0o600)
    assert not catalog()["DSH"]["installed"]


def test_orca_aliases_require_usable_dependencies(host, monkeypatch):
    host("path/claude")
    host("path/dsh")
    for name, (provider, names, _) in ORCA.items():
        for alias in names.split()[1:]:
            exe = host("path/" + alias)
            listed = catalog()
            assert provider in listed
            channel = listed[provider]
            assert channel["installed"] and channel["agent"]["command"] == alias
            exe.unlink()
    host("path/orca")
    monkeypatch.setenv("FACTORLAB_AGENT_EXECUTABLES", json.dumps({"CLAUDE":"/no/such/cli"}))
    assert not catalog()["CLAUDE_AGENT_TEAMS"]["installed"]
    monkeypatch.setenv("WSL_DISTRO_NAME", "test")
    monkeypatch.delenv("FACTORLAB_AGENT_EXECUTABLES")
    assert not catalog()["CLAUDE_AGENT_TEAMS"]["installed"]


def test_offline_options_are_configurable_and_defaults_are_not_fake_models(host, tmp_path, monkeypatch):
    for _, commands, _ in ORCA.values():
        host("path/" + commands.split()[0])
    host("path/dsh")
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", json.dumps([str(tmp_path / "path")]))
    rows = catalog()
    codex = {item["id"]: item["efforts"] for item in rows["CODEX"]["models"]}
    assert {"gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5", "gpt-5.2-codex"} <= codex.keys()
    assert "ultra" in codex["gpt-5.6-sol"] and "ultra" not in codex["gpt-5.5"]
    assert rows["CURSOR"]["models"][0] == {"id":"auto","efforts":[]}
    assert any(m["id"] == "gpt-5.3-codex" and "high" in m["efforts"] for m in rows["CURSOR"]["models"])
    assert rows["AIDER"]["models"] == [{"id":"@agent-default","efforts":[]}]
    assert rows["AIDER"]["agent"]["catalog"] == "default"
    assert {"opus","sonnet","haiku"} <= {i["id"] for i in rows["CLAUDE"]["models"]}
    assert rows["CODEBUDDY"]["models"] and "balanced-model" in {m["id"] for m in rows["CODEBUDDY"]["models"]}
    assert "gemini-2.5-pro" in {m["id"] for m in rows["GEMINI"]["models"]}
    assert "grok-4.7" in {m["id"] for m in rows["GROK"]["models"]}
    for provider, entry in rows.items():
        agent = entry["agent"]
        assert agent["supported"] and agent["preview"] and not agent["calls_enabled"]
        assert agent["adapter"] == ("native" if provider in {"CODEX", "CURSOR", "CODEBUDDY"} else "unbound")
        assert entry["installed"] and entry["models"]
        for model in entry["models"]:
            data = dict(provider=provider, model=model["id"], effort="", mode="cli", revision=entry["revision"])
            providers.validate(data)
    assert [r["provider"] for r in rows.values()][:5] == ["CODEX","CODEBUDDY","CLAUDE","CLAUDE_AGENT_TEAMS","OPENCLAUDE"]


def test_orca_snapshot_replaces_offline_rows_including_empty_and_removed_models(host, monkeypatch, tmp_path):
    import pytest
    host("path/codex")
    host("path/cursor-agent")
    host("path/claude")
    file = tmp_path / "menu.json"
    agents = {
        "codex": [{"id": "only-1", "efforts": ["high"]}, {"id": "only-2", "efforts": []},
                  {"id": "new-v3", "efforts": ["medium", "max", "ultra"]}],
        "cursor": [{"id": "another", "efforts": []}],
        "claude": [{"id": "family/opus[1m]", "efforts": ["high"]}],
        "copilot": [],
    }
    file.write_text(json.dumps(dict(version=1, agents=agents)))
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG", str(file))
    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG", json.dumps({"CODEX":[dict(id="removed",efforts=[])]}))
    rows = catalog()
    assert rows["CODEX"]["models"] == agents["codex"]
    assert rows["CURSOR"]["models"] == agents["cursor"]
    assert rows["CODEX"]["agent"]["catalog"] == "orca"
    assert rows["COPILOT"]["models"] == [] and rows["COPILOT"]["agent"]["catalog"] == "empty"
    assert rows["GEMINI"]["agent"]["catalog"] == "builtin"
    assert catalog()["CODEX"]["revision"] == rows["CODEX"]["revision"]
    prof = dict(mode="cli",provider="CODEX",revision=rows["CODEX"]["revision"],model="new-v3",effort="ultra")
    providers.validate(prof)
    providers.validate(dict(prof,provider="CLAUDE",revision=rows["CLAUDE"]["revision"],
                            model="family/opus[1m]",effort="high"))
    with pytest.raises(ValueError, match="^CHANNEL_EFFORT_UNAVAILABLE$"):
        providers.validate(dict(prof, model="only-1"))
    with pytest.raises(ValueError, match="^CHANNEL_MODEL_UNAVAILABLE$"):
        providers.validate(dict(prof, model="removed", effort=""))
    agents["codex"].pop()
    file.write_text(json.dumps(dict(version=1, agents=agents), indent=2))
    changed = catalog()
    assert changed["CODEX"]["revision"] != prof["revision"]
    assert changed["CURSOR"]["revision"] == rows["CURSOR"]["revision"]
    with pytest.raises(ValueError, match="^CHANNEL_REVISION_STALE$"):
        providers.validate(prof)
    agents["codex"] = []
    file.write_text(json.dumps(dict(version=1,agents=agents)))
    assert catalog()["CODEX"]["models"] == []
    file.unlink()
    assert catalog()["CODEX"]["agent"]["catalog"] == "invalid"
    assert providers.check(prof) == {"ready":False, "reason":"CHANNEL_CATALOG_INVALID"}


def test_untrusted_snapshots_never_leak_or_fall_back(host, monkeypatch, tmp_path):
    host("path/codex")
    file = tmp_path / "menu"
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG", str(file))
    for body in (
        "x" * (1024*1024+1), "[]", "{}", '{"agents":{},"agents":{},"version":1}',
        '{"agents":{},"version":true}', '{"version":2,"agents":{}}',
        '{"version":1,"agents":{"unlisted":[]}}','{"version":1,"agents":{"codex":"x"}}',
        '{"version":1,"agents":{},"command":"PRIVATE"}',
        '{"version":1,"agents":{"codex":[{"id":"bad","efforts":[1]}]}}',
    ):
        file.write_text(body)
        row = catalog()["CODEX"]
        assert row["agent"]["catalog"] == "invalid" and row["models"] == []
        assert "PRIVATE" not in json.dumps(row)
    file.write_bytes(b"\xff")
    assert catalog()["CODEX"]["models"] == []
    file.write_text(json.dumps({"version":1,"agents":{"codex":[]}}))
    link = tmp_path / "link"
    link.symlink_to(file)
    for item in (link,tmp_path,"relative-file"):
        monkeypatch.setenv("FACTORLAB_ORCA_CATALOG",str(item))
        assert catalog()["CODEX"]["agent"]["catalog"] == "invalid"
    for bad in ("../PRIVATE", "https://PRIVATE", "x/../key", "sk-secretsecretsecret",
                "/Users/a/b", "user@site", "--flag", "@agent-default", "file:/tmp"):
        monkeypatch.setenv("FACTORLAB_ORCA_CATALOG",str(file))
        file.write_text(json.dumps({"version":1,"agents":{"codex":[dict(id=bad,efforts=[])]}}))
        assert catalog()["CODEX"]["agent"]["catalog"] == "invalid"


def test_malformed_legacy_catalog_does_not_expose_a_new_builtin_as_current(host, monkeypatch, tmp_path):
    host("path/codex")
    host("path/cursor-agent")
    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG", "{broken")
    rows = catalog()
    assert rows["CODEX"]["models"] == [] and rows["CODEX"]["agent"]["catalog"] == "invalid"
    assert rows["CURSOR"]["models"] == []
    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG", '{"CODEX":[]}')
    assert catalog()["CODEX"]["agent"]["catalog"] == "empty"
    assert catalog()["CURSOR"]["models"][0]["id"] == "auto"
    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG", '{"CODEX":[],"CODEX":[]}')
    assert catalog()["CODEX"]["agent"]["catalog"] == "invalid"
    available = tmp_path/"orca.json"
    available.write_text(json.dumps({"version":1,"agents":{"codex":[{"id":"via-orca","efforts":[]}]}}))
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG",str(available))
    assert catalog()["CODEX"]["models"] == [{"id":"via-orca","efforts":[]}]


def test_copied_snippet_round_trips_a_qualified_model_with_context_suffix(host, tmp_path, monkeypatch):
    from factorlab.jobs import call_log_rules, channels_config
    command=host("path/relay")
    marker=tmp_path/"commands"
    wanted="anthropic/claude-sonnet-4:latest[1m]"
    spec=dict(provider="MYLOCAL",name="local",executable=str(command),args=["--model","{model}"],
              models=[dict(id=wanted,efforts=["high"])],timeout_s=30)
    marker.write_text(json.dumps({"commands":[spec]}))
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE",str(marker))
    records={r["provider"]:r for r in providers.catalog()}
    assert "MYLOCAL" in records
    record=records["MYLOCAL"]
    p=dict(id="p",mode="command",name="local",provider="MYLOCAL",model=wanted,effort="high",
           revision=record["revision"])
    providers.validate(p)
    assert providers.check(p)["ready"]
    assert channels_config.render_args(spec["args"],wanted,"high")==["--model",wanted]
    assert call_log_rules.parse_profile(p)["model"]==wanted
    for bad in ("name[]","name[abc]","name[1m]tail","name[1m][2m]","@agent-default","a"*126+"[1m]"):
        spec["models"][0]["id"]=bad
        marker.write_text(json.dumps(dict(commands=[spec])))
        assert all(r["provider"]!="MYLOCAL" for r in providers.catalog())
