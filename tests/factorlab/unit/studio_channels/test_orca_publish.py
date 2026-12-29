"""Import the public stdout protocol without launching or trusting model tools."""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from factorlab.jobs import providers
from test_agent_discovery import host


def publish(path, data):
    """Use the host entry point with only a synthetic stdout payload."""
    encoded = data if isinstance(data, bytes) else json.dumps(data).encode()
    return subprocess.run(
        [sys.executable, "-B", "-m", "factorlab.jobs.orca_catalog", "--output", str(path)],
        input=encoded, capture_output=True, timeout=15, check=False,
    )


def listing(agent, model):
    """Use Orca effort descriptors. Labels must not be persisted."""
    return {"agent":agent, "origin":"host", "models":[
        dict(id=model, label="PRIVATE_TITLE", efforts=[dict(value="max", label="PRIVATE_LEVEL")]),
    ]}


def test_full_orca_sync_is_atomic_and_strips_private_fields(host, tmp_path, monkeypatch):
    """Only valid complete snapshots can replace the previously bound catalog."""
    path = tmp_path / "catalog.json"
    host("path/codex")
    host("path/cursor-agent")
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG", str(path))
    primary = listing("codex", "gpt-6-production")
    primary["models"].extend([dict(id=f"nu-{i}", efforts=["medium","xhigh"]) for i in range(123)])
    other = listing("cursor", "entirely-new")
    first = publish(path, dict(ok=True,result=[primary,other],_meta={"host":"/PRIVATE"}))
    assert first.returncode == 0 and path.is_file()
    assert b"PRIVATE" not in path.read_bytes() + first.stdout + first.stderr
    assert path.stat().st_mode & 0o077 == 0
    entries = {r["provider"]:r for r in providers.catalog()}
    assert len(entries["CODEX"]["models"]) == 124
    assert entries["CODEX"]["models"][0] == dict(id="gpt-6-production", efforts=["max"])
    assert entries["CURSOR"]["models"] == [dict(id="entirely-new", efforts=["max"])]
    before = path.read_bytes()
    for entry in (
        b"\xff", b"[]" * 2400000, {"result":[primary]}, {"ok":True, "result":"PRIVATE"},
        dict(ok=True,result=[{}]), dict(ok=True,result=[None]),
        dict(ok=True,result=[primary,primary]), dict(ok=True,result=[dict(primary,origin="unknown")]),
        dict(ok=True,result=[dict(primary,error="PRIVATE")]),
        dict(ok=True,result=[dict(primary,models=[{"id":"invalid"}])]),
        dict(ok=True,result=[dict(primary,models=[{"id":"x","efforts":"high"}])]),
        dict(ok=True,result=[dict(primary,models=[{"id":"x","efforts":["high","high"]}])]),
        dict(ok=True,result=[dict(primary,models=[dict(id="bad", efforts=[{}])])]),
        dict(ok=True,result=[dict(primary,models=[dict(id="ok", efforts=[])]*2049)]),
        dict(ok=True,result=[dict(primary,models=[dict(id="../SECRET", efforts=[])])]),
        dict(ok=True,result=[dict(primary,models=[dict(id="bad",efforts=["cap"])]*2)]),
        dict(ok=True,result=[dict(primary,models=[dict(id="bad",efforts=[],command="PRIVATE")],waitExpired=True)]),
    ):
        result = publish(path,entry)
        assert result.returncode and b"CHANNEL_CATALOG_INVALID" in result.stderr
        assert b"PRIVATE" not in result.stderr
        assert path.read_bytes() == before
    assert publish(path,dict(ok=True,result=[other])).returncode == 0
    assert json.loads(path.read_bytes())["agents"]["codex"] == []
    assert publish(path,dict(ok=True,result=primary)).returncode == 0
    assert path.read_bytes()==before


def test_concurrent_single_agent_updates_and_rejected_targets(host, tmp_path):
    path = tmp_path / "menu"
    source = {"ok":True,"result":listing("copilot","preview")}
    result = publish(path,source)
    assert result.returncode==0 and path.is_file()
    updates = [{"ok":True,"result":listing(k,k)} for k in ("codex","pi","cursor","claude")]
    with ThreadPoolExecutor(max_workers=4) as workers:
        replies = list(workers.map(lambda x: publish(path,x),updates))
    assert all(reply.returncode==0 for reply in replies)
    assert set(json.loads(path.read_bytes())["agents"])=={"copilot","codex","pi","cursor","claude"}
    before = path.read_bytes()
    link=tmp_path/"symlink"
    link.symlink_to(path)
    bad=tmp_path/"not-catalog"
    bad.write_text("private")
    for p in (bad,link,tmp_path/"missing/out",tmp_path):
        assert publish(p,source).returncode
    assert path.read_bytes()==before and bad.read_text()=="private"
