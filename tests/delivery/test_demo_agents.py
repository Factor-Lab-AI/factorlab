"""The demo can show local installations without exposing them to the execution environment."""
import json
import os
from types import SimpleNamespace

from scripts import demo


def test_demo_search_location_never_becomes_an_execution_path(tmp_path, monkeypatch):
    directory = tmp_path / "custom-agent-bin"
    home = tmp_path / "owner"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(directory), str(directory), "", "relative"]))
    monkeypatch.setenv("FACTORLAB_AGENT_PATH", str(tmp_path/"extra"))
    monkeypatch.setenv("FACTORLAB_AGENT_EXECUTABLES", '{"CODEX":"/user-config"}')
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    monkeypatch.setenv("FACTORLAB_API_KEY","PRIVATE_TOKEN")
    calls = []
    def spawn(*args, **kwargs):
        calls.append(kwargs['env'])
        return SimpleNamespace(poll=lambda: 0, returncode=0)
    monkeypatch.setattr(demo.subprocess, "Popen", spawn)
    demo.serve(tmp_path,(tmp_path,{}),8131,False,SimpleNamespace(wait=lambda _:False))
    env, = calls
    assert "FACTORLAB_DEMO_AGENT_DIRS" in env
    detected = json.loads(env["FACTORLAB_DEMO_AGENT_DIRS"])
    assert detected[:2] == [str(directory),str(tmp_path / "extra")]
    assert str(home / ".local/bin") in detected
    assert all(os.path.isabs(x) for x in detected) and len(detected) == len(set(detected))
    assert env['PATH'] == '/usr/bin:/bin'
    assert env['HOME'] != str(home)
    assert env['FACTORLAB_ENABLE_MODEL_CALLS'] == '0'
    assert 'PRIVATE_TOKEN' not in str(env) and 'user-config' not in str(env)
    assert "FACTORLAB_DEMO_AGENT_DIRS" not in demo.runtime_env(tmp_path)


def test_preview_does_not_search_a_relative_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", ".:bin:/usr/bin")
    monkeypatch.setenv("HOME", ".")
    monkeypatch.delenv("FACTORLAB_AGENT_PATH", raising=False)
    env = demo.preview_env(tmp_path)
    assert json.loads(env["FACTORLAB_DEMO_AGENT_DIRS"]) == ["/usr/bin"]


def test_only_a_dedicated_snapshot_reaches_the_interactive_demo(tmp_path, monkeypatch):
    path = tmp_path / "demo agents.json"
    path.write_text(json.dumps({"version":1, "agents":{"codex":[{"id":"preview","efforts":[]}]}}))
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG", "/private/UNRELATED")
    monkeypatch.setenv("FACTORLAB_AGENT_BRIDGE", "UNRELATED")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS","1")
    monkeypatch.delenv("FACTORLAB_DEMO_CATALOG", raising=False)
    assert "FACTORLAB_ORCA_CATALOG" not in demo.preview_env(tmp_path)
    monkeypatch.setenv("FACTORLAB_DEMO_CATALOG", str(path))
    env = demo.preview_env(tmp_path)
    assert env.get("FACTORLAB_ORCA_CATALOG") == str(path)
    assert "UNRELATED" not in str(env)
    assert env["FACTORLAB_ENABLE_MODEL_CALLS"] == "0"
    assert "FACTORLAB_ORCA_CATALOG" not in demo.runtime_env(tmp_path)
    monkeypatch.setenv("FACTORLAB_DEMO_CATALOG", "relative")
    assert demo.preview_env(tmp_path)["FACTORLAB_ORCA_CATALOG"] == ""


def test_an_explicit_demo_export_survives_restarts_without_changing_global_registration(tmp_path, monkeypatch):
    recorded=[]
    def spawn(*args, **kwargs):
        recorded.append(kwargs["env"])
        return SimpleNamespace(poll=lambda: 0,returncode=0)
    def preview():
        demo.serve(tmp_path,(tmp_path,{}),8170,False,SimpleNamespace(wait=lambda _:False))
        return recorded[-1].get("FACTORLAB_ORCA_CATALOG")
    monkeypatch.setattr(demo.subprocess, "Popen", spawn)
    monkeypatch.delenv("FACTORLAB_DEMO_CATALOG",raising=False)
    monkeypatch.setenv("FACTORLAB_ORCA_CATALOG","/private/global")
    folder=tmp_path/"var/demo/agent-catalog"
    assert preview() is None
    folder.mkdir(parents=True)
    path=folder/"models.json"
    path.write_text('{"version":1,"agents":{}}')
    assert preview()==preview()==str(path)
    path.unlink()
    assert preview()==str(path)  # retained opt-in, not an implicit fallback
    assert "FACTORLAB_ORCA_CATALOG" not in demo.runtime_env(tmp_path)
    folder.rmdir()
    folder.symlink_to(tmp_path, target_is_directory=True)
    assert preview()==""
    monkeypatch.setenv("FACTORLAB_DEMO_CATALOG",str(tmp_path/"explicit.json"))
    assert preview()==str(tmp_path/"explicit.json")
