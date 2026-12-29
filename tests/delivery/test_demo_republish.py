"""New publication of a rejected candidate gets another chance, without spinning."""
from types import SimpleNamespace

from scripts import demo


def test_republished_verified_receipt_is_retried_after_a_transient_rejection(tmp_path, monkeypatch):
    root = tmp_path / "var/demo"
    root.mkdir(parents=True)
    marker = root / "current.json"
    versions = [(tmp_path / k, {"release": k}) for k in ("old", "next")]
    candidate = demo._encode(versions[1][1])
    marker.write_bytes(candidate)
    launches, checks = [], []
    def spawn(cmd, *, cwd, **kwargs):
        launches.append(cwd.name)
        return SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda timeout: 0)
    def select(_):
        checks.append(marker.read_bytes())
        if len(checks) == 1:
            raise SystemExit("DEMO_REBUILD_REQUIRED")
        return versions[1]
    tick = iter(("reject", "unchanged", "republished", "stop"))
    def wait(timeout):
        action = next(tick)
        if action == "republished":
            assert len(checks) == 1
            draft = root / "draft"
            draft.write_bytes(candidate)
            draft.replace(marker)
        return action == "stop"
    monkeypatch.setattr(demo, "select", select)
    monkeypatch.setattr(demo.subprocess, "Popen", spawn)
    outcome = demo.serve(tmp_path, versions[0], 8131, True, SimpleNamespace(wait=wait))
    assert launches == ["old", "next"]
    assert outcome == 0 and checks == [candidate, candidate]
