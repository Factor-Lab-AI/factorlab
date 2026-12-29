"""No invalid receipt or untrusted output authorizes another call."""
import json

import pytest

from factorlab.jobs import channels, channels_cli, channels_runner, orca_dispatch, providers
from test_agent_bridge import adapter, profile
from test_agent_discovery import host
from test_cursor_native import cursor
from test_orca_catalog import catalog
from test_orca_dispatch import local_orca


@pytest.mark.parametrize("out,expected",[
    (OSError("PRIVATE"),"CHANNEL_RUN_FAILED"),
    (channels_runner.RunResult(2,b"",b"PRIVATE",False,False),"CHANNEL_EXIT_FAILED"),
    (channels_runner.RunResult(0,b"",b"PRIVATE",True,False),"CHANNEL_TIMEOUT"),
    (channels_runner.RunResult(0,b"large",b"PRIVATE",False,True),"CHANNEL_OUTPUT_TOO_LARGE"),
    (channels_runner.RunResult(0,b"   ",b"PRIVATE",False,False),"CHANNEL_EMPTY_RESPONSE"),
    (channels_runner.RunResult(0,b"\xff",b"PRIVATE",False,False),"CHANNEL_OUTPUT_INVALID"),
    (channels_runner.RunResult(0,b"[]",b"",False,False),"CHANNEL_OUTPUT_INVALID"),
    (channels_runner.RunResult(0,b'{"ok":true,"ok":true}',b"",False,False),"CHANNEL_OUTPUT_INVALID"),
])
def test_failed_adapter_validation_never_launches_a_turn(adapter,monkeypatch,out,expected):
    cmds=[]
    def run(args,**kw):
        cmds.append(args[1])
        if isinstance(out,Exception):
            raise out
        return out
    monkeypatch.setattr(channels_runner,"run",run)
    picked=profile(catalog()["AIDER"])
    for result in [providers.smoke(picked),providers.check(picked,probe=True)]:
        assert result["reason"]==expected and "PRIVATE" not in str(result)
    assert cmds==["describe","describe"]


def test_wrong_prompt_types_and_closed_studio_never_reach_a_registered_command(adapter,monkeypatch):
    config,seen=adapter
    chosen=profile(catalog()["COPILOT"])
    for text in ("[]","bad","NaN","[]"):
        with pytest.raises(ValueError,match="^CHANNEL_PROMPT_INVALID$"):
            channels.invoke(chosen,text)
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","0")
    with pytest.raises(ValueError,match="^MODEL_CALLS_DISABLED$"):
        channels.invoke(chosen,'{}')
    assert not seen()
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS")
    assert channels.invoke(chosen,'{}')
    assert len(seen())==1
    monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE","{broken")
    assert catalog()["COPILOT"]["agent"]["adapter"]=="unbound"
    monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE",json.dumps(config))
    monkeypatch.setattr(channels_cli,"_identity",lambda *_:None)
    assert catalog()["COPILOT"]["agent"]["adapter"]=="unbound"


@pytest.mark.parametrize("scenario", [
    "bad-json", "wrong-handle", "wrong-terminal", "duplicate", "truncated", "partial",
    "not-object", "user-message", "wrong-nonce", "bad-status", "bad-version", "slow",
])
def test_invalid_or_incomplete_orca_receipt_is_never_accepted(local_orca,monkeypatch,scenario):
    mode,seen,config=local_orca
    key="AIDER" if scenario in ("wrong-terminal","duplicate","partial") else "COPILOT"
    chosen=profile(catalog()[key])
    sid="246ff449-bea8-4021-b453-832b00834eb0"
    started=[]
    clock=iter([0,0,0,0,0,0,1000,2000,3000])
    if scenario=="slow":
        from types import SimpleNamespace
        monkeypatch.setattr(orca_dispatch,"time",SimpleNamespace(monotonic=lambda:next(clock),
                                                                  sleep=lambda *_:None))
    def run(args,**kwargs):
        head=" ".join(args[1:3])
        if args[1]=="--version":
            text=b"PRIVATE" if scenario=="bad-version" else b"1.4.322"
            return channels_runner.RunResult(0,text,b"",False,False)
        if head=="worktree show":
            data=dict(worktree=dict(hostId="local",path=config["workspace"],instanceId="instance",id="id"))
        elif head=="agent installed":
            data=dict(agents=[dict(id="aider"),dict(id="copilot")])
        elif head=="agent launch":
            started.append(args)
            handle="orca_session_id:"+sid
            if scenario=="wrong-handle":handle="unrelated"
            if scenario=="bad-status":handle="orca_session_id:bad-id"
            if key=="AIDER":handle="term_session"
            data=dict(worktreeId="id",prompt=dict(outcome="journaled"),
                      outcome=dict(kind="terminal" if key=="AIDER" else "structured",handle=handle))
        elif head=="terminal list":
            data=dict(terminals=[] if scenario=="wrong-terminal" else [dict(handle="term_session",tabId="x",leafId="y")])
        elif head=="agent list":
            session=dict(kind="terminal",worktreeId="id",paneKey="x:y",orcaSessionId=sid)
            data=dict(agents=[session]*2 if scenario=="duplicate" else [session])
        elif head=="agent read":
            text="PRIVATE" if scenario=="not-object" else '{"request_id":"stale", "proposal":{}}'
            entry=dict(kind="message",role="user" if scenario=="user-message" else "assistant",text=text)
            data=dict(orcaSessionId=sid,agent=key.lower(),state="working" if scenario=="slow" else "done",
                      entries=[entry],limited=scenario in ("truncated","partial"))
        else:
            raise AssertionError("unrequested process")
        raw=json.dumps(dict(ok=scenario!="bad-json",result=data)).encode()
        return channels_runner.RunResult(0,raw,b"",False,False)
    monkeypatch.setattr(channels_runner,"run",run)
    result=providers.smoke(chosen)
    assert not result["ready"] and "PRIVATE" not in str(result)
    assert len(started)<=1
    if scenario=="slow":
        assert result["reason"]=="CHANNEL_TIMEOUT"


def test_delayed_terminal_address_does_not_consume_another_tabs_output(local_orca,monkeypatch):
    mode,log,config=local_orca
    original=channels_runner.run
    hidden=[]
    def delay(argv,**kw):
        if argv[1:3]==["agent","list"] and not hidden:
            hidden.append(True)
            raw=json.dumps({"ok":True,"result":{"agents":[{"worktreeId":"other","kind":"terminal",
                                    "paneKey":"a:b","orcaSessionId":"OTHER"}]}}).encode()
            return channels_runner.RunResult(0,raw,b"",False,False)
        return original(argv,**kw)
    monkeypatch.setattr(channels_runner,"run",delay)
    assert providers.smoke(profile(catalog()["AIDER"]))["ready"]
    assert hidden and not any("OTHER" in str(args) for args,_,_ in log())
    # A named selection with an empty effort must not acquire an effort in transit.
    item=dict(profile(catalog()["PI"]),effort="")
    assert providers.smoke(item)["ready"]
    command=[args for args,_,_ in log() if args[:2]==["agent","launch"]][-1]
    assert "--model" in command and "--effort" not in command
