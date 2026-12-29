"""Cursor has a native prompt-via-stdin adapter. The real agent is never run here."""
import json
import os
from pathlib import Path
import sys

import pytest

from factorlab.jobs import channels, channels_cli, providers


@pytest.fixture
def cursor(tmp_path, monkeypatch):
    log = tmp_path / "log"
    version = tmp_path / "version"
    status = tmp_path / "status"
    entry = tmp_path / "cursor-agent"
    version.write_text("2026.12.10-abc123")
    status.write_text("Logged in as PRIVATE_USER")
    entry.write_text(f"""#!{sys.executable}
import sys, os, json
from pathlib import Path
base = Path({str(tmp_path)!r})
item = dict(args=sys.argv[1:], data=sys.stdin.read(), cwd=os.getcwd(), home=os.environ["HOME"],
            token=os.getenv("CURSOR_API_KEY")=="SYNTHETIC", other=os.getenv("OTHER_SECRET"))
with (base/'log').open('a') as f:
    print(json.dumps(item),file=f)
if '--version' in sys.argv:
    print((base/'version').read_text())
elif 'status' in sys.argv:
    text=(base/'status').read_text()
    print(text)
    if text.startswith('failure'): sys.exit(9)
else:
    print((base/'answer').read_text())
""")
    entry.chmod(0o700)
    (tmp_path/"answer").write_text('{"ok":true}')
    monkeypatch.setenv("HOME",str(tmp_path))
    monkeypatch.setenv("PATH",str(tmp_path))
    monkeypatch.setenv("OTHER_SECRET","PRIVATE")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    monkeypatch.setenv("CURSOR_API_KEY","SYNTHETIC")
    monkeypatch.delenv("FACTORLAB_AGENT_BRIDGE",raising=False)
    r = next(a for a in providers.catalog() if a["provider"]=="CURSOR")
    profile=dict(name="test", mode="cli",provider="CURSOR",revision=r["revision"],model="auto",effort="")
    return profile,lambda: [json.loads(i) for i in log.read_text().splitlines()] if log.exists() else []


def test_cursor_versions_credentials_and_read_only_proposals(cursor,tmp_path,monkeypatch):
    profile, history=cursor
    assert providers.check(profile)=={"ready":True,"reason":"CONFIGURED"} and not history()
    assert providers.check(profile,probe=True)=={"ready":True,"reason":"READY"}
    assert [i["args"] for i in history()]==[["--version"], ["status"]]
    assert history()[-1]["token"] and not history()[0]["token"]
    pin=providers.endpoint_pin(profile)
    assert len(pin)==64
    for model,effort,expected in (
        ("auto","","auto"),("gpt-5.3-codex","high","gpt-5.3-codex-high"),
        ("claude-opus-4-8","medium","claude-opus-4-8-thinking-medium"),
    ):
        assert providers.smoke(dict(profile,model=model,effort=effort))==dict(ok=True,ready=True,reason="TEST_PASSED")
        done=history()[-1]
        args=done["args"]
        assert args[args.index("--mode")+1]=="ask" and "--print" in args
        assert args[args.index("--sandbox")+1]=="enabled"
        assert not {"--force","--yolo","--approve-mcps","--resume"} & set(args)
        assert args[args.index("--model")+1]==expected
        assert json.loads(done["data"])["allowed_params"]=={"ok":{"type":"bool"}}
        assert not Path(done["cwd"]).exists() and "SYNTHETIC" not in str(args)
        assert done["token"] and not done["other"] and done["home"]!=str(tmp_path)
    (tmp_path/"version").write_text("Cursor Agent CLI 2026.12.12-abc")
    with pytest.raises(ValueError, match="^CHANNEL_REVISION_STALE$"):
        providers.verify_pin(profile,pin)
    (tmp_path/"version").write_text("Using proxy at 127.0.0.1")
    assert providers.check(profile,probe=True)["reason"]=="PROBE_FAILED"
    assert history()[-1]["args"]==["--version"]
    (tmp_path/"version").write_text("cursor-agent 1.2.3")
    (tmp_path/"status").write_text("failure PRIVATE_USER")
    assert providers.check(profile,probe=True)=={"ready":False,"reason":"AUTH_MISSING"}
    (tmp_path/"status").write_text("Checking auth...")
    assert providers.check(profile,probe=True)["reason"]=="PROBE_UNVERIFIED"
    monkeypatch.delenv("CURSOR_API_KEY")
    (tmp_path/"status").write_text("Not logged in")
    assert providers.check(profile,probe=True)["reason"]=="AUTH_MISSING"
    assert not history()[-1]["token"]
    before=history()
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","0")
    assert providers.smoke(profile)["reason"]=="MODEL_CALLS_DISABLED"
    assert providers.check(profile,probe=True)["reason"]=="MODEL_CALLS_DISABLED"
    assert history()==before
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS")
    assert providers.smoke(profile)["reason"]=="TEST_PASSED"
    assert len(history())==len(before)+2


def test_cursor_encodes_only_allowed_variants_and_preserves_concrete_launcher_ids(cursor,tmp_path,monkeypatch):
    p,history=cursor
    file=tmp_path/"choices"
    file.write_text(json.dumps(dict(version=1,agents={"cursor":[
        {"id":"auto","efforts":["high"]},
        {"id":"claude-new-thinking-high","efforts":["low"]},
        {"id":"grok-4.6","efforts":["extra-high"]},
        {"id":"unversioned","efforts":["high","not-a-real-choice"]},
    ]})))
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG",str(file))
    row=next(e for e in providers.catalog() if e["provider"]=="CURSOR")
    assert [m["efforts"] for m in row["models"]]==[[],[],["extra-high"],["high"]]
    selection=dict(p,revision=row["revision"])
    for name,level,want in [("auto","high",None),("claude-new-thinking-high","low",None),
                            ("unversioned","not-a-real-choice",None),
                            ("claude-new-thinking-high","","claude-new-thinking-high"),
                            ("grok-4.6","extra-high","cursor-grok-4.6-xhigh")]:
        choice=dict(selection,model=name,effort=level)
        before=len(history())
        if want is None:
            assert providers.smoke(choice)["reason"]=="CHANNEL_EFFORT_UNAVAILABLE"
            assert len(history())==before
        else:
            assert providers.smoke(choice)["ready"]
            args=history()[-1]["args"]
            assert args[args.index("--model")+1]==want


def test_no_demo_process_even_via_direct_cursor_operations(cursor,tmp_path,monkeypatch):
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", json.dumps([str(tmp_path)]))
    p,history=cursor
    row=next(e for e in providers.catalog() if e["provider"]=="CURSOR")
    preview=dict(p,revision=row["revision"])
    assert channels.check(preview,probe=True)["reason"]=="MODEL_CALLS_DISABLED"
    with pytest.raises(ValueError,match="^MODEL_CALLS_DISABLED$"):
        channels.cli_pin(preview)
    with pytest.raises(ValueError,match="^MODEL_CALLS_DISABLED$"):
        channels.invoke(preview,"{}")
    assert not history()
