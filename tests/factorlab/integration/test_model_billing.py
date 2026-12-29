"""Exercise the real local ledgers between provider response and job commit."""
import json

import pytest

from factorlab.jobs import bridge, call_log
from test_project_studio import original, workspace
from test_studio_recovery21 import job, restart


def interrupt(*args, **kwargs):
    raise SystemExit()


def test_billed_refusal_is_durable_before_terminal_receipt(job, monkeypatch):
    sent = []
    def refusal(*args):
        sent.append(True)
        return b'{"choices":[{"message":{"refusal":"private"}}],"usage":{"cost_usd":0.125}}'

    monkeypatch.setattr(bridge, "_post_json", refusal)
    with monkeypatch.context() as patch:
        patch.setattr(call_log, "finish", interrupt)
        with pytest.raises(SystemExit):
            job.rt.bridge()
    restart(job)
    restart(job)
    row = job.detail()
    assert row["model_calls"][-1]["cost_usd"] == 0.125
    assert sent == [True] and row["model_calls"][-1]["state"] == "interrupted"
    assert not row["stages"] and "private" not in str(row)


@pytest.mark.parametrize("committed", [True, False])
def test_interrupted_after_known_cost(job, monkeypatch, committed):
    sent = []
    def success(*args):
        sent.append(True)
        data = {"choices":[{"message":{"content":'{"approve":true}'}}],"usage":{"cost_usd":0.5}}
        return json.dumps(data).encode()

    monkeypatch.setattr(bridge, "_post_json", success)
    with monkeypatch.context() as patch:
        if committed:
            patch.setattr(call_log, "finish", interrupt)
        else:
            patch.setattr(job.rt.registry, "dispatch", interrupt)
        with pytest.raises(SystemExit):
            job.rt.bridge()
    restart(job)
    restart(job)
    row = job.detail()
    assert len(sent) == 1
    assert [call["cost_usd"] for call in row["model_calls"]] == [None, 0.5]
    assert row["model_calls"][-1]["state"] == ("success" if committed else "interrupted")
    assert len(row["stages"]) == int(committed)
