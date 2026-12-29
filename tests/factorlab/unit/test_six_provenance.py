"""Trace a synthetic fill through pinned public rows, including late revisions."""

from __future__ import annotations

import hashlib
import json

import pytest

from factorlab.io.artifacts import Table, describe, publish, reference


def _day(i):
    return f"2025-01-{i:02d}T21:00:00.000000Z"


T, OPEN = _day(21), "2025-01-22T14:30:00.000000Z"


def _table(rows, keys):
    columns = {k: {float: "float64", int: "int64"}.get(type(v), "text") for k, v in rows[0].items()}
    return Table(columns, keys.split(), rows)


def _case(
    root,
    *,
    oos=1,
    yoy=0.25,
    split=False,
    tokens=None,
    freeze=None,
    clash=False,
    bad_digest=False,
    trial="trial_0",
    selected=1,
    late_state=False,
    missed_session=False,
    late_quote=False,
):
    def make(kind, name, inputs=(), **tables):
        return publish(
            root,
            kind=kind,
            name=name,
            version="v1",
            tables=tables,
            inputs=[reference(p, describe(p)["name"]) for p in inputs],
        )

    bars = [
        {
            "sid": "B",
            "bar_end": _day(i),
            "open_at": _day(i).replace("21:", "14:"),
            "available_at": _day(i),
            "close": 100.0 + i,
            "open": 100.0 + i,
        }
        for i in range(1, 23)
    ]
    bars[-1]["open_at"] = OPEN
    if late_quote:
        for bar in bars:
            bar["open_available_at"] = bar["bar_end"]
    if split:
        for bar in bars:
            bar["execution_open"] = bar["open"] / (2 if bar["open_at"] == OPEN else 1)
    bars.append(dict(bars[0], available_at=_day(23), close=400.0))
    d = make(
        "dataset",
        "quotes",
        bars=_table(bars, "sid bar_end available_at"),
        **(
            {
                "sessions": _table(
                    [{"bar_end": bar["bar_end"], "available_at": _day(1)} for bar in bars[:-1]]
                    + [{"bar_end": "2025-01-12T21:10:00.000000Z", "available_at": _day(1)}],
                    "bar_end",
                )
            }
            if missed_session
            else {}
        ),
        membership=_table(
            [{"sid": "B", "start": _day(1), "end_excl": None, "available_at": _day(1)}],
            "sid start",
        ),
    )
    filings = [
        {
            "sid": "B",
            "period_end": str(y) + "-12-31",
            "available_at": _day(i),
            "net_profit": v,
        }
        for y, i, v in [
            (2023, 1, 100.0),
            (2024, 2, 105.0),
            (2024, 3, 125.0),
            (2024, 22, 500.0),
        ]
    ]
    if clash:
        filings.append(dict(filings[2], net_profit=201.0))
    d2 = make(
        "dataset",
        "reports",
        reports=_table(filings, "sid period_end available_at net_profit"),
    )
    values = [
        {"sid": "B", "signal_at": T, "available_at": T, "name": n, "value": v}
        for n, v in [("MOM_20", 121 / 101 - 1), ("REPORT_NP_YOY", yoy)]
    ]
    f = make("factor", "factors", [d, d2], factor_value=_table(values, "sid signal_at name"))
    p = {
        "sid": "B",
        "model": "rank",
        "output": "security_score",
        "signal_at": T,
        "available_at": T,
        "fold": "m2",
        "is_oos": oos,
        "fit_through": _day(16),
        "selection_through": _day(17),
        "score": 0.9,
        "future_label": 8.0,
        "trial": "trial_0",
        "selected": selected,
    }
    names = tokens or ["factor:" + v["name"] for v in values]
    state_json = json.dumps({"feature_names": names, "plugin": "rank", "output": "security_score"})
    state = {
        "trial": "trial_0",
        "fold": "m2",
        "output": "security_score",
        "state_json": state_json,
        "state_sha256": "0" * 64 if bad_digest else hashlib.sha256(state_json.encode()).hexdigest(),
    }
    bindings = [
        {"trial": trial, "fold": "m2", "feature_names": json.dumps(names)},
        {"trial": "other", "fold": "m2", "feature_names": json.dumps(["d1:volume"])},
    ]
    for row in [state, *bindings]:
        row.update(
            plugin="rank",
            plugin_version="1.0",
            output="security_score",
            fit_through=p["fit_through"],
            selection_through=p["selection_through"],
        )
    if late_state:
        state["fit_through"] = OPEN
    state["state_id"] = "t1:m2"
    bindings[0]["binding_id"] = "t1:m2"
    bindings[1]["binding_id"] = "t2:m2"
    m = make(
        "model",
        "models",
        [d, f],
        prediction=_table([p], "sid signal_at"),
        feature_binding=_table(bindings, "trial fold"),
        model_state=_table([state], "trial fold"),
    )
    decision = {
        "decision_id": "dec1",
        "strategy_version": "s1",
        "at": T,
        "purpose": "decision",
        "weights": '{"B":0.5}',
        "fold": "s2",
        "earliest_execution_at": OPEN,
    }
    version = {
        "strategy_version": "s1",
        "signal": "model:rank",
        "selection_through": _day(18),
    }
    if freeze:
        version["frozen_at"] = freeze
    s = make(
        "strategy",
        "strategies",
        [d, f, m],
        decision=_table([decision], "decision_id"),
        strategy_version=_table([version], "strategy_version"),
    )
    task = {
        "strategy": str(s.relative_to(root)),
        "strategy_sha": describe(s)["release_sha256"],
        "targets": [{"target_id": "dec1", "at": T, "weights": {"B": 0.5}}],
        "events": [{"at": OPEN, "prices": {"B": 122.0}}],
    }
    fill = {
        "fill_id": "f1",
        "sid": "B",
        "target_id": "dec1",
        "target_at": T,
        "at": OPEN,
        "price": 122.0,
        "fill_price": 122.1,
        "side": "buy",
    }
    return task, fill, d, d2


