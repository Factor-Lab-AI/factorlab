"""Exercise actual process argv, session binding and proposal framing using a synthetic local dispatcher."""
import json
from pathlib import Path
import sys

import pytest

from factorlab.jobs import channels, providers
from test_agent_discovery import host
from test_agent_bridge import profile
from test_orca_catalog import catalog


@pytest.fixture
def local_orca(host,tmp_path,monkeypatch):
    work=tmp_path/"dedicated workspace"
    work.mkdir()
    for name in ("copilot","aider","goose","gemini","pi","dsh-tui","dsh","opencode","claude"):
        host("path/"+name)
    exe=tmp_path/"path"/"orca"
    exe.write_text(f"#!{sys.executable}\n"+r'''import json,os,sys
from pathlib import Path
base=Path(__file__).parents[1]
args=sys.argv[1:]
with (base/'log').open('a') as f: print(json.dumps([args,os.getcwd(),os.getenv('ORCA_PRIVATE')]),file=f)
def value(flag):return args[args.index(flag)+1]
mode=(base/'scenario').read_text()
prefix=args[:2]
session='65427898-1c5f-4cdc-b09b-b75399498981'
workspace=str(base/'dedicated workspace')
if args==['--version']:
    print('1.4.322' if mode!='new-version' else '1.4.323')
    sys.exit(0)
assert value('--environment')=='local' and '--json' in args
if prefix==['worktree','show']:
    assert value('--worktree')=='path:'+workspace
    data={'worktree':dict(id='test-id',hostId='ssh:remote' if mode=='remote' else 'local',
                          instanceId='instance',path=workspace)}
elif prefix==['agent','installed']:
    data={'agents':[{'id':k} for k in (['pi'] if mode=='disabled' else
                       ['copilot','goose','pi','opencode','claude-agent-teams','aider','dsh','gemini'])]}
elif prefix==['agent','launch']:
    request=json.loads(value('--prompt'))
    (base/'nonce').write_text(request['request_id'])
    (base/'choice').write_text(value('--agent'))
    terminal=value('--surface')=='terminal'
    data=dict(worktreeId='test-id',prompt={'outcome':'handed-to-terminal' if terminal else 'journaled'},
              outcome=dict(kind='terminal' if terminal else 'structured',
                           handle='term_test' if terminal else 'orca_session_id:'+session))
    if mode=='dropped':sys.exit(9)
    if mode=='mismatch':data['worktreeId']='not-this-one'
    if mode=='other-session':data['outcome']['sessionId']='51511111-0000-4444-abcd-0123456789ab'
elif prefix==['terminal','list']:
    data={'terminals':[dict(handle='term_test',tabId='a',leafId='b')]}
elif prefix==['agent','list']:
    data={'agents':[dict(orcaSessionId=session,agent=(base/'choice').read_text(),paneKey='a:b',
                         kind='terminal',worktreeId='test-id')]}
elif prefix==['agent','read']:
    assert value('--id') in (session,'orca_session_id:'+session)
    agent=(base/'choice').read_text()
    token=(base/'nonce').read_text()
    text=json.dumps(dict(request_id=token if mode!='bad-token' else '000',proposal={"ok":True}))
    state='done'
    if mode=='wait' and not (base/'polled').exists():
        state='working'
        (base/'polled').touch()
    data={'orcaSessionId':session,'agent':agent if mode!='other' else 'unrelated','state':state,
          'entries':[dict(kind='message',role='assistant',text=text,shortened=mode=='truncated')]}
    if mode=='tools':data['entries'][0]['tools']=['tool']
    if mode=='bad-id':data['orcaSessionId']='65427898-1c5f-4cdc-b09b-b75399498982'
    if mode=='blocked':data['state']='blocked'
else:
    sys.exit(4)
print(json.dumps({'ok':True,'result':data}))
''')
    exe.chmod(0o700)
    mode=tmp_path/"scenario"
    mode.write_text("ok")
    config=dict(type="orca",workspace=str(work),executable=str(exe),
        bindings={k:"workspace-v1" for k in ("copilot","goose","pi","opencode","claude-agent-teams","aider","dsh","gemini")})
    monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE", json.dumps(config))
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    monkeypatch.setenv("ORCA_PRIVATE","SENTINEL")
    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG",json.dumps({"COPILOT":[{"id":"new-model","efforts":["xhigh"]}],
            "PI":[{"id":"provider/model","efforts":["high"]}]}))
    def log():
        p=tmp_path/"log"
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []
    return mode, log, config


