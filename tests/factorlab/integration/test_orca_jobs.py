"""Bind actual CLI and handoff choices through Studio, restart, ledger and replay."""
import json
import sys
from pathlib import Path

import pytest

from test_project_studio import job, original, send, workspace, open_app
from test_studio_model_calls import model
from test_agent_settings import agents, payload, catalog
from test_orca_settings import save
from test_studio_model_roles import team


@pytest.fixture
def managed(agents, tmp_path, monkeypatch):
    log=tmp_path/"events"
    version=tmp_path/"version"
    version.write_text("1.0")
    relay=tmp_path/"driver"
    relay.write_text(f"#!{sys.executable}\n"+r'''import sys,json
from pathlib import Path
root=Path(__file__).parent
item=json.load(sys.stdin)
with (root/"events").open("a") as out:
    print(json.dumps([sys.argv[1],item]),file=out)
if sys.argv[1]=="describe":
    print(json.dumps(dict(agent=item["agent"],version=(root/"version").read_text(),binding=item["binding"])))
else:
    allowed=item["input"]["allowed_params"]
    choices={"lookback":8,"ok":True,"approve":True}
    print(json.dumps(next(({k:v} for k,v in choices.items() if k in allowed),{"note":"direction"})))
''')
    relay.chmod(0o700)
    for key in ["claude","aider","orca"]:
        entry=agents.bin/key
        entry.write_text("#!/bin/sh\nexit 30\n")
        entry.chmod(0o700)
    cfg={"type":"bridge","executable":str(relay),"bindings":{
        "copilot":"fixed","claude":"b","aider":"v1","claude-agent-teams":"claude-r1"}}
    monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE",json.dumps(cfg))
    agents.settings=cfg
    agents.version=version
    agents.events=lambda:[json.loads(v) for v in log.read_text().splitlines()] if log.exists() else []
    return agents


def test_delegated_default_reaches_ledger_and_completes_after_restart(managed,workspace,monkeypatch):
    m=managed
    pid=save(m.c,"AIDER","@agent-default","saved")
    config=job(design=team(researcher=pid),confirm_calls=True)
    assert not m.events()
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","0")
    assert send(m.c,config,key="off",status=422)["code"]=="MODEL_CALLS_DISABLED"
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    assert send(m.c,dict(config,confirm_calls=False),key="no",status=422)["code"]=="MODEL_CONFIRMATION_REQUIRED"
    assert not m.events()
    rid=send(m.c,config,key="authorized")["run_id"]
    assert send(m.c,config,key="authorized")["run_id"]==rid
    m.rt.advance()
    rt=open_app(workspace).state.studio
    rt.bridge()
    rt.bridge()
    rt.advance()
    found=rt.model_detail(rt.jobs.detail(rid))
    assert found["state"]=="completed"
    call,=found["model_calls"]
    assert call["profile_id"]==pid and call["state"]=="success" and call["model"]=="@agent-default"
    assert call["cost_usd"] is None and call["effort"]==""
    assert [x[0] for x in m.events()]==["describe","describe","invoke"]
    assert m.events()[-1][1]["model"] is None


def test_bound_models_and_all_five_roles_share_the_same_versioned_selection(managed,tmp_path,monkeypatch):
    m=managed
    path=tmp_path/"model-list"
    path.write_text(json.dumps(dict(version=1,agents={"claude":[dict(id="opus[1m]",efforts=["max"])]})))
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG",str(path))
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    first=save(m.c,"CLAUDE","opus[1m]","lead")
    second=save(m.c,"CLAUDE_AGENT_TEAMS","@agent-default","research")
    fields=dict(lead=first,researcher=second,engineer=second,reviewer=first,analyst=second)
    task=job(design=team(limit=9,**fields),candidates=2,budget=2,confirm_calls=True)
    rid=send(m.c,task,key="start")["run_id"]
    for _ in range(21):
        m.rt.advance()
        m.rt.bridge()
        status=m.rt.jobs.detail(rid)["state"]
        if status=="completed":
            break
    assert status=="completed"
    calls=m.rt.model_detail(m.rt.jobs.detail(rid))["model_calls"]
    assert [r["role"] for r in calls]==["lead","researcher","engineer","reviewer","analyst",
                                      "lead","researcher","engineer","reviewer"]
    for r in calls:
        assert r["state"]=="success" and r["profile_id"]==fields[r["role"]]
        assert r["model"]==("opus[1m]" if r["profile_id"]==first else "@agent-default")
    assert len([e for e in m.events() if e[0]=="invoke"])==9


def test_retired_bridge_version_transfers_to_manual_without_inference(managed,monkeypatch):
    m=managed
    pid=save(m.c,"COPILOT","@agent-default","pin")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    rid=send(m.c,job(design=team(researcher=pid),confirm_calls=True),key="v1")["run_id"]
    m.rt.advance()
    m.version.write_text("2.0")
    m.rt.bridge()
    row=m.rt.model_detail(m.rt.jobs.detail(rid))
    assert row["bridge_status"]=="manual_required" and len(row["model_calls"])==1
    assert row["model_calls"][0]["error"]=="CHANNEL_REVISION_STALE"
    assert not any(v[0]=="invoke" for v in m.events())


def test_disable_during_trial_pin_revokes_the_pending_send(managed,monkeypatch):
    from factorlab.jobs import providers
    m=managed
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    pid=save(m.c,"COPILOT","@agent-default","pin")
    pin=providers.endpoint_pin
    def interrupt(profile):
        value=pin(profile)
        send(m.c,payload(m.c,"COPILOT",enabled=False),"enable","agents","disable")
        return value
    monkeypatch.setattr(providers,"endpoint_pin",interrupt)
    result=send(m.c,{"profile_id":pid},"test","team","trial")
    assert result["reason"]=="AGENT_DISABLED" and [x[0] for x in m.events()]==["describe"]
    assert send(m.c,{"profile_id":pid},"test","team","trial")==result


def test_remove_registration_while_queued_leaves_manual_handoff_without_debit(managed,monkeypatch):
    m=managed
    pid=save(m.c,"AIDER","@agent-default","saved")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    rid=send(m.c,job(design=team(researcher=pid),confirm_calls=True),key="start")["run_id"]
    m.rt.advance()
    monkeypatch.delenv("FACTORLAB_AGENT_BRIDGE")
    m.rt.bridge()
    row=m.rt.model_detail(m.rt.jobs.detail(rid))
    assert row["model_calls"]==[] and row["bridge_reason"]=="CHANNEL_REVISION_STALE"
    assert row["bridge_status"]=="manual_required"
    monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE",json.dumps(m.settings))
    m.rt.bridge()
    assert [x[0] for x in m.events()]==["describe"]
    send(m.c,dict(run_id=rid,handoff_id=row["handoff"]["handoff_id"],proposal={"lookback":3}),"reply",key="manual")
    m.rt.advance()
    assert m.rt.jobs.detail(rid)["state"]=="completed"


def test_host_closure_after_version_check_is_not_a_start_grant(managed,monkeypatch):
    from factorlab.jobs import providers
    m=managed
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    pid=save(m.c,"AIDER","@agent-default","host-closure")
    read_pin=providers.endpoint_pin
    def close(profile):
        pin=read_pin(profile)
        monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","0")
        return pin
    monkeypatch.setattr(providers,"endpoint_pin",close)
    result=send(m.c,{"profile_id":pid},"test","team","try")
    assert result["reason"]=="MODEL_CALLS_DISABLED"
    assert [e[0] for e in m.events()]==["describe"]
