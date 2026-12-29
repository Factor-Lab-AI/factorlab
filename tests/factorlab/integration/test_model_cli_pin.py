"""An unchanged CLI launcher must not silently switch the running program."""

import json
import sys

import pytest

from factorlab.jobs import providers
from test_project_studio import job, open_app, original, send, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team


@pytest.fixture
def launcher(model, tmp_path, monkeypatch):
    log = tmp_path / "launcher-log"
    target = tmp_path / "current-version"
    entry = tmp_path / "bin" / "codex"
    entry.parent.mkdir()
    entry.write_text(f"""#!{sys.executable}
import os, sys
from pathlib import Path
target = Path({str(target)!r}).read_text()
os.execv(target, [target, *sys.argv[1:]])
""")
    entry.chmod(0o700)

    def replace(version, *, banner="", report=None):
        program = tmp_path / ("program-" + version)
        program.write_text(f"""#!{sys.executable}
import sys
from pathlib import Path
with open({str(log)!r}, 'a') as f:
    print({version!r}, sys.argv[1], file=f)
if sys.argv[1] == '--version':
    if {banner!r}:
        print({banner!r})
    print({report!r} if {report!r} is not None else 'codex-cli ' + {version!r})
    sys.exit(1 if {version!r} == 'broken' else 0)
if sys.argv[1] == 'exec':
    Path(sys.argv[sys.argv.index('-o') + 1]).write_text('{{"lookback":3}}')
""")
        program.chmod(0o700)
        target.write_text(str(program))

    replace("1.0.0")
    monkeypatch.setenv("PATH", str(entry.parent))
    monkeypatch.setenv("FACTORLAB_CHANNELS_CATALOG", json.dumps({"CODEX": [{"id":"unit","efforts":[]}]}))
    entry_row = next(r for r in model.c.get("/api/studio/channels").json() if r["provider"] == "CODEX")
    profile = dict(name="program", provider="CODEX", model="unit", effort="", mode="cli",
                   revision=entry_row["revision"])
    pid = send(model.c, profile, "save", "profiles", "cli")["id"]
    model.cli = pid
    model.switch = replace
    model.log = lambda: log.read_text().splitlines() if log.exists() else []
    model.cfg = job(design=team(researcher=pid), confirm_calls=True)
    return model


def test_restarted_job_rejects_a_changed_target_behind_the_same_launcher(launcher, workspace, monkeypatch):
    m = launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    send(m.c, dict(profile_id=m.cli), "probe", "team", "probe")
    result = send(m.c, m.cfg, key="go")
    rid = result["run_id"]
    m.rt.advance()
    m.switch("2.0.0")
    rt = open_app(workspace).state.studio
    assert rt.registry.dispatch(rt, "jobs", "start", m.cfg, "go") == result
    rt.bridge()
    rt.bridge()
    row = rt.model_detail(rt.jobs.detail(rid))
    assert not any("exec" in line for line in m.log())
    assert row["model_calls"][0]["error"] == "CHANNEL_REVISION_STALE"
    assert row["bridge_status"] == "manual_required"
    assert "1.0.0" not in str(row) and "2.0.0" not in str(row)
    retry = dict(profile_id=m.cli, handoff_id=row["handoff"]["handoff_id"], run_id=rid,
                 expected_revision=row["revision"], previous_id=row["model_calls"][0]["id"])
    with pytest.raises(ValueError, match="CHANNEL_REVISION_STALE"):
        rt.registry.dispatch(rt, "models", "retry", retry, "repin")
    m.switch("1.0.0")
    rt.registry.dispatch(rt, "models", "retry", retry, "retry")
    m.switch("3.0.0")
    rt.bridge()
    calls = rt.model_detail(rt.jobs.detail(rid))["model_calls"]
    assert len(calls) == 2 and calls[1]["error"] == "CHANNEL_REVISION_STALE"
    assert not any("exec" in line for line in m.log())


def test_no_version_process_during_discovery_or_unconfirmed_start(launcher, monkeypatch):
    m = launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    send(m.c, dict(profile_id=m.cli), "check", "team", "static")
    send(m.c, dict(profile_id=m.cli), "probe", "team", "off")
    send(m.c, m.cfg, key="disabled", status=422)
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    send(m.c, dict(m.cfg, confirm_calls=False), key="missing", status=422)
    send(m.c, dict(m.cfg, design=team(researcher=m.cli, limit=0)), key="zero")
    m.rt.advance()
    m.rt.bridge()
    assert m.log() == []


