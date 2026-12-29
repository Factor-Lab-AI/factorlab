"""Same plugin names and command IDs in independent local projects and runs."""
import json
from contextlib import contextmanager

import pytest

from factorlab.jobs import bridge, call_log, channels_cli, team as team_store
from factorlab.jobs.registry import Registry
from test_model_projects import custom_workspace
from test_project_studio import client, execute, job, load_project, open_app, original, send, workspace
from test_studio_model_roles import team

__all__ = ["original", "workspace"]


def test_same_plugin_and_same_names_in_two_roots_and_two_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:1234/v1")
    for name in ("FACTORLAB_HTTP_MODELS", "FACTORLAB_CHANNELS_FILE", "FACTORLAB_CHANNELS_CATALOG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(channels_cli, "discover", lambda _supplement: [])
    requests = []
    def respond(*args):
        body = json.loads(args[-2])
        requests.append(body["model"])
        return b'{"choices":[{"message":{"content":"{\\"WindowDays\\":8}"}}]}'
    monkeypatch.setattr(bridge, "_post_json", respond)

    snapshots = []
    resources = ("channels", "profiles", "team", "teams", "templates", "jobs", "records")
    for folder, own, foreign in (("one", "scopeOne", "scopeTwo"), ("two", "scopeTwo", "scopeOne")):
        path = tmp_path / folder
        path.mkdir()
        base = custom_workspace(path)
        app = open_app(base)
        rt = app.state.studio
        with client(app) as c:
            assert c.get("/api/studio/team").json() == team()["roles"]
            for resource in ("profiles", "teams", "templates", "records", "jobs"):
                assert c.get("/api/studio/" + resource).json() == []
            if snapshots:
                other_pid, other_rid, _ = snapshots[0]
                send(c, {"roles":team(lead=other_pid)["roles"]}, "save", "team", "foreign", 422)
                assert c.get("/api/studio/jobs/" + other_rid).status_code == 404
                assert call_log.list_calls(rt.state, other_rid) == []
            profile = dict(name="same", mode="compatible", provider="LOCAL", model=own)
            pid = send(c, profile, "save", "profiles", "same-id")["id"]
            design = team(researcher=pid)
            roles = design["roles"]
            send(c, {"roles": roles}, "save", "team", "same-id")
            send(c, dict(name="same", roles=roles, role_limits={}), "save", "teams", "same-id")
            cfg = job(plugin="wave_a", design=design)
            send(c, dict(name="same", config=cfg), "save", "templates", "same-id")
            rid = send(c, dict(cfg, confirm_calls=True), key="same-id")["run_id"]
            rt.advance()
            rt.bridge()
            rt.advance()
            current = c.get("/api/studio/jobs/" + rid).json()
            assert current["state"] == "completed" and current["model_calls"][0]["model"] == own
            for resource in resources:
                res = c.get("/api/studio/" + resource)
                assert res.status_code == 200 and foreign not in res.text
            assert c.get("/api/studio/team").json() == roles
            events = rt.registry.changes(0)
            assert {"profiles","team","teams","templates","jobs"} <= {r["resource"] for r in events}
            assert rt.registry.changes(events[1]["seq"]) == events[2:]
            assert own not in str(events) and foreign not in str(events)
            snapshots.append((pid, rid, rt.options["project_id"]))
    assert requests == ["scopeOne", "scopeTwo"]
    assert all(a != b for a, b in zip(*snapshots))
    root, _ = base
    with client(app) as stale:
        path = root / "configs/research.toml"
        path.write_text(path.read_text().replace("seed = 7", "seed = 9"))
        new = execute(load_project(root))
        assert new.summary["run_id"] != rt.options["run_id"]
        assert stale.get("/api/studio/profiles").status_code == 409
    with client(open_app(base)) as c:
        assert c.get("/api/studio/team").json() == roles
        for resource in ("profiles", "teams", "templates"):
            items = c.get("/api/studio/" + resource).json()
            assert len(items) == 1 and items[0]["name"] == "same"
            assert foreign not in str(items)
        assert c.get("/api/studio/profiles").json()[0]["id"] == pid
        assert c.get("/api/studio/profiles").json()[0]["model"] == own
        for resource in ("records", "jobs"):
            assert c.get("/api/studio/" + resource).json() == []
        assert c.get("/api/studio/jobs/" + rid).status_code == 404
        send(c, {"roles":team(lead=snapshots[0][0])["roles"]}, "save", "team", "foreign", 422)
        assert send(c, cfg, key="no-grant", status=422)["code"] == "MODEL_CONFIRMATION_REQUIRED"
    assert requests == ["scopeOne", "scopeTwo"]


@pytest.mark.parametrize("committed", [False, True])
def test_recover_legacy_team_receipt(workspace, monkeypatch, tmp_path, committed):
    # Legacy team.json was written separately. Exercise its original crash boundary
    # on the standalone run-local registry, which still supports recovery of those intents.
    rt = open_app(workspace).state.studio
    rt.state = tmp_path / "legacy"
    rt.registry = Registry(rt.state)
    roles = team(engineer="manual")["roles"]
    save = team_store.save
    def interrupt(*args):
        if committed:
            save(*args)
        raise SystemExit
    with monkeypatch.context() as patch:
        patch.setattr(team_store, "save", interrupt)
        with pytest.raises(SystemExit):
            rt.registry.dispatch(rt, "team", "save", {"roles":roles}, "interrupted")
    with pytest.raises(ValueError, match="IDEMPOTENCY_CONFLICT"):
        rt.registry.dispatch(rt, "team", "save", {"roles":team()["roles"]}, "interrupted")
    rt.registry = Registry(rt.state)
    rt.registry.recover(rt)
    assert rt.team() == (roles if committed else team()["roles"])
    assert len(rt.registry.list("records")) == int(committed)
    assert rt.registry.dispatch(rt, "team", "save", {"roles":roles}, "interrupted") == {
        "ok":True, "roles":roles,
    }
    assert len(rt.registry.list("records")) == 1


@pytest.mark.parametrize("committed", [False, True])
def test_recover_default_team_receipt(workspace, monkeypatch, committed):
    rt = open_app(workspace).state.studio
    roles = team(engineer="manual")["roles"]
    db = rt.registry._db

    @contextmanager
    def interrupt(*, attach=False):
        with db(attach=attach) as conn:
            yield conn
            if not committed:
                raise SystemExit
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(rt.registry, "_db", interrupt)
        with pytest.raises(SystemExit):
            rt.registry.dispatch(rt, "team", "save", {"roles": roles}, "interrupted")
    rt = open_app(workspace).state.studio
    assert rt.team() == (roles if committed else team()["roles"])
    assert len(rt.registry.list("records")) == int(committed)
    assert rt.registry.dispatch(rt, "team", "save", {"roles": roles}, "interrupted") == {
        "ok": True, "roles": roles,
    }
    with pytest.raises(ValueError, match="IDEMPOTENCY_CONFLICT"):
        rt.registry.dispatch(rt, "team", "save", {"roles":team()["roles"]}, "interrupted")
    assert len(rt.registry.list("records")) == 1
    first = rt.registry.preferences()["roles"]["id"]
    rt.registry.dispatch(rt, "team", "save", {"roles": team()["roles"]}, "changed")
    second = rt.registry.preferences()["roles"]["id"]
    payload = {"kind": "roles", "id": first, "expected_revision": second}
    cursor = rt.registry.changes(0)[-1]["seq"]
    rt.registry.dispatch(rt, "preferences", "restore", payload, "restore")
    assert rt.team() == roles
    assert {e["resource"] for e in rt.registry.changes(cursor)} == {"team", "preferences"}
