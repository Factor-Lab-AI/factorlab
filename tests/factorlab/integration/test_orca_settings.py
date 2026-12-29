"""The user's choice is distinct from effective execution capability."""
import json

from test_project_studio import job, original, send, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team
from test_agent_settings import agents, catalog, payload


def save(c, key, model_id, cmd):
    r = catalog(c)[key]
    p = dict(provider=key,name=key,mode="cli",revision=r["revision"],model=model_id,effort="")
    return send(c, p, "save", "profiles", cmd)["id"]


def test_unbound_agents_keep_explicit_defaults_without_pretending_to_execute(agents,monkeypatch):
    c=agents.c
    key="COPILOT"
    pid=save(c,key,"@agent-default","generic")
    cmd={"profile_id":pid}
    assert send(c,cmd,"check","team","status")["reason"] == "CHANNEL_ADAPTER_REQUIRED"
    send(c,payload(c,key),"default","agents","pick")
    send(c,payload(c,key,model="@agent-default",effort=""),"defaults","agents","config")
    chosen=catalog(c)[key]["agent"]
    assert chosen["model"]=="@agent-default" and chosen["is_default"]
    assert send(c,payload(c,key,model="@agent-default",effort="high"),"defaults","agents",
                "bad",422)["code"]=="CHANNEL_EFFORT_UNAVAILABLE"
    config=job(design=team(researcher=pid),confirm_calls=True)
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","0")
    assert send(c,config,key="off",status=422)["code"]=="MODEL_CALLS_DISABLED"
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    for action in ("test","probe"):
        assert send(c,cmd,action,"team",action)["reason"]=="CHANNEL_ADAPTER_REQUIRED"
    assert send(c,config,key="on",status=422)["code"]=="CHANNEL_ADAPTER_REQUIRED"
    send(c,payload(c,key,model="",effort=""),"defaults","agents","reset")
    assert catalog(c)[key]["agent"]["model"]==""
    assert c.get("/api/studio/jobs").json()==[]
    assert c.get("/api/studio/team").json()["researcher"]==""
    assert not agents.calls()


def test_combined_entry_obeys_both_switches_while_retaining_its_own_identity(agents):
    c=agents.c
    for k in ("claude","orca"):
        cli=agents.bin/k
        cli.write_text("#!/bin/sh\nexit 17\n")
        cli.chmod(0o700)
    group="CLAUDE_AGENT_TEAMS"
    pid=save(c,group,"@agent-default","team-agent")
    send(c,payload(c,group),"default","agents","primary")
    send(c,payload(c,"CLAUDE",enabled=False),"enable","agents","off")
    first=catalog(c)
    assert not first[group]["agent"]["enabled"]
    assert not first[group]["agent"]["preferred"] and first["CODEX"]["agent"]["is_default"]
    assert send(c,payload(c,group),"default","agents","no",422)["code"]=="AGENT_DISABLED"
    assert send(c,payload(c,group,enabled=True),"enable","agents","no2",422)["code"]=="AGENT_DISABLED"
    assert send(c,{"profile_id":pid},"check","team","test-group")["reason"]=="AGENT_DISABLED"
    send(c,payload(c,"CLAUDE",enabled=True),"enable","agents","on")
    assert catalog(c)[group]["agent"]["enabled"]
    send(c,payload(c,group,enabled=False),"enable","agents","off-group")
    assert catalog(c)["CLAUDE"]["agent"]["enabled"]


def test_cannot_save_or_retarget_an_invalid_snapshot(agents,monkeypatch):
    c=agents.c
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG",str(agents.bin/"missing"))
    assert catalog(c)["CODEX"]["agent"]["catalog"]=="invalid"
    assert send(c,payload(c,"CODEX"),"default","agents","bad",422)["code"]=="CHANNEL_CATALOG_INVALID"
    assert send(c,payload(c,"CURSOR",model="auto",effort=""),"defaults","agents",
                "catalog-error",422)["code"]=="CHANNEL_CATALOG_INVALID"


def test_authoritative_empty_listing_cannot_be_a_default(agents,tmp_path,monkeypatch):
    c=agents.c
    path=tmp_path/"empty-list"
    path.write_text(json.dumps({"version":1,"agents":{"codex":[]}}))
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG",str(path))
    assert send(c,payload(c),"default","agents","none",422)["code"]=="CHANNEL_MODEL_UNAVAILABLE"
    assert catalog(c)["CODEBUDDY"]["agent"]["is_default"]
