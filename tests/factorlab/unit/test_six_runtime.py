"""Check controller and application boundaries with a synthetic account port."""

import subprocess
import sys

import pytest

from factorlab.io.artifacts import Table, describe, publish


def test_independent_web_import():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import factorlab.web,sys; assert 'factorlab.web.research_api' not in sys.modules",
        ],
        check=True,
    )


class Account:
    """A controlled event sink that can be reopened independently of the UI."""

    def __init__(self):
        self.state = "created"
        self.events = []
        self.targets = []
        self.revision = 0

    def command(self, action, payload, command_id, *, expected_revision=None):
        if expected_revision is not None and expected_revision != self.revision:
            return {"ok": False, "error": "STALE_REVISION"}
        self.state = dict(start="running", pause="paused", resume="running", stop="stopped")[action]
        self.revision += 1
        return {"ok": True, "command_id": command_id, **self.status()}

    def submit_target(self, target):
        self.targets.append(target)

    def process_event(self, event):
        self.events.append(event)

    def status(self):
        return {"state": self.state, "revision": self.revision, "seq": len(self.events)}

    def nav(self):
        return self.events

    def fills(self):
        return []

    def orders(self):
        return []


@pytest.fixture
def example(tmp_path):
    from factorlab.six.control import Controller

    root = tmp_path / "public"
    strategy = publish(
        root,
        kind="strategy",
        name="ranking",
        version="v1",
        tables={"example": Table({"id": "text"}, ["id"], [{"id": "S"}])},
    )
    key = str(strategy.relative_to(root))
    plan = dict(
        events=[
            {"at": f"2020-01-0{i}T13:00:00.000000Z", "prices": {"A": 1.0, "B": 2.0}}
            for i in range(1, 5)
        ],
        targets=[{"at": "2020-01-01T21:00:00.000000Z", "weights": {"A": 0.5, "B": 0.5}}],
        benchmark="index",
    )
    store = {}

    def factory(path):
        return store.setdefault(path, Account())

    def make():
        return Controller(
            root, tmp_path / "state", factory, {key: (describe(strategy)["release_sha256"], plan)}
        )

    params = dict(
        initial_cash=5000,
        strategy=key,
        symbols=["A"],
        start="2020-01-01",
        end_excl="2020-01-04",
        frequency="1d",
        benchmark="index",
    )
    return make, params, store


def test_start_tick_resume_and_repeat(example):
    make, params, store = example
    controller = make()
    assert controller.status()["state"] == "idle"
    reply = controller.command("start", params, "cmd1")
    assert reply["ok"]
    assert make().command("start", params, "cmd1") == reply
    assert not controller.command("start", {**params, "initial_cash": 1}, "cmd1")["ok"]
    controller.tick()
    a = list(store.values())[0]
    assert len(a.events) == 1 and not a.targets
    assert controller.command("pause", {}, "cmd2")["ok"]
    controller.tick()
    assert len(a.events) == 1
    controller = make()
    assert controller.command("resume", {}, "cmd3")["ok"]
    controller.tick()
    assert a.targets[0]["weights"] == {"A": 0.5}
    assert len(a.events) == 2
    controller.tick()
    controller.tick()
    assert len(a.events) == 3 and controller.status()["state"] == "stopped"
    assert controller.status()["strategy_sha"]
    assert controller.command("start", params, "restart")["ok"]
    assert len(store) == 2


def test_reject_invalid_commands(example):
    controller, params, store = example
    c = controller()
    assert not c.command("live", params, "live")["ok"]
    assert not c.command("resume", {}, "resume")["ok"]
    for k, v in [
        ("strategy", "../outside"),
        ("frequency", "1m"),
        ("initial_cash", -10),
        ("symbols", ["NO_MATCH"]),
        ("end_excl", "2019-01-01"),
    ]:
        assert not c.command("start", {**params, k: v}, k)["ok"]
    assert not store


def test_demo_inputs_have_temporal_edges():
    from factorlab.six.sample import scenario

    sample = scenario()
    assert len(sample.days) == 100
    assert sample.days[0].startswith("2025-01-02")
    assert len(sample.bars) == 399
    assert len(sample.reports) == 9
    assert sample.reports[-1]["period_end"] == sample.reports[1]["period_end"]
    assert sample.reports[-1]["available_at"] > sample.reports[1]["available_at"]
    assert sample.splits and sample.members[0]["end_excl"] is not None
    assert all(r["open_at"] < r["bar_end"] <= r["available_at"] for r in sample.bars)


def test_archived_simulation_trace(tmp_path):
    from factorlab.io.artifacts import read_rows
    from factorlab.six.demo import archive

    s = publish(
        tmp_path,
        kind="strategy",
        name="fixed",
        version="v1",
        tables={"signals": Table({"at": "text"}, ["at"], [])},
    )
    req = {"targets": [{"at": "2025-01-01", "target_id": "T1", "weights": {"A": 0.5}}]}
    result = {
        "nav": [{"seq": 1, "at": "2025-01-02", "cash": 499, "nav": 1049}],
        "fills": [{"at": "2025-01-02", "sid": "A", "quantity": 5, "price": 100.0}],
        "total_return": 0.049,
        "max_drawdown": 0.001,
        "sharpe": None,
    }
    b = archive(tmp_path, s, req, result)
    assert read_rows(b, "fill")[0]["decision_id"] == "T1"
    assert read_rows(b, "nav")[0]["nav"] == 1049
    assert describe(b)["inputs"][0]["release_sha256"] == describe(s)["release_sha256"]


