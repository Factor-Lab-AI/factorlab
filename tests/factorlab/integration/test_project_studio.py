"""Exercise the project-only Studio adapter over its controlled HTTP interface."""

import json
import shutil
import socket

import pytest
from fastapi.testclient import TestClient

from factorlab.__main__ import main
from factorlab.io.artifacts import Table, describe, publish
from factorlab.project import load_project
from factorlab.runs import execute, verify
from factorlab.scaffold import ProjectError, create
from factorlab.six import studio


@pytest.fixture(scope="module")
def original(tmp_path_factory):
    root = tmp_path_factory.mktemp("local") / "project"
    create(root)
    execute(load_project(root))
    return root


@pytest.fixture
def workspace(original, tmp_path):
    root = tmp_path / "copy"
    shutil.copytree(original, root)
    dist = tmp_path / "assets"
    dist.mkdir()
    (dist / "index.html").write_text("FactorLab Studio")
    return root, dist


def open_app(workspace):
    root, dist = workspace
    assert callable(getattr(studio, "project_app", None)), "Studio requires an explicit project"
    return studio.project_app(root, dist=dist)


def client(app):
    c = TestClient(app, base_url="http://127.0.0.1")
    token = c.get("/api/session").json()
    c.headers.update({token["csrf_header"]: token["csrf_token"], "Origin": "http://127.0.0.1"})
    return c


def job(layer="L2", plugin="drift", **kwargs):
    return dict(dict(name="test", layer=layer, dataset="project", generations=1, iterations=1,
                     candidates=1, patience=0, min_delta=0.0, budget=1, seed=7,
                     profile_id="", params={"plugin": plugin}), **kwargs)


def send(c, payload, action="start", resource="jobs", key="cmd", status=200):
    body = dict(command_id=key, action=action, payload=payload)
    response = c.post("/api/studio/" + resource, json=body)
    assert "PRIVATE_SENTINEL" not in response.text
    assert response.status_code == status, response.text
    return response.json()


def test_no_creation_on_start_without_success_and_port_validation(capsys, tmp_path):
    root = tmp_path / "user"
    create(root)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = str(s.getsockname()[1])
    for args, code in [(["--port", port], "NO_RUN"), (["--seconds", "nan"], "INVALID_INTERVAL"),
                       (["--port", "99999"], "INVALID_PORT")]:
        assert main(["studio", "--project", str(root), *args]) == 1
        assert json.loads(capsys.readouterr().err)["error"] == code
    assert not (root / "artifacts").exists()


@pytest.mark.parametrize("search", ["{ bad = [1] }", "{ lookback = [] }", "{ lookback = [true] }",
                                    "{ lookback = [3, 3] }", "{ lookback = [3, 5.0] }",
                                    "{ lookback = [3, 4] }", "true"])
def test_search_space_requires_registered_defaults(workspace, search):
    root, _ = workspace
    path = root / "factorlab.toml"
    assert 'search = { lookback = [5, 3, 8] }' in path.read_text()
    path.write_text(path.read_text().replace("{ lookback = [5, 3, 8] }", search))
    with pytest.raises(ProjectError, match="INVALID_SEARCH_SPACE"):
        load_project(root)


