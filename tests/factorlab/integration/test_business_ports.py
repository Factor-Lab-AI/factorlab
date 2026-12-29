"""Replace every business port, with a causal report revision and a custom state."""
import hashlib
import json

import pytest

import factorlab.api as api
from factorlab.io.artifacts import read_rows
from factorlab.project import load_project
from factorlab.runs import execute, verify
from factorlab.scaffold import ProjectError, create
from factorlab.six.trace import enrich

FACTOR = '''from factorlab.api import FactorPlugin, members_as_of


def compute(data, signals, params):
    at, = signals
    assert set(data) == {"membership", "reports"}
    assert all(r["available_at"] <= at for r in data["reports"])
    latest = {r["sid"]: r for r in sorted(data["reports"], key=lambda r: r["available_at"])}
    return [dict(sid=sid, name="profit", signal_at=at, available_at=at,
                 value=latest[sid]["net_profit"], reason="OK")
            for sid in sorted(members_as_of(data["membership"], at))]


def build():
    return FactorPlugin("profit", "1.0", "reports", "v1", "Last known profit",
                        ("reports", "membership"), {}, compute)
'''

MODEL = '''from factorlab.api import ModelPlugin


def fit(samples, features, params, context):
    assert len(samples) > 0
    return {"feature": features[0], "scale": 2, "count": len(samples),
            "internal": "PRIVATE_SENTINEL"}


def predict(state, rows):
    assert len({r["signal_at"] for r in rows}) == 1
    return [dict(sid=r["sid"], signal_at=r["signal_at"],
                 score=state["scale"] * r["features"][state["feature"]], reason="OK")
            for r in rows]


def build():
    return ModelPlugin("my_rank", "1.0", "profit_strength", "security", "forward_open_return",
                       "Score by profit", {}, fit, predict, state_format="project.rank/1")
'''

RULE = '''from factorlab.api import Rule


def decide(visible, params):
    return {max(visible, key=lambda row: row["value"])["sid"]: 0.5}


def build():
    return Rule("half", "1.0", decide, {})
'''


def replace(path, before, after):
    text = path.read_text()
    assert before in text
    path.write_text(text.replace(before, after))


def business(root):
    create(root)
    (root / "factors/profit.py").write_text(FACTOR)
    (root / "models/my_rank.py").write_text(MODEL)
    (root / "strategies/half.py").write_text(RULE)
    config = root / "factorlab.toml"
    config.write_text("\n".join(s for s in config.read_text().splitlines() if not s.startswith("search =")))
    for old, new in [("drift", "profit"), ("trend_score", "my_rank"), ("regression", "my_rank"),
                     ("leaders", "half"), ("prices", "feed")]:
        replace(config, old, new)
    for old, new in [("drift", "profit"), ("trend_score", "my_rank")]:
        replace(root / "configs/research.toml", old, new)
    feed = root / "production/feed.py"
    (root / "production/prices.py").rename(feed)
    replace(feed, 'return DailyData("prices", "1.0", domain, "USD", sessions, membership, bars)',
            '''reports = [dict(sid=s, period_end="2024-12-31T00:00:00Z",
                    available_at=start, net_profit=float(i + 1)) for i, s in enumerate("ABCD")]
    reports.append(dict(reports[0], available_at=sessions[48]["bar_end"], net_profit=9.0))
    return DailyData("feed", "1.0", domain, "CAD", sessions, membership, bars, reports)''')
    for extra in ("factors/drift.py", "models/regression.py", "strategies/leaders.py"):
        (root / extra).write_text('raise AssertionError("unregistered file")')


def test_custom_entity_score_and_json_reload_are_public_ports():
    assert callable(getattr(api, "model_from_json", None))


def test_market_model_cannot_masquerade_as_a_security_signal(tmp_path):
    root = tmp_path / "business"
    business(root)
    replace(root / "models/my_rank.py", '"profit_strength", "security"', '"security_score", "market"')
    with pytest.raises(ProjectError, match="INVALID_RESEARCH"):
        load_project(root)


