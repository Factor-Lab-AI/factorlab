"""Boundary tests for the public file and stdin protocols, no live discovery."""
import io
import json
from pathlib import Path
import runpy
import sys

import pytest

from factorlab.jobs import orca_catalog
from test_orca_publish import listing


def test_console_import_selects_only_listed_agent_options(tmp_path,monkeypatch,capsys):
    target=tmp_path/"models"
    monkeypatch.setattr(sys,"argv",["orca_catalog","--output",str(target)])
    def invoke(value):
        monkeypatch.setattr(sys,"stdin",io.TextIOWrapper(io.BytesIO(value)))
        return orca_catalog.main()
    card=listing("cursor","large")
    assert invoke(json.dumps({"ok":True,"result":[card]}).encode())==0
    assert json.loads(capsys.readouterr().out)=={"ok":True,"counts":{"cursor":1}}
    old=target.read_bytes()
    for raw in [b"{}",b"NaN",b"\xff",b"[]",b'{"ok":true,"result":false}',b" "*4194305]:
        assert invoke(raw)==1
        assert capsys.readouterr().err.strip()=="CHANNEL_CATALOG_INVALID"
        assert target.read_bytes()==old
    monkeypatch.delitem(sys.modules,orca_catalog.__name__)
    monkeypatch.setattr(sys,"stdin",io.TextIOWrapper(io.BytesIO(b'{"ok":true,"result":[]}')))
    with pytest.raises(SystemExit) as exit_code:
        runpy.run_module("factorlab.jobs.orca_catalog",run_name="__main__")
    assert exit_code.value.code==0 and orca_catalog.read_snapshot(str(target))=={"cursor":[]}


def test_oversized_export_rejection_and_failed_publish_leave_no_partial_snapshot(tmp_path,monkeypatch):
    target=tmp_path/"model.json"
    data=listing("codex","internal-model")
    def encoded(payload):
        return json.dumps({"ok":True,"result":payload}).encode()
    assert orca_catalog.publish(target,encoded(data))=={"codex":1}
    before=target.read_bytes()
    with pytest.raises(ValueError):
        orca_catalog.publish(target,encoded([data,data]))
    for values in (["not-a-model"],[{"id":"hidden","efforts":1}], [{}]):
        with pytest.raises(ValueError):
            orca_catalog.publish(target,encoded(dict(data,models=values)))
    with pytest.raises(ValueError):
        orca_catalog.publish(target,encoded(dict(data,models=[data["models"][0]]*2049)))
    huge=[dict(id=f"model-{i}",efforts=["x"*30+str(k) for k in range(16)]) for i in range(2000)]
    with pytest.raises(ValueError):
        orca_catalog.publish(target,encoded(dict(data,models=huge)))
    assert target.read_bytes()==before
    link=tmp_path/"link"
    link.symlink_to(tmp_path/"missing")
    with pytest.raises((ValueError,OSError)):
        orca_catalog.publish(link,encoded(data))
    def interrupted(*_):
        raise OSError("interrupted rename")
    monkeypatch.setattr(Path,"replace",interrupted)
    with pytest.raises(OSError):
        orca_catalog.publish(target,encoded(dict(data,models=[])))
    assert target.read_bytes()==before and len(list(tmp_path.iterdir()))==2


def test_special_device_is_rejected_as_a_catalog(tmp_path):
    import os
    pipe=tmp_path/"pipe"
    os.mkfifo(pipe)
    with pytest.raises(ValueError,match="^CHANNEL_CATALOG_INVALID$"):
        orca_catalog.read_snapshot(str(pipe))


def test_model_specific_chat_efforts_are_part_of_the_orca_listing(tmp_path):
    destination = tmp_path/"choices"
    models = [
        dict(id="alpha", efforts=[], chatEfforts=[dict(value="low",label="Red"),dict(value="xhigh")]),
        dict(id="beta", efforts=[dict(value="high")], chatEfforts=[dict(value="high"),dict(value="max")]),
        dict(id="gamma", efforts=[]),
    ]
    def sync():
        source = dict(ok=True,result=[dict(agent="codebuddy",models=models)])
        orca_catalog.publish(destination, json.dumps(source).encode())
        return orca_catalog.read_snapshot(str(destination))["codebuddy"]
    items=sync()
    assert [m["efforts"] for m in items] == [["low","xhigh"],["high","max"],[]]
    assert "Red" not in destination.read_text()
    for invalid in (True,[dict(value="bad flag")],["low","low"]):
        models[0]["chatEfforts"]=invalid
        with pytest.raises(ValueError):
            sync()
        assert orca_catalog.read_snapshot(str(destination))["codebuddy"]==items


def test_opencode_preserves_a_declared_variant_as_one_model_choice(tmp_path):
    destination=tmp_path/"menu"
    def accepted(agent, model, effort):
        item=dict(id=model, efforts=effort)
        data={"ok":True,"result":dict(agent=agent,models=[item])}
        try:
            orca_catalog.publish(destination, json.dumps(data).encode())
        except ValueError:
            return False
        return orca_catalog.read_snapshot(str(destination))[agent]==[item]
    assert accepted("opencode","provider/model#long-context",[])
    assert not accepted("opencode","provider/model#long-context",["high"])
    assert not accepted("opencode","a#b#c",[])
    assert not accepted("codex","unregistered#variant",[])


def test_link_inserted_while_reading_a_missing_destination_is_not_overwritten(tmp_path,monkeypatch):
    target=tmp_path/"output"
    def insert_link(path,*args):
        if path==str(target):
            target.symlink_to(tmp_path/"another")
            raise FileNotFoundError
        return original(path,*args)
    original=orca_catalog.os.open
    monkeypatch.setattr(orca_catalog.os,"open",insert_link)
    with pytest.raises(ValueError,match="^CHANNEL_CATALOG_INVALID$"):
        orca_catalog.publish(target, b'{"ok":true,"result":[]}')
    assert target.is_symlink() and not (tmp_path/"another").exists()
