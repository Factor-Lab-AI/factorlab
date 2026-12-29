"""State, session and search bindings must survive a long-running server."""
import asyncio
import json
import shutil
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from factorlab.io.artifacts import read_rows
from factorlab.io.causal import parse_instant
from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.scaffold import create
from factorlab.six.studio import project_app


@pytest.fixture(scope="module")
def origin(tmp_path_factory):
    path = tmp_path_factory.mktemp("running") / "project"
    create(path)
    execute(load_project(path))
    return path


@pytest.fixture
def app(tmp_path, origin):
    root = tmp_path / "project"
    shutil.copytree(origin, root)
    site = tmp_path / "assets"
    site.mkdir()
    return project_app(root, dist=site)


@pytest.fixture
def browser(app):
    with TestClient(app, base_url="http://127.0.0.1") as c:
        token = c.get("/api/session").json()
        c.headers.update({token["csrf_header"]: token["csrf_token"], "Origin": "http://127.0.0.1"})
        yield c


def job(layer, plugin):
    return dict(name="study", layer=layer, dataset="project", generations=1, iterations=1,
                candidates=1, patience=0, min_delta=0.0, budget=1, seed=3,
                profile_id="", params={"plugin": plugin})


def ctx():
    return dict(index=0, run_id="one", proposal={}, generation=1, iteration=1, candidate=1)


@pytest.mark.parametrize("target", ["studio.sqlite", "studio_jobs.sqlite", "books", "binding.json", "state"])
def test_replaced_state_is_rejected_before_any_http_read(tmp_path, app, browser, target):
    rt = app.state.studio
    outside = tmp_path / "outside"
    current = rt.state if target == "state" else rt.state / target
    current.rename(outside)
    current.symlink_to(outside, target_is_directory=outside.is_dir())
    for route in ("options", "jobs", "books", "profiles", "records"):
        r = browser.get("/api/studio/" + route)
        assert r.status_code == 409, route
        assert "PROJECT_CONFLICT" in r.text and str(tmp_path) not in r.text


def test_missing_binding_is_never_recreated_by_a_read(app, browser):
    state = app.state.studio.state
    marker = state / "binding.json"
    marker.unlink()
    assert browser.get("/api/workspaces").status_code == 409
    assert not marker.exists()


@pytest.mark.parametrize("port", ["advance", "tick"])
def test_replaced_state_stops_private_clock_before_any_access(app, tmp_path, port, monkeypatch):
    rt = app.state.studio
    path = rt.state / "binding.json"
    path.write_text("{}")
    monkeypatch.setattr(rt.jobs, "step", lambda: pytest.fail("must not access a different queue"))
    monkeypatch.setattr(rt.books, "list", lambda: pytest.fail("must not access a different ledger"))
    with pytest.raises(ValueError, match="PROJECT_CONFLICT"):
        getattr(rt, port)()


def test_old_server_does_not_serve_after_project_activates_another_run(app, browser):
    rt = app.state.studio
    config = rt.project.root / "configs/replay.toml"
    before = config.read_bytes()
    config.write_bytes(before.replace(b"fee_bps = 3", b"fee_bps = 7"))
    new = execute(load_project(rt.project.root))
    assert new.summary != rt.run.summary
    config.write_bytes(before)  # The active run changed, even if code is identical again.
    for endpoint in ("/api/studio/plans", "/api/artifacts", "/api/studio/jobs", "/api/trace"):
        assert browser.get(endpoint).status_code == 409
    with pytest.raises(ValueError, match="PROJECT_CONFLICT"):
        rt.advance()


@pytest.mark.parametrize("change", ["score", "label", "params", "metric", "scope"])
def test_interrupted_search_only_reuses_a_record_bound_to_the_actual_metric(app, change):
    rt = app.state.studio
    config = job("L2", "drift")
    first = rt.evaluate(config, ctx())
    assert first == rt.evaluate(config, ctx())
    record, = (rt.state / "search").glob("*/result.json")
    data = json.loads(record.read_bytes())
    if change in {"score", "label"}:
        data[change] = 678 if change == "score" else "PRIVATE_SENTINEL"
    else:
        data["metrics"][change] = {"lookback": 731} if change == "params" else "PRIVATE_SENTINEL"
    record.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="EVALUATION_FAILED"):
        rt.evaluate(config, ctx())


def test_factor_settlement_cannot_see_decision_day_revisions(app):
    rt = app.state.studio
    out = rt.evaluate(job("L2", "drift"), ctx())
    end = rt.project.source().sessions[rt.project.research["search_end"]]["bar_end"]
    fold, = read_rows(rt.state / out["artifact"], "fold")
    assert parse_instant(fold["as_of"]) <= parse_instant(end) + timedelta(microseconds=1)
    assert fold["signal_end_excl"] == end


def test_strategy_trial_binds_benchmark_to_search_window_only(app, monkeypatch):
    from factorlab import strategy

    rt = app.state.studio
    run_strategy = strategy.run_strategy
    captured = []

    def record(**kwargs):
        captured.extend(kwargs["config"].benchmark_nav)
        return run_strategy(**kwargs)

    monkeypatch.setattr(strategy, "run_strategy", record)
    rt.evaluate(job("L4", "leaders"), ctx())
    end = rt.project.source().sessions[rt.project.research["search_end"]]["bar_end"]
    assert max(captured) < end


def test_stream_checks_scope_after_headers_even_on_reconnect(app, browser):
    rt = app.state.studio
    first = browser.post("/api/studio/jobs", json={
        "action": "start", "command_id": "alpha", "payload": job("L2", "drift")})
    assert first.status_code == 200
    # Hold the stream open, change only the server's live binding, then request more.
    async def listen():
        class Connection:
            async def is_disconnected(self):
                return False
        endpoint = next(r.endpoint for r in app.routes if getattr(r, "path", None) == "/api/studio/events")
        request = Connection()
        request.headers = {"last-event-id": "0"}
        feed = (await endpoint(request)).body_iterator
        assert "retry:" in await anext(feed)
        (rt.state / "binding.json").write_text("{}")
        with pytest.raises(StopAsyncIteration):
            await asyncio.wait_for(anext(feed), 2)

    asyncio.run(listen())


@pytest.mark.parametrize("change", ["name", "version", "kind", "digest", "artifact"])
def test_interrupted_trial_requires_precise_release_key_and_path(app, change):
    """Retrospective regression for the stricter original recovery check."""
    from factorlab.six.trials import _result

    rt = app.state.studio
    config = job("L2", "drift")
    out = rt.evaluate(config, ctx())
    artifact = out["artifact"]
    path = rt.state / artifact
    pins = dict(rt.options["releases"])
    key, = (k for k in pins if k.startswith("dataset/"))
    if change == "artifact":
        artifact += "-other"
    elif change == "digest":
        pins[key] = "f" * 64
    else:
        parts = key.split("/")
        parts[["kind", "name", "version"].index(change)] += "-other"
        pins["/".join(parts)] = pins.pop(key)
    with pytest.raises(ValueError, match="TRIAL_MISMATCH"):
        _result(path, artifact, {**rt.options, "releases": pins}, config,
                "drift", out["metrics"]["params"], "mean_rank_ic")
