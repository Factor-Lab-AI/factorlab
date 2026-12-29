"""The standalone adapter must keep Studio 2.1's stages on the current plugin."""
import pytest

from test_project_studio import client, job, open_app, original, send, workspace


def team(*, limit=2, caps=None, **people):
    roles = dict(lead="", researcher="", engineer="", reviewer="", analyst="")
    roles.update(people)
    return dict(version=2, mode="explore", hypothesis="", formula="", roles=roles,
                max_calls=limit, role_limits={} if caps is None else caps)


def test_manual_team_research(workspace):
    app = open_app(workspace)
    rt = app.state.studio
    design = team(lead="manual", researcher="manual", engineer="manual", reviewer="manual", analyst="manual")
    config = job(design=design, candidates=2, budget=2)
    with client(app) as c:
        response = c.post("/api/studio/jobs", json=dict(action="start", command_id="go", payload=config))
        assert response.status_code == 200
        rid = response.json()["run_id"]
        first = [("lead", {"note": "select a short window"}), ("researcher", {"lookback": 8}),
                 ("engineer", {"lookback": 3}), ("reviewer", {"approve": True})]
        second = [("analyst", {"note": "repeat with new window"}), *first[:2],
                  ("engineer", {"lookback": 8}), ("reviewer", {"approve": False})]
        for index, stages in enumerate((first, second)):
            for role, proposal in stages:
                rt.advance()
                row = c.get("/api/studio/jobs/" + rid).json()
                assert row["state"] == "waiting" and row["config"]["design"] == design
                hand = row["handoff"]
                ctx = hand["context"]
                binding = ctx["binding"]
                assert ctx["role"] == binding["role"] == role
                assert ctx["index"] == index and binding["profile_id"] == "manual"
                assert binding["project_id"] == rt.options["project_id"]
                assert binding["inputs"] == rt.options["releases"] and binding["plugin"] == "drift"
                if role == "reviewer":
                    assert binding["planned"] == {"lookback": (3, 8)[index]}
                if role in ("researcher", "engineer"):
                    assert binding["allowed"]["lookback"] == {"type": "int", "enum": [5, 3, 8]}
                key = f"{role}-{index}"
                reply = dict(run_id=rid, handoff_id=hand["handoff_id"], proposal=proposal)
                send(c, dict(reply, proposal={"unknown": 3}), "reply", key="bad-"+key, status=422)
                send(c, reply, "reply", key=key)
            rt.advance()
        result = c.get("/api/studio/jobs/" + rid).json()
        assert len(result["stages"]) == 9
        assert result["trials"][0]["metrics"]["params"] == {"lookback": 3}
        assert result["trials"][1]["error"] == "REVIEW_REJECTED"
        assert result["trials"][1]["metrics"]["params"] == {"lookback": 8}
        assert not result["trials"][1]["artifact"]


@pytest.mark.parametrize("bad", [
    dict(mode="improve"), dict(formula="x"), dict(version=True), dict(max_calls=True),
    dict(max_calls=10001), dict(roles={"lead":"manual"}), dict(role_limits={"lead":-1}),
    dict(service_pins={"manual":"a"*64}), dict(parent={"run_id":"123", "index":0}),
])
def test_reject_invalid_team_design(workspace, bad):
    with client(open_app(workspace)) as c:
        send(c, job(design=team(reviewer="manual") | bad), status=422)
        assert c.get("/api/studio/jobs").json() == []


def test_fixed_params_cannot_be_changed_and_templates_do_not_grant_calls(workspace):
    app = open_app(workspace)
    rt = app.state.studio
    with client(app) as c:
        cfg = job(design=team(researcher="manual"), params={"plugin":"drift", "lookback":5})
        send(c, dict(name="one", config=dict(cfg, confirm_calls=True)), "save", "templates", status=422)
        send(c, dict(name="one", config=cfg), "save", "templates")
        assert c.get("/api/studio/templates").json()[0]["config"] == cfg
        rid = send(c, cfg)["run_id"]
        rt.advance()
        detail = c.get("/api/studio/jobs/" + rid).json()
        hand = detail["handoff"]
        assert set(hand["context"]["binding"]["allowed"]) == {"note"}
        reply = {"run_id":rid, "handoff_id":hand["handoff_id"]}
        send(c, dict(reply, proposal={"lookback":8}), "reply", key="bad", status=422)
        send(c, dict(reply, proposal={"note":"Keep the configured candidate."}), "reply", key="ok")
        rt.advance()
        assert rt.jobs.detail(rid)["trials"][0]["metrics"]["params"] == {"lookback":5}