def test_successful_binding_is_checked_without_using_old_probe_cache(launcher, monkeypatch):
    m = launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    rid = send(m.c, m.cfg, key="ok")["run_id"]
    send(m.c, m.cfg, key="ok")
    m.rt.advance()
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    m.rt.bridge()
    assert m.log() == ["1.0.0 --version"]
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    m.rt.bridge()
    m.rt.advance()
    assert m.log() == ["1.0.0 --version", "1.0.0 --version", "1.0.0 exec"]
    assert m.rt.jobs.detail(rid)["state"] == "completed"


def test_unverifiable_or_unpinned_cli_cannot_infer(launcher, monkeypatch):
    m = launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    m.switch("broken")
    reply = m.c.post("/api/studio/jobs", json=dict(action="start", payload=m.cfg, command_id="broken"))
    assert reply.status_code == 422
    assert not m.rt.jobs.list()
    profile = m.rt.registry.profile(m.cli)
    with pytest.raises(ValueError, match="CHANNEL_REVISION_STALE"):
        providers.verify_pin(profile, None)
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    with pytest.raises(ValueError, match="MODEL_CALLS_DISABLED"):
        providers.endpoint_pin(profile)
    assert m.log() == ["broken --version"]


def test_version_banner_does_not_hide_a_later_cli_version(launcher, monkeypatch):
    m = launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    m.switch("1.2.3", banner="Starting Codex")
    body = dict(action="start", payload=m.cfg, command_id="banner")
    response = m.c.post("/api/studio/jobs", json=body)
    assert response.status_code == 200, response.text
    m.rt.advance()
    m.rt.bridge()
    m.rt.advance()
    assert m.rt.jobs.detail(response.json()["run_id"])["state"] == "completed"
    assert m.log() == ["1.2.3 --version", "1.2.3 --version", "1.2.3 exec"]


def test_cli_requires_its_own_version_line_before_start(launcher, monkeypatch):
    m = launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    reports = [
        "Using proxy at 127.0.0.1",
        "127.0.0.1",
        "codex-cli 127.0.0.1",
        "Python 3.12.13",
        "CodeBuddy CLI 1.2.3",
        "codex-cli 1.2.3 failed",
        "log: codex-cli 1.2.3",
        "codex-cli 1.2.3\ncodex-cli 2.0.0",
    ]
    for index, report in enumerate(reports):
        m.switch("1.2.3", banner="Starting Codex", report=report)
        body = dict(action="start", payload=m.cfg, command_id=f"invalid-{index}")
        response = m.c.post("/api/studio/jobs", json=body)
        assert response.status_code == 422, report
        assert response.json()["code"] == "MODEL_UNAVAILABLE"
        assert report not in response.text
    m.rt.advance()
    m.rt.bridge()
    assert m.log() == ["1.2.3 --version"] * len(reports)
    assert not m.rt.jobs.list()


def test_each_new_probe_reads_the_live_target_but_replay_does_not(launcher, monkeypatch):
    m = launcher
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")

    def probe(key):
        return send(m.c, {"profile_id": m.cli}, "probe", "team", key)

    ready = probe("first")
    assert ready == {"ok": True, "ready": True, "reason": "READY"}
    expected = ["1.0.0 --version", "1.0.0 login"]
    assert m.log() == expected

    m.switch("2.0.0", banner="Starting Codex", report="Using proxy at 127.0.0.1")
    assert probe("first") == ready
    assert m.log() == expected
    failed = probe("diagnostic")
    assert failed == {"ok": True, "ready": False, "reason": "PROBE_FAILED"}
    expected.append("2.0.0 --version")
    assert m.log() == expected

    m.switch("3.0.0", banner="Starting Codex")
    assert probe("diagnostic") == failed
    assert m.log() == expected
    assert probe("recovered") == ready
    expected.extend(["3.0.0 --version", "3.0.0 login"])
    assert m.log() == expected

    m.switch("broken")
    assert probe("broken") == failed
    expected.append("broken --version")
    assert m.log() == expected
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    assert probe("off")["reason"] == "MODEL_CALLS_DISABLED"
    assert m.log() == expected
    assert not m.rt.jobs.list()
