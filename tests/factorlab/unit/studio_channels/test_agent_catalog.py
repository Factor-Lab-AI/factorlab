"""Additional CLI detections should not take over existing host providers."""
import json

from factorlab.jobs import channels_cli, providers
from test_agent_discovery import host


def test_catalog_recognizes_common_agent_commands_and_their_aliases(host, tmp_path, monkeypatch):
    for command in ("claude","kimi-code","droid","pi","omp","qoder","kiro-cli","vibe","amp","cline","mcode","agy"):
        host("path/"+command)
    rows = {v["provider"]:v for v in providers.catalog()}
    commands = {v["agent"]["command"] for v in rows.values() if v["installed"]}
    assert {"kimi-code","droid","pi","omp","qoder","kiro-cli","vibe","amp","cline","mcode","agy"} <= commands
    assert all(r["agent"]["supported"] and r["agent"]["adapter"] == "unbound"
               for r in rows.values() if r["installed"])
    assert all("executable" not in r for r in rows.values())
    assert str(tmp_path) not in str(rows)
    monkeypatch.setenv("FACTORLAB_HTTP_MODELS", json.dumps({"KIMI":[{"id":"api","efforts":[]}]}))
    config=tmp_path/"local.json"
    config.write_text(json.dumps({"commands":[dict(provider="DROID",name="preserved",executable="/not/here",
                                       args=[],models=[dict(id="pinned",efforts=[])],timeout_s=3)]}))
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(config))
    final=providers.catalog()
    assert [r["mode"] for r in final if r["provider"]=="KIMI"]==["compatible"]
    assert [r["mode"] for r in final if r["provider"]=="DROID"]==["command"]


def test_codex_offline_fallback_yields_to_a_real_catalog_without_rewriting_old_pins(host,tmp_path,monkeypatch):
    host("path/codex")
    first=channels_cli.discover()[0]
    assert first["models"] and first["agent"]["catalog"]=="builtin"
    monkeypatch.setenv("FACTORLAB_AGENT_PATH", str(tmp_path / "dir"))
    host("dir/codebuddy")
    explicit=channels_cli.discover({"CODEX":[{"id":"host","efforts":[]}]})
    assert explicit[0]["models"]==[{"id":"host","efforts":[]}]
    assert explicit[1]["agent"]["source"]=="standard"
    assert first["revision"]!=explicit[0]["revision"]
    folder=tmp_path/"synthetic-codex"
    folder.mkdir()
    (folder/"models_cache.json").write_text(json.dumps({"models":[{"slug":"cache","visibility":"list",
                  "supported_reasoning_levels":[{"effort":"low"}]}]}))
    cached=channels_cli.discover()[0]
    assert cached["models"]==[{"id":"cache","efforts":["low"]}]
    assert cached["agent"]["catalog"]=="cache"
    mixed=channels_cli.discover({"CODEX":[{"id":"another","efforts":[]}]})[0]
    assert mixed["agent"]["catalog"]=="merged"
    assert "another" in {r["id"] for r in mixed["models"]}
