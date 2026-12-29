"""Check the real paper worker, HTTP adapter and roll-forward against batch execution."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from factorlab.io.artifacts import Table, describe, publish, read_rows
from factorlab.simulation import replay
from factorlab.six.demo import archive


def frozen_strategy(root, request, report, *, weight=0.6):
    import hashlib

    def digest(value):
        return hashlib.sha256(
            json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    ref = dict(
        request_id=request["request_id"],
        purpose="decision",
        request_sha256=digest(request),
        report_sha256=digest(report),
    )
    row = dict(
        decision_id="t",
        purpose="decision",
        at=request["targets"][0]["at"],
        weights=json.dumps({"B": weight}),
    )
    return publish(
        root,
        kind="strategy",
        name="sample",
        version="v1",
        tables={
            "replay_ref": Table(dict.fromkeys(ref, "text"), ["request_id"], [ref]),
            "decision": Table(dict.fromkeys(row, "text"), ["decision_id"], [row]),
        },
    )


@pytest.mark.parametrize("corruption", ["request", "report", "decision"])
def test_individually_valid_crossed_replay_is_rejected(tmp_path, corruption):
    from factorlab.six.local import plans

    request = dict(
        request_id="r",
        events=[],
        targets=[dict(at="2025-01-01", weights={"B": 0.6}, target_id="t")],
    )
    report = dict(request_id="r", nav=[], fills=[])
    s = frozen_strategy(tmp_path, request, report, weight=0.7 if corruption == "decision" else 0.6)
    if corruption == "request":
        request["initial_cash"] = 2222
    elif corruption == "report":
        report["cash"] = 2222
    b = archive(tmp_path, s, request, report)
    sha = describe(b)["release_sha256"]
    with pytest.raises(ValueError, match="MISMATCH"):
        plans(tmp_path, b, sha)


def test_web_worker_restart_and_replay(tmp_path):
    from factorlab.six.local import application

    root = tmp_path / "published"
    events = [
        dict(at=f"2025-01-0{i}T14:30:00.000000Z", prices={"B": p}, benchmark=1.0 + i / 100)
        for i, p in enumerate((100, 110, 55, 60), 1)
    ]
    events[2]["splits"] = {"B": 2.0}
    req = dict(
        request_id="r",
        initial_cash=10000.0,
        events=events,
        benchmark="B",
        fee_bps=3.0,
        slippage_bps=2.0,
        targets=[dict(target_id="t", at="2025-01-01T21:00:00.000000Z", weights={"B": 0.6})],
    )
    report = replay(req)
    strategy = frozen_strategy(root, req, report)
    key = str(strategy.relative_to(root))
    b = archive(root, strategy, req, report)
    assert read_rows(b, "fill")[0]["decision_id"] == "t"
    sha = describe(b)["release_sha256"]
    with pytest.raises(ValueError):
        application(tmp_path, "0" * 64)

    def open_console():
        app = application(tmp_path, sha)
        client = TestClient(app)
        session = client.get("/api/session").json()
        client.headers.update(
            {session["csrf_header"]: session["csrf_token"], "Origin": "http://testserver"}
        )
        return app.state.controller, client

    params = dict(
        strategy=key,
        initial_cash=10000,
        symbols=["B"],
        start="2025-01-01",
        end_excl="2025-01-05",
        frequency="1d",
        benchmark="B",
    )
    url = "/api/simulation/commands"
    cmd = dict(command_id="open", action="start", payload=params)
    controller, client = open_console()
    assert client.post(url, json={**cmd, "action": "live"}).status_code >= 400
    reply = client.post(url, json=cmd).json()
    assert reply["receipt"]["ok"], reply
    client.close()
    controller.tick()
    controller, client = open_console()
    assert client.post(url, json=cmd).json()["receipt"] == reply["receipt"]
    status = client.get("/api/simulation/status").json()
    assert status["seq"] == 1 and status["strategy_sha"] == describe(strategy)["release_sha256"]

    def control(action):
        payload = {"expected_revision": status["revision"], "account": status["account_id"]}
        return client.post(url, json=dict(command_id=action, action=action, payload=payload)).json()

    assert control("pause")["receipt"]["ok"]
    controller.tick()
    status = controller.status()
    assert status["seq"] == 1
    assert control("resume")["receipt"]["ok"]
    for _ in range(4):
        controller.tick()
    state = client.get("/api/simulation/status").json()
    assert state["state"] == "stopped" and state["seq"] == len(events)
    assert state["cash"] == report["cash"]
    assert state["positions"]["B"]["quantity"] == report["positions"]["B"]["quantity"]
    assert state["nav_history"] == report["nav"]
    assert state["orders"] == report["orders"]
    assert [{k: v for k, v in r.items() if k != "row_trace"} for r in state["fills"]] == report[
        "fills"
    ]
    assert state["fills"][0]["row_trace"]["complete"] is False
    client.close()


def test_csv_minute_production_cli(tmp_path, capsys):
    from factorlab.six.__main__ import main

    source = tmp_path / "data.csv"
    source.write_text(
        "sid,bar_end,available_at,last_px,vol\n"
        + "".join(
            f"{sid},2026-01-05T09:31:00+08:00,2026-01-05T09:31:01+08:00,9.1,200\n"
            for sid in ("600000", "000001")
        )
    )
    with pytest.raises(SystemExit):
        main(
            [
                "produce",
                "--recipe",
                "factorlab/production/examples/a_share_minute.toml",
                "--root",
                str(tmp_path),
                "--source",
                "minute_snapshot=" + str(source),
            ]
        )
    assert not (tmp_path / "published" / "dataset" / "cn_a_share_minute" / "2026.12-r1").exists()
    import csv

    from factorlab.production.samples import a_share_minute_inputs

    records = a_share_minute_inputs()
    with source.open("w", newline="") as db:
        writer = csv.DictWriter(db, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)
    main(
        [
            "produce",
            "--recipe",
            "factorlab/production/examples/a_share_minute.toml",
            "--root",
            str(tmp_path),
            "--source",
            "minute_snapshot=" + str(source),
        ]
    )
    meta = json.loads(capsys.readouterr().out)
    rows = read_rows(tmp_path / Path(meta["path"]), "bars", expected_sha=meta["release_sha256"])
    assert len(rows) == 479
    assert {r["sid"] for r in rows} == {"600000", "000001"}
    assert rows[0]["bar_end"] == "2026-01-05T01:31:00.000000Z"


def test_demo_split_price_streams(tmp_path):
    from factorlab.six.demo import datasets

    d1, _ = datasets(tmp_path)
    bars = [r for r in read_rows(d1, "bars") if r["sid"] == "C"]
    prior, today = bars[92:94]
    assert 0.98 < today["open"] / prior["open"] < 1.02
    assert today["execution_open"] * 2 == today["open"]
    assert today["split_ratio"] == 2
    assert prior["split_ratio"] == 1


def test_no_ambiguous_fill_or_rebound_target(tmp_path):
    s = publish(
        tmp_path,
        kind="strategy",
        name="s1",
        version="v1",
        tables={"decision": Table({"decision_id": "text"}, ["decision_id"], [])},
    )
    req = {
        "targets": [dict(at="2020-01-01", target_id="d1"), dict(at="2020-01-02", target_id="d2")]
    }
    for extra in ({}, {"target_id": "d3"}, {"target_id": "d1", "target_at": "2020-01-02"}):
        report = {"nav": [], "fills": [{"at": "2020-01-03", "sid": "X", **extra}]}
        with pytest.raises(ValueError, match="DECISION"):
            archive(tmp_path, s, req, report)
