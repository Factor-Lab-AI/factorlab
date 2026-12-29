"""Compare command stdin with the public call log, including fixed argv."""

import json
import os
from pathlib import Path

from test_project_studio import job, original, send, workspace
from test_studio_model_calls import model
from test_studio_model_roles import team


def test_static_argv_passes_model_and_effort_to_the_command(model, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    catalog = Path(os.environ["FACTORLAB_CHANNELS_FILE"])
    definition = json.loads(catalog.read_text())
    definition["commands"][0].update(
        args=["--structured"],
        models=[{"id": "fast", "efforts": ["low", "high"]}, {"id": "full", "efforts": []}],
    )
    catalog.write_text(json.dumps(definition))
    rt, c = model.rt, model.c
    channels = c.get("/api/studio/channels").json()
    channel = next(row for row in channels if row["provider"] == "LAB")
    selections = [("fast", "low"), ("fast", "high"), ("full", "")]
    records = []
    for i, (name, effort) in enumerate(selections):
        profile = dict(name="same", provider="LAB", mode="command", model=name,
                       effort=effort, revision=channel["revision"])
        pid = send(c, profile, "save", "profiles", f"profile{i}")["id"]
        cfg = job(design=team(researcher=pid), confirm_calls=True)
        rid = send(c, cfg, key=f"start{i}")["run_id"]
        rt.advance()
        rt.bridge()
        rt.advance()
        record, = c.get("/api/studio/jobs/" + rid).json()["model_calls"]
        assert record["state"] == "success" and record["profile_id"] == pid
        records.append((record["model"], record["effort"]))
    assert records == selections
    assert [args for args, _ in model.calls()] == [["--structured"]] * len(records)
    received = [(data.get("model"), data.get("effort")) for _, data in model.calls()]
    assert received == records
    assert send(c, {"profile_id": pid}, "test", "team", "smoke")["ready"]
    trial = model.calls()[-1][1]
    assert (trial["model"], trial["effort"]) == selections[-1]
    assert "directions" not in trial and "profile_id" not in trial