def test_project_guards_and_public_projection(workspace):
    root, _ = workspace
    app = open_app(workspace)
    run = verify(root)
    with TestClient(app, base_url="http://127.0.0.1") as anon:
        assert anon.get("/").text == "FactorLab Studio"
        assert anon.get("/api/studio/options").status_code == 401
        assert anon.get("/api/session", headers={"host": "remote.org"}).status_code == 403
        assert anon.get("/api/session", headers={"origin": "http://remote.org"}).status_code == 403
        anon.get("/api/session")
        assert anon.post("/api/studio/jobs", json={}).status_code == 403
    with client(app) as c:
        assert c.post("/api/studio/jobs", content=b"hi").status_code == 415
        for endpoint in ("/api/studio/jobs", "/api/simulation/commands"):
            assert c.post(endpoint, json={"value": "a" * 1048576}).status_code == 413
        assert c.get("/api/studio/events", headers={"Last-Event-ID": "-5"}).status_code == 422
        assert c.get("/api/studio/unknown").status_code == 404
        assert c.get("/api/studio/jobs/unknown").status_code == 404
        assert c.get("/api/studio/options?path=../outside").status_code == 422
        options = c.get("/api/studio/options").json()
        assert options["project_id"] == run.summary["project_id"]
        assert options["run_id"] == run.summary["run_id"]
        assert options["releases"] == run.summary["releases"]
        assert options["catalog"]["L2"] == [dict(id="drift", version="1.0", params={"lookback": 5},
                                                   choices={"lookback": [5, 3, 8]})]
        assert options["catalog"]["L3"][0]["id"] == "trend_score"
        assert options["catalog"]["L4"][0]["id"] == "leaders"
        model = describe(run.release("model"))["release_sha256"]
        url = f"/api/artifacts/table?release_sha256={model}&table=model_state"
        assert "state_json" not in c.get(url).json()["columns"]
        assert c.get(url + "&columns=state_json").status_code == 422
        assert c.get(url + "&sql=select+1").status_code == 422
        assert c.get("/api/studio/jobs/not-a-run/years.csv").status_code == 404
        assert c.get("/api/trace?release_sha256=" + model).status_code == 200
        public = publish(run.root, kind="dataset", name="PRIVATE_SENTINEL", version="1",
                         tables={"test": Table({"key": "text"}, ["key"], [{"key": "a"}])})
        foreign = describe(public)["release_sha256"]
        result = c.get("/api/artifacts")
        assert len(result.json()["items"]) == 5 and "PRIVATE_SENTINEL" not in result.text
        assert c.get("/api/artifacts/detail?release_sha256=" + foreign).status_code == 404


@pytest.mark.parametrize("params", [{"plugin":"unknown"}, {"plugin":"drift","path":"../b"},
                                    {"plugin":"../user"}, {"plugin":"drift","lookback":True},
                                    {"plugin":"drift","lookback":55}, {}, {"plugin": ["a"]}])
def test_unregistered_parameters_rejected_before_queue(workspace, params):
    with client(open_app(workspace)) as c:
        send(c, job(params=params), status=422)
        send(c, job(dataset="demo"), status=422)
        send(c, job(budget=10001), status=422)
        assert c.get("/api/studio/jobs").json() == []


@pytest.mark.parametrize("layer,plugin,kind", [("L2","drift","factor"), ("L3","trend_score","model"),
                                              ("L4","leaders","strategy")])
def test_job_output_is_private_search_only_and_resumes_exactly_once(workspace, layer, plugin, kind):
    root, _ = workspace
    app = open_app(workspace)
    runtime = app.state.studio
    index = (root / "artifacts/current.json").read_bytes()
    with client(app) as c:
        config = job(layer, plugin, candidates=2, budget=2)
        receipt = send(c, config)
        assert send(c, config) == receipt
        send(c, dict(config, name="new"), status=409)
        identity = receipt["run_id"]
        url = "/api/studio/jobs/" + identity
        runtime.advance()
        first = c.get(url).json()
        assert first["completed"] == 1 and first["trials"][0]["score"] is not None, first
        stale = dict(run_id=identity, expected_revision=0)
        assert not send(c, stale, "pause", key="pause", status=409).get("ok")
    another = open_app(workspace)
    runtime = another.state.studio
    with client(another) as c:
        assert send(c, config) == receipt
        runtime.advance()
        runtime.advance()
        detail = c.get(url).json()
        assert detail["state"] == "completed" and detail["completed"] == 2
        first, second = detail["trials"]
        assert first["metrics"]["params"] != second["metrics"]["params"]
        assert len(c.get("/api/artifacts").json()["items"]) == 5
        assert len(runtime.registry.changes(0)) >= 3
        for trial in detail["trials"]:
            metrics = trial["metrics"]
            assert metrics["scope"] == "search" and metrics["inputs"] == runtime.options["releases"]
            path = runtime.state / trial["artifact"]
            assert path.resolve().is_relative_to(runtime.state)
            manifest = describe(path, expected_sha=metrics["release_sha256"])
            assert manifest["kind"] == kind
            assert all(r["release_sha256"] in metrics["inputs"].values() for r in manifest["inputs"])
        assert (root / "artifacts/current.json").read_bytes() == index
        assert verify(root).summary["run_id"] == runtime.options["run_id"]


