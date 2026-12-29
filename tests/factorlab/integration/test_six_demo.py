"""End-to-end synthetic contracts through the actual local composition root."""

from __future__ import annotations

from factorlab.io.artifacts import describe, read_rows


def test_daily_products(tmp_path):
    from factorlab.six.demo import datasets

    d1, d2 = datasets(tmp_path)
    assert len(read_rows(d1, "bars")) == 399
    assert all(r["open_available_at"] <= r["open_at"] for r in read_rows(d1, "bars"))
    assert len(read_rows(d1, "membership")) == 4
    sessions = read_rows(d1, "sessions")
    assert len(sessions) == 100
    assert all(row["available_at"] <= row["open_at"] < row["bar_end"] for row in sessions)
    (audit,) = [r for r in read_rows(d1, "calibration") if r["table_name"] == "bars"]
    assert (audit["expected"], audit["actual"], audit["missing"]) == (400, 399, 1)
    assert len(read_rows(d2, "reports")) == 9
    assert describe(d1)["release_sha256"] != describe(d2)["release_sha256"]


def test_oos_research_chain(tmp_path):
    from factorlab.six.demo import research

    d1, d2, f, m = research(tmp_path)
    assert len(describe(m)["roots"]) == 2
    rows = read_rows(m, "prediction")
    assert rows
    assert all(
        r["fit_through"] < r["signal_at"] and r["selection_through"] < r["signal_at"]
        for r in rows
        if r["is_oos"]
    )
    assert len({r["fold"] for r in rows if r["is_oos"]}) == 2
    assert len(read_rows(f, "trial")) >= 2
    assert len(read_rows(m, "trial")) >= 2


def test_strategy_traces_to_both_source_libraries(tmp_path):
    import hashlib
    import json

    from fastapi.testclient import TestClient

    from factorlab.six.demo import run
    from factorlab.six.local import application

    paths = run(tmp_path)
    s, b = paths[-2:]
    assert describe(s)["kind"] == "strategy"
    assert describe(b)["kind"] == "simulation"
    assert {r["release_sha256"] for r in describe(b)["roots"]} == {
        describe(source)["release_sha256"] for source in paths[:2]
    }
    assert read_rows(b, "fill")
    assert read_rows(b, "nav")
    assert len(read_rows(s, "trial")) >= 2
    (entry,) = read_rows(b, "replay")
    request, report = json.loads(entry["request"]), json.loads(entry["report"])
    (ref,) = [r for r in read_rows(s, "replay_ref") if r["purpose"] == "decision"]

    def digest(obj):
        return hashlib.sha256(
            json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    assert digest(request) == ref["request_sha256"]
    assert digest(report) == ref["report_sha256"]
    assert all(t["target_id"] for t in request["targets"])
    assert request["request_id"] == ref["request_id"] == report["request_id"]
    app = application(tmp_path, describe(b)["release_sha256"])
    controller = app.state.controller
    params = dict(
        strategy="strategy/demo_strategy/v1",
        initial_cash=100000,
        symbols=["B", "C", "D"],
        start="2025-04-25",
        end_excl="2025-05-28",
        frequency="1d",
        benchmark="B",
    )
    assert controller.command("start", params, "open")["ok"]
    for _ in request["events"]:
        controller.tick()
    with TestClient(app) as client:
        client.get("/api/session")
        status = client.get("/api/simulation/status").json()
        assert status["nav_history"] == report["nav"]
        assert len(status["fills"]) == len(report["fills"])
        for fill in status["fills"]:
            trace = client.get("/api/trace/fill", params={"fill_id": fill["fill_id"]}).json()
            assert trace["complete"] and trace["row_trace"]["complete"], trace["row_trace"]
            assert {r["release_sha256"] for r in trace["stages"]["dataset"]} == {
                describe(p)["release_sha256"] for p in paths[:2]
            }
        paths[1].rename(tmp_path / "offline")
        missing = client.get("/api/trace/fill", params={"fill_index": 0}).json()
        assert not missing["complete"] and not missing["row_trace"]["complete"]


def test_live_research_reads_pin_extraction_plan(tmp_path, monkeypatch):
    from factorlab.io import slices
    from factorlab.mining.pipeline import MiningFold, run_mining
    from factorlab.six.demo import datasets
    from factorlab.six.sample import DOMAIN, scenario
    from factorlab.strategy import (
        FoldWindow,
        bind_dependencies,
        materialize_fold_slices,
    )

    original = slices.read_slice
    reads = []

    def inspect(path, **kwargs):
        reads.append(
            (
                kwargs["layer"],
                kwargs.get("consumer"),
                kwargs.get("expected_digest"),
                path.parent.name,
            )
        )
        return original(path, **kwargs)

    monkeypatch.setattr(slices, "read_slice", inspect)
    days = scenario().days
    a, b = datasets(tmp_path)
    f = run_mining(
        a,
        b,
        work_dir=tmp_path / "work",
        out_root=tmp_path,
        run_id="m",
        name="sample",
        domain=DOMAIN,
        version="v1",
        folds=[MiningFold("f", days[0], days[21], days[30], days[34], days[34])],
    )
    materialize_fold_slices(
        bind_dependencies(a, factor=f),
        FoldWindow("s", "search", days[22], days[27]),
        dest=tmp_path / "work",
        run="s",
    )
    assert {r[0] for r in reads} == {"mining", "strategy"}
    assert all(
        mode == "research" and pin == digest and len(pin) == 64 for _, mode, pin, digest in reads
    ), reads


def test_resuming_mining_rejects_changed_horizon(tmp_path):
    import pytest

    from factorlab.mining.pipeline import MiningFold, run_mining
    from factorlab.six.demo import datasets
    from factorlab.six.sample import DOMAIN, scenario

    d1, d2 = datasets(tmp_path)
    days = scenario().days

    def run_with(horizon):
        run_mining(
            d1,
            d2,
            name="test",
            version=f"v{horizon}",
            work_dir=tmp_path / "work",
            out_root=tmp_path,
            domain=DOMAIN,
            folds=[MiningFold("one", days[0], days[21], days[31], days[35], days[35])],
            run_id="same",
            horizon=horizon,
        )

    run_with(1)
    with pytest.raises(ValueError, match="RSI_STATE_MISMATCH"):
        run_with(2)


def test_same_research_reuses_completed_replays(tmp_path, monkeypatch):
    import factorlab.simulation as simulation
    from factorlab.six.demo import run

    first = run(tmp_path)
    pins = [describe(path)["release_sha256"] for path in first]

    def unexpected(request):
        raise RuntimeError("previously committed evaluation was executed twice")

    monkeypatch.setattr(simulation, "replay", unexpected)
    assert [describe(path)["release_sha256"] for path in run(tmp_path)] == pins
