"""An HTTP alias cannot silently retarget a running research call."""

import pytest

from factorlab.jobs import bridge, providers
from test_project_studio import open_app, original, workspace


@pytest.fixture
def service(workspace, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://localhost:65530/v1")
    rt = open_app(workspace).state.studio
    calls = []
    pid = rt.registry.dispatch(
        rt,
        "profiles",
        "save",
        dict(name="HTTP", mode="compatible", provider="LOCAL", model="abc"),
        "p",
    )["id"]

    def fake(*args):
        calls.append("charged")
        return {"note": "check"}

    monkeypatch.setattr(bridge, "request_proposal", fake)
    cfg = dict(
        name="test",
        layer="L2",
        dataset="project", confirm_calls=True,
        params={"plugin":"drift"},
        generations=1,
        candidates=1,
        budget=1,
        iterations=1,
        patience=0,
        min_delta=0,
        seed=7,
        profile_id="",
        design=dict(
            version=2,
            mode="explore",
            hypothesis="test",
            formula="",
            max_calls=2,
            roles=dict(lead=pid, researcher="", engineer="", reviewer="", analyst=""),
        ),
    )
    return rt, cfg, pid, calls


def test_pin_endpoint(service, monkeypatch):
    rt, cfg, pid, calls = service
    rid = rt.registry.dispatch(rt, "jobs", "start", cfg, "run")["run_id"]
    rt.advance()
    frozen = rt.jobs.detail(rid)["config"]
    assert pid in frozen["design"].get("service_pins", {})
    assert "localhost" not in str(frozen)
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://localhost:65529/v1")
    rt.bridge()
    assert not calls
    assert rt.model_detail(rt.jobs.detail(rid))["model_calls"][-1]["error"] == "ENDPOINT_CHANGED" and rt.jobs.detail(rid)["state"] == "waiting"
    with pytest.raises(ValueError, match="ENDPOINT_CHANGED"):
        rt.prepare_job(dict(frozen, confirm_calls=True))


def test_no_invalid_targets(service, monkeypatch):
    rt, cfg, pid, calls = service
    for value in [True, {pid: "a" * 64}, {"key": "bad"}]:
        with pytest.raises(ValueError):
            rt.prepare_job(dict(cfg, design=dict(cfg["design"], service_pins=value)))
    assert not calls


def test_no_implicit_remote(service, monkeypatch):
    rt, cfg, pid, calls = service
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "https://invalid.example/v1")
    assert not providers.check(rt.registry.profile(pid))["ready"]
    with pytest.raises(ValueError, match="MODEL_UNAVAILABLE"):
        rt.prepare_job(cfg)
    assert not calls