def test_manual_handoff_templates_and_scope(workspace):
    app = open_app(workspace)
    rt = app.state.studio
    with client(app) as c:
        profile = dict(name="local", provider="HANDOFF", mode="manual", model="reader")
        send(c, dict(profile, mode="compatible", base_url="http://forbidden"), "save", "profiles", status=422)
        profile_id = send(c, profile, "save", "profiles")["id"]
        config = job(profile_id=profile_id)
        send(c, dict(name="first", config=config), "save", "templates")
        assert c.get("/api/studio/templates").json()[0]["config"] == config
        run_id = send(c, config)["run_id"]
        rt.advance()
        detail = c.get("/api/studio/jobs/" + run_id).json()
        handoff = detail["handoff"]
        assert detail["state"] == "waiting" and handoff["context"]["binding"]["inputs"] == rt.options["releases"]
        data = dict(run_id=run_id, handoff_id=handoff["handoff_id"], proposal={"lookback": 8})
        send(c, dict(data, proposal={"lookback": 44}), "reply", key="reply", status=422)
        send(c, dict(data, handoff_id="wrong"), "reply", key="reply", status=422)
        send(c, data, "reply", key="reply")
        rt.advance()
        job_result = c.get("/api/studio/jobs/" + run_id).json()
        assert job_result["trials"][0]["metrics"]["params"]["lookback"] == 8
        assert len(c.get("/api/studio/records").json()) == 4


def test_books_revision_control_and_worker_ownership(workspace):
    app = open_app(workspace)
    rt = app.state.studio
    with client(app) as c:
        plan, = c.get("/api/studio/plans").json()
        assert plan["symbols"] == list("ABCD")
        data = dict(plan, name="account", mode="replay", frequency="1d")
        receipt = send(c, data, resource="books")
        assert send(c, data, resource="books") == receipt
        account = receipt["account_id"]
        rt.tick()
        rt.tick()
        url = "/api/studio/books/" + account
        detail = c.get(url).json()
        assert detail["fills"][0]["row_trace"]["complete"]
        for action in ["pause","resume","stop"]:
            ctl = dict(account_id=account, expected_revision=detail["revision"])
            send(c, ctl, action, "books", action)
            detail = c.get(url).json()
        assert detail["state"] == "stopped"
        with rt.workers(60):
            with pytest.raises(ValueError, match="ALREADY_RUNNING"):
                with rt.workers(60):
                    pytest.fail("second writer")
        with pytest.raises(ValueError, match="INVALID_INTERVAL"):
            with rt.workers(0):
                pytest.fail("bad clock")


def test_other_project_and_modified_code_cannot_rebind_an_existing_service(workspace, tmp_path):
    app = open_app(workspace)
    root, dist = workspace
    other = tmp_path / "other"
    create(other, "project")
    execute(load_project(other))
    with client(app) as a, client(open_app((other, dist))) as b:
        send(a, job())
        assert b.get("/api/studio/jobs").json() == []
        assert b.get("/api/studio/records").json() == []
        assert a.get("/api/studio/options").json()["project_id"] != b.get("/api/studio/options").json()["project_id"]
        plugin = root / "models/regression.py"
        plugin.write_text(plugin.read_text() + "\n# dirty\n")
        with pytest.raises(ProjectError, match="PROJECT_CHANGED"):
            open_app(workspace)
        send(a, job(), key="again", status=409)
    target = tmp_path / "private"
    state = app.state.studio.state
    state.rename(target)
    state.symlink_to(target, target_is_directory=True)
    with pytest.raises(ProjectError, match="UNSAFE_PROJECT_PATH"):
        open_app(workspace)


