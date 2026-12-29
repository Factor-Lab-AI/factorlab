"""Every published identity must reach a controlled, one-shot executable."""
import json
from pathlib import Path
import sys

import pytest

from factorlab.jobs import channels, providers
from test_agent_discovery import host
from test_orca_catalog import ORCA, catalog


@pytest.fixture
def adapter(host, tmp_path, monkeypatch):
    for _, commands, deps in ORCA.values():
        for command in (commands.split()[0], *deps.split()):
            if not (tmp_path / "path" / command).exists():
                host("path/" + command)
    entry = tmp_path / "single invocation"
    log = tmp_path / "requests"
    script = f"""#!{sys.executable}
from pathlib import Path
import sys,json,os
data=json.load(sys.stdin)
base=Path({str(tmp_path)!r})
with open(base/'requests','a') as f:
    print(json.dumps([sys.argv[1:], data, os.getcwd(), os.getenv("HOME"), os.getenv("OTHER_SECRET")]), file=f)
if (base/'fail').exists():print((base/'fail').read_text())
elif sys.argv[1]=='describe':
    print(json.dumps(dict(agent=data['agent'],binding=data['binding'],version='v1.2')))
else:
    print(json.dumps(dict(ok=True)))
"""
    entry.write_text(script)
    entry.chmod(0o700)
    config={"type":"bridge","executable":str(entry),"bindings":{name:"version-1" for name in ORCA}}
    monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE",json.dumps(config))
    monkeypatch.setenv("OTHER_SECRET","PRIVATE")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    return config, lambda: [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


def profile(row, idx=0):
    model = row["models"][idx]
    return dict(name="selection", mode="cli", provider=row["provider"], revision=row["revision"],
                model=model["id"], effort=next(iter(model["efforts"]),""))


def test_all_orca_identities_execute_through_the_bound_stdio_adapter(adapter,tmp_path,monkeypatch):
    cfg,requests=adapter
    entries=catalog()
    assert {r["agent"]["adapter"] for r in entries.values()} == {"bridge"}
    assert str(tmp_path) not in str(entries) and "version-1" not in str(entries)
    for agent_id, (key, _, _) in ORCA.items():
        p=profile(entries[key])
        providers.validate(p)
        assert providers.check(p)=={"ready":True,"reason":"CONFIGURED"}
    assert not requests()
    for agent_id,(key,_,_) in ORCA.items():
        p=profile(entries[key])
        assert providers.smoke(p)["reason"]=="TEST_PASSED"
        first,last=requests()[-2:]
        assert first[0] == ["describe"] and last[0] == ["invoke"]
        assert first[1]["agent"]==last[1]["agent"]==agent_id
        expected=p["model"] if p["model"]!="@agent-default" else None
        assert last[1]["model"] == expected and last[1]["effort"]==p["effort"]
        assert last[1]["binding"]=="version-1"
        assert last[1]["input"]["allowed_params"]=={"ok":{"type":"bool"}}
        assert not Path(last[2]).exists() and last[3]!=str(tmp_path) and not last[4]
    assert len(requests())==2*47
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS",json.dumps([str(tmp_path/"path")]))
    assert not any(r["agent"]["adapter"]=="bridge" for r in catalog().values())
    assert providers.smoke(p)["reason"]=="MODEL_CALLS_DISABLED"
    assert len(requests())==2*47


def test_wrong_identity_or_capability_blocks_before_any_inference(adapter,tmp_path,monkeypatch):
    cfg,requests=adapter
    entries=catalog()
    selected=profile(entries["AIDER"])
    assert entries["AIDER"]["agent"].get("adapter")=="bridge"
    assert providers.check(selected,probe=True)["reason"]=="PROBE_UNVERIFIED"
    assert len(providers.endpoint_pin(selected))==64
    marker=tmp_path/"fail"
    for response in ({"agent":"codex","version":"v1.2","binding":"version-1"},
                     {"agent":"aider","version":"1.2","binding":"changed"},
                     {"agent":"aider","version":"127.0.0.1","binding":"version-1"},
                     {"agent":"aider","version":None,"binding":"version-1"}):
        marker.write_text(json.dumps(response))
        assert providers.smoke(selected)["reason"]=="CHANNEL_REVISION_STALE"
    assert all(item[0]==["describe"] for item in requests())
    previous=len(requests())
    cfg["bindings"]["aider"]="replacement"
    monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE", json.dumps(cfg))
    assert providers.smoke(selected)["reason"]=="CHANNEL_REVISION_STALE"
    assert entries["PI"]["revision"]==catalog()["PI"]["revision"]
    exe=Path(cfg["executable"])
    exe.write_text("changed program")
    assert providers.smoke(profile(entries["PI"]))["reason"]=="CHANNEL_REVISION_STALE"
    assert len(requests())==previous


def test_only_an_explicit_agent_binding_may_run(adapter,tmp_path,monkeypatch):
    cfg,requests=adapter
    for value in [None,{},[],dict(cfg,type="bogus"), dict(cfg,executable="relative"),
                  dict(cfg,executable=str(tmp_path)),dict(cfg,bindings={"unknown":"id"}),
                  dict(cfg,bindings={"aider":"../private"}),dict(cfg,bindings={"aider":1}),
                  dict(cfg,bindings={"aider":"a"},argv=["unwanted"]),dict(cfg,bindings=[]),
                  dict(cfg,bindings={"codex":"onlyone"})]:
        monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE",json.dumps(value))
        r=catalog()["AIDER"]
        assert r["agent"].get("adapter")=="unbound"
        p=profile(r)
        assert providers.smoke(p)["reason"]=="CHANNEL_ADAPTER_REQUIRED"
        assert providers.check(p,probe=True)["reason"]=="CHANNEL_ADAPTER_REQUIRED"
    assert not requests()