def test_reopen_plan_and_tick_in_background(tmp_path):
    import time

    from factorlab.io.artifacts import reference
    from factorlab.six.local import LocalClock, plans

    root = tmp_path / "published"
    import hashlib
    import json

    def encode(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))

    request = dict(
        request_id="r", events=[], targets=[dict(at="2025-01-01", target_id="t", weights={})]
    )
    report = dict(request_id="r", nav=[], fills=[])
    evaluation = dict(
        purpose="decision",
        request_id="r",
        request_sha256=hashlib.sha256(encode(request).encode()).hexdigest(),
        report_sha256=hashlib.sha256(encode(report).encode()).hexdigest(),
    )
    dec = dict(decision_id="t", at="2025-01-01", weights="{}", purpose="decision")
    s = publish(
        root,
        kind="strategy",
        name="demo_strategy",
        version="v1",
        tables={
            "decision": Table(dict.fromkeys(dec, "text"), ["decision_id"], [dec]),
            "replay_ref": Table(dict.fromkeys(evaluation, "text"), ["request_id"], [evaluation]),
        },
    )
    b = publish(
        root,
        kind="simulation",
        name="demo_ledger",
        version="v1",
        inputs=[reference(s, "strategy")],
        tables={
            "replay": Table(
                {"id": "int64", "request": "text", "report": "text"},
                ["id"],
                [{"id": 1, "request": encode(request), "report": encode(report)}],
            )
        },
    )
    pin = describe(b)["release_sha256"]
    catalog = plans(root, b, pin)
    assert catalog["strategy/demo_strategy/v1"][0] == describe(s)["release_sha256"]
    assert catalog["strategy/demo_strategy/v1"][1]["events"] == []

    class Source:
        count = 0

        def tick(self):
            self.count += 1

    source = Source()
    with LocalClock(source, 0.01):
        for _ in range(100):
            if source.count > 1:
                break
            time.sleep(0.01)
        assert source.count > 1
    n = source.count
    time.sleep(0.03)
    assert source.count == n
    with pytest.raises(ValueError):
        plans(root, b, "b" * 64)


def test_bound_control_limits_and_errors(example):
    make, params, store = example
    c = make()
    assert c.command("start", {**params, "start": "2020-01-01T10:00:00-05:00"}, "open")["ok"]
    (account,) = store.values()
    assert c.command("pause", {"account": "other"}, "wrong").get("error") == "STALE_ACCOUNT"
    c.tick()
    assert account.events[0]["at"].startswith("2020-01-02")
    assert len(account.targets) == 1
    account.process_event = lambda event: {"ok": False, "error": "REJECT"}
    with pytest.raises(ValueError, match="REJECT"):
        c.tick()
    assert account.state == "running"


def test_failed_target_stops_before_next_event(example):
    make, params, store = example
    c = make()
    assert c.command("start", params, "open")["ok"]
    (account,) = store.values()
    c.tick()
    account.submit_target = lambda target: {"ok": False, "error": "INVALID_TARGET"}
    with pytest.raises(ValueError, match="INVALID_TARGET"):
        c.tick()
    assert len(account.events) == 1


def test_demo_execution_module_and_verify(tmp_path, capsys, monkeypatch):
    import json

    from factorlab.six import __main__ as cli
    from factorlab.six import demo, local

    inputs = demo.datasets(tmp_path / "published")
    monkeypatch.setattr(demo, "run", lambda base: inputs)
    cli.main(["demo", "--root", str(tmp_path)])
    info = json.loads(capsys.readouterr().out)
    assert {r["name"] for r in info["releases"]} == {"demo_quotes", "demo_reports"}
    pin = describe(inputs[0])["release_sha256"]
    cli.main(["verify", str(inputs[0]), "--sha", pin])
    assert json.loads(capsys.readouterr().out)["release_sha256"] == pin
    with pytest.raises(SystemExit):
        cli.main(["verify", str(inputs[0]), "--sha", "a" * 64])
    invocation = []
    monkeypatch.setattr(local, "serve", lambda *args: invocation.append(args))
    cli.main(["serve", "--root", str(tmp_path), "--sha", pin, "--port", "8130", "--seconds", "2"])
    assert invocation == [(tmp_path, pin, 8130, 2.0)]
    with pytest.raises(SystemExit):
        cli.main(["produce", "--root", str(tmp_path), "--recipe", "bad", "--source", "foo"])


def test_console_does_not_pull_in_legacy_panel_or_numpy():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import factorlab.web.six, sys; assert 'factorlab.contracts' not in sys.modules and 'numpy' not in sys.modules",
        ],
        check=True,
    )


def test_one_command_demo_console(tmp_path, monkeypatch, capsys):
    from factorlab.six import __main__ as cli
    from factorlab.six import demo, local

    path = publish(
        tmp_path / "published",
        kind="simulation",
        name="demo_ledger",
        version="v1",
        tables={"demo": Table({"id": "int64"}, ["id"], [])},
    )
    monkeypatch.setattr(demo, "run", lambda base: (path,))
    calls = []
    monkeypatch.setattr(local, "serve", lambda *args: calls.append(args))
    cli.main(["demo", "--root", str(tmp_path), "--serve"])
    assert calls == [(tmp_path, describe(path)["release_sha256"], 8130, 5.0)]
    assert str(tmp_path) not in capsys.readouterr().out
