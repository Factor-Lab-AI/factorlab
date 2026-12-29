"""Agent preferences must reach every model boundary, even after restart."""
from factorlab.jobs import providers
from test_agent_settings import catalog, payload
from test_model_cli_pin import launcher
from test_project_studio import open_app, original, send, workspace
from test_studio_model_calls import model


def toggle(m, on, n=""):
    return send(m.c, payload(m.c, enabled=on), "enable", "agents", "switch"+str(on)+n)


def test_disabled_agent_stops_existing_profiles_without_touching_a_command(launcher, monkeypatch):
    m = launcher
    toggle(m, False)
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    assert send(m.c, {"profile_id":m.cli}, "check", "team", "check")["reason"] == "AGENT_DISABLED"
    for action in ["probe","test"]:
        reply=send(m.c, {"profile_id":m.cli}, action, "team", action)
        assert reply=={"ok":True,"ready":False,"reason":"AGENT_DISABLED"}
    assert send(m.c,m.cfg,key="start",status=422)["code"]=="AGENT_DISABLED"
    old=m.rt.registry.profile(m.cli)
    old.pop("id")
    assert send(m.c,old,"save","profiles","profile",422)["code"]=="AGENT_DISABLED"
    for action, data in (("default",{}),("defaults",dict(model="unit",effort=""))):
        assert send(m.c,payload(m.c,**data),action,"agents",action,422)["code"]=="AGENT_DISABLED"
    assert m.log()==[]
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    for action in ["probe","test"]:
        assert send(m.c,{"profile_id":m.cli},action,"team",action+"-off")["reason"]=="MODEL_CALLS_DISABLED"
    assert send(m.c,m.cfg,key="blocked",status=422)["code"]=="MODEL_CALLS_DISABLED"
    toggle(m,True)
    assert catalog(m.c)["CODEX"]["agent"]["enabled"]
    assert send(m.c,{"profile_id":m.cli},"check","team","restored")["ready"]
    assert m.log()==[]


def test_paused_automatic_target_transfers_to_manual_before_reserving(launcher, workspace, monkeypatch):
    m=launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    rid=send(m.c,m.cfg,key="job")["run_id"]
    m.rt.advance()
    previous=m.log()
    toggle(m,False)
    rt=open_app(workspace).state.studio
    rt.bridge()
    row=rt.model_detail(rt.jobs.detail(rid))
    assert m.log()==previous and row["model_calls"]==[]
    assert row["bridge_status"]=="manual_required" and row["bridge_reason"]=="AGENT_DISABLED"
    assert row["config"]["design"]["roles"]["researcher"]==m.cli
    toggle(m,True)
    rt.bridge()
    assert m.log()==previous
    send(m.c,dict(run_id=rid,handoff_id=row["handoff"]["handoff_id"],proposal={"lookback":3}),"reply",key="human")
    rt.advance()
    assert rt.jobs.detail(rid)["state"]=="completed"


def test_turning_off_after_retry_is_queued_prevents_launch(launcher, monkeypatch):
    m=launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    rid=send(m.c,m.cfg,key="job")["run_id"]
    m.rt.advance()
    m.switch("2.0.0")
    m.rt.bridge()
    row=m.rt.jobs.detail(rid)
    first=m.rt.model_detail(row)["model_calls"][0]
    retry=dict(run_id=rid, handoff_id=row["handoff"]["handoff_id"],previous_id=first["id"],
               profile_id=m.cli,expected_revision=row["revision"])
    m.switch("1.0.0")
    toggle(m,False)
    old=m.log()
    status=m.c.post("/api/studio/models",json=dict(action="retry",payload=retry,command_id="disabled"))
    assert status.status_code==422 and status.json()["code"]=="AGENT_DISABLED"
    assert m.log()==old
    toggle(m,True)
    send(m.c,retry,"retry","models","approved")
    pinned=m.log()
    toggle(m,False,"again")
    m.rt.bridge()
    now=m.rt.model_detail(m.rt.jobs.detail(rid))
    assert m.log()==pinned and now["model_calls"]==[first]
    assert now["bridge_status"]=="manual_required" and now["bridge_reason"]=="AGENT_DISABLED"
    toggle(m,True,"again")
    send(m.c,retry,"retry","models","retry-again")
    m.rt.bridge()
    assert m.rt.model_detail(m.rt.jobs.detail(rid))["model_calls"][-1]["state"]=="success"


def test_disable_between_pin_and_inference_blocks_send_but_preserves_reservation(launcher, monkeypatch):
    m=launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    rid=send(m.c,m.cfg,key="job")["run_id"]
    m.rt.advance()
    monkeypatch.setattr(providers,"verify_pin",lambda *_: toggle(m,False))
    m.rt.bridge()
    call,=m.rt.model_detail(m.rt.jobs.detail(rid))["model_calls"]
    assert call["error"]=="AGENT_DISABLED" and call["state"]=="failed"
    assert all("exec" not in item for item in m.log())