def test_prediction_pins_state_independently_of_the_output_label(tmp_path):
    root = tmp_path / "default"
    create(root)
    model = execute(load_project(root)).release("model")
    states = {s["fold"]: s["state_sha256"] for s in read_rows(model, "model_state")}
    for row in read_rows(model, "prediction"):
        assert row.get("entity_kind") == "security"
        assert row.get("state_sha256") == states[row["fold"]]


def test_full_custom_project_without_any_example_algorithm(tmp_path):
    root = tmp_path / "alpha"
    business(root)
    project = load_project(root)
    old = execute(project)
    assert len(old.summary["releases"]) == 6
    cutoff = project.source().sessions[48]["bar_end"]
    predictions = read_rows(old.release("model"), "prediction")
    states = read_rows(old.release("model"), "model_state")
    for row in states:
        assert hashlib.sha256(row["state_json"].encode()).hexdigest() == row["state_sha256"]
        state = api.model_from_json(row["state_json"], registry=project.models)
        assert state["feature"] == "factor:profit" and state["scale"] == 2 and state["count"] > 0
    for row in predictions:
        assert row["model"] == "my_rank" and row["output"] == "profit_strength"
        profit = "ABCD".index(row["sid"]) + 1
        if row["sid"] == "A" and row["signal_at"] >= cutoff:
            profit = 9
        assert row["score"] == 2 * profit
    key, (sha, request) = next(iter(old.plans().items()))
    assert {tuple(t["weights"]) for t in request["targets"]} == {("A",), ("D",)}
    for target in request["targets"]:
        assert target["weights"] == {("D" if target["at"] < cutoff else "A"): 0.5}
    replay, = read_rows(old.release("simulation"), "replay")
    fills = json.loads(replay["report"])["fills"]
    rows = enrich(old.root, {**request, "strategy": key, "strategy_sha": sha}, {"fills": fills})
    assert rows and "PRIVATE_SENTINEL" not in json.dumps(rows)
    for actual in rows:
        trace = actual["row_trace"]
        assert trace["complete"] and trace["strategy"]["rule"] == "half"
        assert trace["prediction"]["score"] == 2 * trace["factors"][0]["value"]
        assert trace["prediction"]["state_sha256"] == trace["model_state"]["state_sha256"]
        assert trace["reports"][0]["available_at"] <= trace["decision"]["at"]
    replace(root / "production/feed.py", "net_profit=9.0", "net_profit=0.25")
    new = execute(load_project(root))
    assert new.summary["run_id"] != old.summary["run_id"]
    current = read_rows(new.release("model"), "prediction")
    assert current != predictions
    assert [r for r in current if r["signal_at"] < cutoff] == [r for r in predictions if r["signal_at"] < cutoff]
    assert verify(root, old.summary["run_id"]).summary == old.summary


def test_bar_plugins_can_use_declared_volume_with_pinned_input_columns(tmp_path):
    from factorlab.io.artifacts import describe
    from factorlab.production import publish_daily
    from factorlab.workflow import Research

    root = tmp_path / "turnover"
    create(root)
    replace(root / "factors/drift.py", 'get("close")', 'get("volume")')
    project = load_project(root)
    prices, _ = publish_daily(tmp_path / "data", project.source())
    flow = Research(project, tmp_path / "lab", "version", prices, None)
    path = flow.mine(project.factors)
    rows = read_rows(path, "factor_value")
    first = min((r for r in rows if r["sid"] == "A"), key=lambda row: row["signal_at"])
    assert first["value"] == pytest.approx(1005 / 1000 - 1, abs=1e-12)
    source, = describe(path)["inputs"]
    assert "volume" in source["projection"]["bars"]


def test_unknown_factor_input_is_rejected_when_checking_the_project(tmp_path):
    root = tmp_path / "config"
    create(root)
    replace(root / "factors/drift.py", '("bars", "membership"', '("bars", "private", "membership"')
    with pytest.raises(ProjectError, match="INVALID_PLUGIN"):
        load_project(root)
    assert not (root / "artifacts").exists()
