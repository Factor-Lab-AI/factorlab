"""Source dispatch regression using QA v3 original messages."""

import json
from pathlib import Path

from test_l1_collector_intent import CODE, SPEC, _last, _post
from test_l1_inference import channel as channel, original as original, workspace as workspace

from factorlab.six.authoring import sources

QA = Path(__file__).with_name("fixtures") / "r1-qa-intent.json"


def test_qa_source_intent():
    messages = {case["id"]: case["input"] for case in json.loads(QA.read_text())}
    expected = {"PS-02": "BlueFeed", "PS-03": "AmberJSON", "PS-04": "AmberJSON", "PS-34": "BlueFeed"}
    requests = {case: sources.intent(messages[case], {}) for case in expected}
    assert {case: request.fields.get("provider") for case, request in requests.items()
            if request.kind == "collector"} == expected


def test_original_qa_prompts_reach_authorized_studio_collector_channel(channel, monkeypatch):
    _, client, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    providers = {"PS-02": "BlueFeed", "PS-03": "AmberJSON", "PS-04": "AmberJSON", "PS-34": "BlueFeed"}
    for case in json.loads(QA.read_text()):
        provider = providers[case["id"]]
        output.write_text(json.dumps({"kind": "collector", "spec": SPEC | {"provider": provider}, "code": CODE}))
        response = _post(client, "generate",
                         body | {"source": "auto", "release": "", "message": case["input"]},
                         case["id"])
        assert response.status_code == 200, response.text
        assert response.json()["preview"]["spec"]["provider"] == provider
        sent = _last(calls)
        assert sent["message"] == case["input"] and "collector" in sent["skill"]