def test_rows_and_pins(tmp_path, monkeypatch):
    from factorlab.six import trace

    task, fill, d, d2 = _case(tmp_path)
    calls = []
    read = trace.read_rows

    def counted(path, table, **kw):
        calls.append((path, table))
        return read(path, table, **kw)

    monkeypatch.setattr(trace, "read_rows", counted)
    status = {"account_id": "aa", "fills": [fill, dict(fill, fill_id="f2")]}
    results = trace.enrich(tmp_path, task, status)
    assert len(results) == 2 and len(calls) == len(set(calls))
    assert "row_trace" not in fill
    row = results[0]["row_trace"]
    assert row["complete"] and row["reason"] is None
    assert row["decision"]["fold"] == "s2" and row["prediction"]["fold"] == "m2"
    assert row["account_id"] == "aa"
    assert {r["release_sha256"] for r in row["datasets"]} == {
        describe(path)["release_sha256"] for path in (d, d2)
    }
    assert [r["net_profit"] for r in row["reports"]] == [100.0, 125.0]
    assert len(row["bars"]) == 21 and row["bars"][0]["close"] == 101.0
    assert row["execution"]["open"] == 122.0
    assert {r["name"] for r in row["factors"]} == {"MOM_20", "REPORT_NP_YOY"}
    (d2 / "artifact.sqlite").write_bytes(b"bad")
    assert not trace.enrich(tmp_path, task, status)[0]["row_trace"]["complete"]


@pytest.mark.parametrize(
    "patch",
    [
        {"target_id": None},
        {"target_id": "absent"},
        {"target_at": OPEN},
        {"price": 100.0},
        {"sid": "C"},
    ],
)
def test_gaps_are_specific_to_the_fill(tmp_path, patch):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path)
    bad, good = enrich(tmp_path, task, {"account_id": "a", "fills": [dict(fill, **patch), fill]})
    assert not bad["row_trace"]["complete"] and bad["row_trace"]["reason"]
    assert good["row_trace"]["complete"]


@pytest.mark.parametrize("options", [{"oos": 0}, {"yoy": 4.0}])
def test_lineage_is_insufficient(tmp_path, options):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path, **options)
    result = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert not result["complete"] and result["reason"]


