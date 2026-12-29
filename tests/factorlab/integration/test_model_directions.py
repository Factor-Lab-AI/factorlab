"""Track the exact public projection crossing a verified project handoff."""

import json

import pytest

from factorlab.jobs import bridge
from test_project_studio import job, original, send, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team


def test_consented_directions_follow_their_candidate_and_change_the_model_input(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:1234/v1")
    profile = dict(provider="LOCAL", mode="compatible", name="PRIVATE_PROFILE", model="unit")
    pid = send(model.c, profile, "save", "profiles", "http")["id"]
    design = team(lead=pid, researcher=pid, analyst=pid, limit=5)
    design["hypothesis"] = "Compare short and long windows"
    cfg = job(name="PRIVATE_JOB", candidates=2, budget=2, design=design, confirm_calls=True)
    rt = model.rt

    def play(key, lead, review):
        prompts = []
        replies = iter([{"note": lead}, {"lookback": 3, "note": "PRIVATE_RESEARCHER"},
                        {"note": review}, {"note": "second goal"}, {"lookback": 8}])

        def propose(*args):
            prompts.append(json.loads(json.loads(args[-2])["messages"][1]["content"]))
            content = json.dumps(next(replies))
            return json.dumps({"choices": [{"message": {"content": content}}]}).encode()

        monkeypatch.setattr(bridge, "_post_json", propose)
        rid = send(model.c, cfg, key=key)["run_id"]
        for _ in range(8):
            rt.advance()
            rt.bridge()
        detail = model.c.get("/api/studio/jobs/" + rid).json()
        assert detail["state"] == "completed"
        assert [row["role"] for row in detail["model_calls"]] == [
            "lead", "researcher", "analyst", "lead", "researcher"
        ]
        return prompts

    a = play("first", "short window", "try weeks")
    b = play("second", "long window", "try months")
    assert a[1] != b[1] and a[3] != b[3]
    for prompts, lead, review in ((a, "short window", "try weeks"), (b, "long window", "try months")):
        base = {"hypothesis": design["hypothesis"]}
        assert [p.get("directions") for p in prompts] == [
            base, dict(base, lead=lead), base, dict(base, analyst=review),
            dict(base, analyst=review, lead="second goal"),
        ]
        assert "PRIVATE_" not in str(prompts) and pid not in str(prompts)
        assert ["history" in p for p in prompts] == [False, False, True, False, False]


@pytest.mark.parametrize("note", [
    "Use the shorter window", "称" * 500, "file:///tmp/PRIVATE_KEY", "see /private/var/local",
    "token=PRIVATE_KEY", "Bearer PRIVATE_KEY", "x\nnew", "https://private.example",
    "签名 api_key:PRIVATE_KEY", "contact a@example.com", "执行 `pwd`",
])
def test_manual_direction_reaches_command_only_when_safe(model, monkeypatch, note):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    design = team(lead="manual", researcher=model.first)
    design["hypothesis"] = "API_KEY=PRIVATE_KEY"
    rid = send(model.c, job(design=design, confirm_calls=True))["run_id"]
    rt = model.rt
    rt.advance()
    hid = rt.jobs.detail(rid)["handoff"]["handoff_id"]
    send(model.c, dict(run_id=rid, handoff_id=hid, proposal={"note": note}), "reply", key="manual")
    rt.advance()
    rt.bridge()
    prompt = model.calls()[0][1]
    assert "PRIVATE_KEY" not in str(prompt)
    if note in ("Use the shorter window", "称" * 500):
        assert prompt.get("directions") == {"lead": note}
    else:
        assert "directions" not in prompt and note not in str(prompt)