def test_model_center_profiles_and_role_templates(workspace, monkeypatch, tmp_path):
    # Reading settings is passive, including on hosts with a CLI on PATH.
    fake_bin = tmp_path / 'bin'
    fake_bin.mkdir()
    spy = tmp_path / 'should-never-run'
    cli = fake_bin / 'codex'
    cli.write_text(f"#!/bin/sh\necho called >> '{spy}'\necho 1.2.3\n")
    cli.chmod(0o700)
    monkeypatch.setenv('PATH', str(fake_bin))
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    monkeypatch.delenv("FACTORLAB_CHANNELS_CATALOG", raising=False)
    (tmp_path / 'models_cache.json').write_text(json.dumps({"models": [
        {"visibility": "list", "slug": "test-cli", "supported_reasoning_levels": [{"effort": "high"}]}]}))
    models = [{"id": "small", "efforts": ["low", "high"]}]
    monkeypatch.setenv("FACTORLAB_HTTP_MODELS", json.dumps({"LOCAL": models}))
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("FACTORLAB_LOCAL_API_KEY", "PRIVATE_SENTINEL")
    cfg = tmp_path / "approved.json"
    cfg.write_text(json.dumps({"commands": [dict(provider="LAB", name="Local", models=models,
        executable=str(cli), args=["--model", "{model}", "--effort", "{effort}"], timeout_s=5)]}))
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(cfg))
    with client(open_app(workspace)) as c:
        res = c.get("/api/studio/channels")
        assert res.status_code == 200
        assert str(tmp_path) not in res.text and "PRIVATE_SENTINEL" not in res.text
        assert "executable" not in res.text and "localhost" not in res.text
        channels = {item["provider"]: item for item in res.json()}
        assert channels["CODEX"]["models"] == [{"id": "test-cli", "efforts": ["high"]}]
        assert channels["LAB"]["mode"] == "command" and channels["LOCAL"]["mode"] == "compatible"
        assert channels["LAB"]["models"] == channels["LOCAL"]["models"] == models
        assert channels["CODEX"]["installed"] is True
        roles = dict(lead="", researcher="", engineer="", reviewer="", analyst="")
        assert c.get("/api/studio/team").json() == roles
        profile = dict(name="local", provider="LAB", mode="command", model="small",
                       effort="high", revision=channels["LAB"]["revision"])
        for override in (dict(executable=str(cli)), dict(effort="medium"), dict(model="unknown"),
                         dict(revision="f"*64), dict(args=[]), dict(id="worker")):
            send(c, profile | override, "save", "profiles", status=422)
        key = send(c, profile, "save", "profiles")["id"]
        low = send(c, profile | dict(effort="low"), "save", "profiles", "other")["id"]
        assert key != low
        assert send(c, profile, "save", "profiles")["id"] == key
        send(c, profile | dict(effort="low"), "save", "profiles", status=409)
        assert len(c.get("/api/studio/profiles").json()) == 2
        for provider, mode, model in [("CODEX", "cli", "test-cli"), ("LOCAL", "compatible", "small")]:
            send(c, dict(profile, provider=provider, mode=mode, model=model,
                         revision=channels[provider]["revision"]), "save", "profiles", provider)
        plain = dict(name="buddy", provider="SELF", mode="compatible", model="private")
        send(c, plain, "save", "profiles", "http")
        send(c, plain | dict(api_key="PRIVATE_SENTINEL"), "save", "profiles", "bad", 422)
        result = send(c, {"profile_id": key}, "check", "team", "static")
        assert result == dict(ok=True, ready=True, reason="CONFIGURED")
        for action in ["test", "probe"]:
            result = send(c, {"profile_id": key}, action, "team", action)
            assert result == dict(ok=True, ready=False, reason="MODEL_CALLS_DISABLED")
        roles.update(researcher=key, reviewer="manual")
        send(c, {"roles": dict(roles, analyst="absent")}, "save", "team", "bad", 422)
        send(c, {"roles": roles}, "save", "team")
        team = dict(name="Review", roles=roles, role_limits={"researcher": 2})
        send(c, dict(team, role_limits={"lead": True}), "save", "teams", status=422)
        send(c, dict(team, role_limits={"missing": 1}), "save", "teams", status=422)
        team_id = send(c, team, "save", "teams")["id"]
        assert c.get("/api/studio/team").json() == roles
        assert not spy.exists()
    with client(open_app(workspace)) as c:
        assert c.get("/api/studio/team").json() == roles
        assert c.get("/api/studio/teams").json() == [dict(team, id=team_id)]
        send(c, {"roles": roles}, "save", "team")
        send(c, {"roles": dict(roles, researcher=low)}, "save", "team", "change")
        assert c.get("/api/studio/teams").json()[0]["roles"]["researcher"] == key
        assert c.get("/api/studio/team").json()["researcher"] == low
        assert not spy.exists()
        cli.write_text("#!/bin/sh\nexit 3\n")
        send(c, profile, "save", "profiles", "stale", 422)
        assert not spy.exists()