def test_release_pins_and_stale_task(tmp_path):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path)
    status = {"account_id": "a", "fills": [fill]}
    row = enrich(tmp_path, task, status)[0]["row_trace"]
    assert row["strategy_sha"] == task["strategy_sha"]
    assert row["model_sha"] == describe(tmp_path / "model/models/v1")["release_sha256"]
    assert row["factor_sha"] == describe(tmp_path / "factor/factors/v1")["release_sha256"]
    assert not enrich(tmp_path, dict(task, strategy_sha="0" * 64), status)[0]["row_trace"][
        "complete"
    ]
    assert not enrich(tmp_path, dict(task, refs={"quotes": "0" * 64}), status)[0]["row_trace"][
        "complete"
    ]
    assert not enrich(tmp_path, task, dict(status, strategy_sha="0" * 64))[0]["row_trace"][
        "complete"
    ]
    assert enrich(tmp_path, task, dict(status, fills=[])) == []


@pytest.mark.parametrize(
    "kind,name", [("model", "models"), ("factor", "factors"), ("dataset", "quotes")]
)
def test_independent_layer_gaps(tmp_path, kind, name):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path)
    (tmp_path / kind / name / "v1" / "manifest.json").unlink()
    row = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert not row["complete"] and row["reason"]


@pytest.mark.parametrize(
    "patch",
    [
        {"events": []},
        {"targets": []},
        {"targets": [{"target_id": "dec1", "at": T, "weights": {"B": 0.4}}]},
    ],
)
def test_mismatched_replay(tmp_path, patch):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path)
    row = enrich(tmp_path, dict(task, **patch), {"account_id": "a", "fills": [fill]})[0][
        "row_trace"
    ]
    assert not row["complete"] and row["reason"]


def test_direct_raw_features_and_execution_price_are_distinct(tmp_path):
    from factorlab.six.trace import enrich

    tokens = ["factor:MOM_20", "factor:REPORT_NP_YOY", "d1:open", "d1:close"]
    task, fill, _, _ = _case(tmp_path, split=True, tokens=tokens)
    task["events"][0]["prices"]["B"] = 61.0
    fill["price"] = 61.0
    row = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert row["complete"]
    assert row["execution"]["execution_open"] == 61.0
    assert row["execution"]["open"] == 122.0
    assert row["raw_features"] == {"d1:open": 121.0, "d1:close": 121.0}
    fill["price"] = 122.0
    assert not enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"][
        "complete"
    ]


def test_missing_filing_binding_does_not_claim_two_sources(tmp_path):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path, tokens=["factor:MOM_20", "d1:close"])
    row = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert not row["complete"] and row["reason"] == "FEATURE_BINDING"


def test_trace_projects_only_the_decision_inputs(tmp_path):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path)
    row = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert row["complete"]
    assert "future_label" not in row["prediction"]
    del fill["price"]
    assert not enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"][
        "complete"
    ]


@pytest.mark.parametrize("options", [{"freeze": OPEN}, {"clash": True}])
def test_frozen_late_or_ambiguous_revision(tmp_path, options):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path, **options)
    row = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert not row["complete"] and row["reason"]


@pytest.mark.parametrize("options", [{"trial": "mismatch"}, {"selected": 0}, {"bad_digest": True}])
def test_missing_model_evidence(tmp_path, options):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path, **options)
    row = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert not row["complete"] and row["reason"]


def test_locked_model_metadata_does_not_expose_state_payload(tmp_path):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path)
    row = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert row["complete"] and row["feature_binding"]["trial"] == "trial_0"
    assert len(row["model_state"]["state_sha256"]) == 64
    assert "state_json" not in json.dumps(row)
    assert row["model_state"]["state_id"] == "t1:m2"
    assert row["feature_binding"]["binding_id"] == "t1:m2"


def test_state_trained_later_than_its_prediction(tmp_path):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path, late_state=True)
    row = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert not row["complete"] and row["reason"]


@pytest.mark.parametrize("option", ["missed_session", "late_quote"])
def test_cannot_certify_trace_with_missing_session_or_late_quote(tmp_path, option):
    from factorlab.six.trace import enrich

    task, fill, _, _ = _case(tmp_path, **{option: True})
    result = enrich(tmp_path, task, {"account_id": "a", "fills": [fill]})[0]["row_trace"]
    assert not result["complete"]
    assert result["reason"] in {"BAR_WINDOW", "EXECUTION_CLOCK"}