def test_one_orca_launch_uses_its_own_session_and_never_resends(local_orca,tmp_path,monkeypatch):
    mode,log,config=local_orca
    rows=catalog()
    assert rows["COPILOT"]["agent"]["adapter"]=="orca"
    picked=profile(rows["COPILOT"])
    assert providers.check(picked)["ready"] and not log()
    mode.write_text("wait")
    ok=providers.smoke(picked)
    assert ok["ready"] and ok["reason"]=="TEST_PASSED"
    commands=[item[0] for item in log()]
    one,=[args for args in commands if args[:2]==["agent","launch"]]
    assert one[one.index("--agent")+1]=="copilot"
    assert one[one.index("--model")+1]=="new-model" and one[one.index("--effort")+1]=="xhigh"
    assert one[one.index("--worktree")+1]=="id:test-id"
    assert len([a for a in commands if a[:2]==["agent","read"]])==2
    assert not any(plain for _,_,plain in log())
    assert not (tmp_path/"called").exists()
    pin=providers.endpoint_pin(picked)
    mode.write_text("new-version")
    with pytest.raises(ValueError,match="^CHANNEL_REVISION_STALE$"):
        providers.verify_pin(picked,pin)
    mode.write_text("ok")
    for key,agent in (("AIDER","aider"),("CLAUDE_AGENT_TEAMS","claude-agent-teams")):
        assert providers.smoke(profile(rows[key]))["ready"]
        args=[l for l,_,_ in log() if l[:2]==["agent","launch"]][-1]
        assert args[args.index("--agent")+1]==agent
        assert "--model" not in args and "--effort" not in args
        assert args[args.index("--surface")+1]=="terminal"
    assert providers.smoke(profile(rows["PI"]))["ready"]
    assert providers.smoke(profile(rows["DSH"]))["ready"]
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","0")
    before=log()
    assert providers.smoke(picked)["reason"]=="MODEL_CALLS_DISABLED" and log()==before


def test_relay_refuses_unknown_outcomes_and_workspace_drift(local_orca,tmp_path,monkeypatch):
    mode,log,config=local_orca
    p=profile(catalog()["COPILOT"])
    assert catalog()["COPILOT"]["agent"]["adapter"]=="orca"
    for label in ("disabled","remote","mismatch","dropped","bad-token","other","bad-id","truncated","tools","blocked"):
        before=len(log())
        mode.write_text(label)
        result=providers.smoke(p)
        assert not result["ready"] and "SENTINEL" not in str(result)
        sent=[r for r in log()[before:] if r[0][:2]==["agent","launch"]]
        assert len(sent)==(0 if label in ("remote","disabled") else 1)
    for path in (".","/","/invalid/path",str(Path.cwd()),str(Path.cwd().parent),str(tmp_path)):
        monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE",json.dumps(dict(config,workspace=path)))
        assert catalog()["COPILOT"]["agent"]["adapter"]=="unbound"


def test_orca_never_invents_a_model_flag_for_default_only_launches(local_orca,monkeypatch):
    mode,log,config=local_orca
    rows=catalog()
    gemini=rows["GEMINI"]
    assert gemini["models"] == [{"id":"@agent-default","efforts":[]}]
    assert gemini["agent"]["catalog"]=="default"
    assert providers.smoke(profile(gemini))["ready"]
    args=next(a for a,_,_ in log() if a[:2]==["agent","launch"])
    assert "--model" not in args and "--effort" not in args
    original=len(log())
    # A named override on a host-only model source needs a driver capable of sending it.
    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG",json.dumps({"GEMINI":[{"id":"special","efforts":[]}]}))
    named=catalog()["GEMINI"]
    assert named["models"]==[{"id":"special","efforts":[]}]
    invalid=profile(named)
    with pytest.raises(ValueError,match="^CHANNEL_MODEL_UNAVAILABLE$"):
        providers.validate(invalid)
    assert providers.smoke(invalid)["reason"]=="CHANNEL_MODEL_UNAVAILABLE" and len(log())==original
    monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE",json.dumps(dict(config,workspace=123)))
    assert catalog()["GEMINI"]["agent"]["adapter"]=="unbound"


def test_goose_uses_the_chat_surface(local_orca):
    mode,log,config=local_orca
    picked=profile(catalog()["GOOSE"])
    assert providers.smoke(picked)["ready"]
    launch,=[args for args,_,_ in log() if args[:2]==["agent","launch"]]
    assert launch[launch.index("--surface")+1]=="chat"
    assert launch[launch.index("--agent")+1]=="goose" and "--model" not in launch


def test_chat_and_terminal_reads_use_only_the_verified_uuid(local_orca):
    mode,log,config=local_orca
    for key in ("COPILOT", "AIDER"):
        picked=profile(catalog()[key])
        assert providers.smoke(picked)["ready"]
        read=[args for args,_,_ in log() if args[:2]==["agent","read"]][-1]
        assert read[read.index("--id")+1]=="65427898-1c5f-4cdc-b09b-b75399498981"
    mode.write_text("other-session")
    assert providers.smoke(profile(catalog()["COPILOT"]))["reason"]=="CHANNEL_OUTPUT_INVALID"
    assert len([cmd for cmd,_,_ in log() if cmd[:2]==["agent","read"]])==2
