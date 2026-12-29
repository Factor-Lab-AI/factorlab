"""Explicit selection of the native operator must not change its clock or lineage."""

from dataclasses import replace
import json

import pytest

from factorlab.io.artifacts import describe, read_rows
from factorlab.mining.factors import factor_plugins
from factorlab.mining.pipeline import MiningFold, run_mining
from tests.factorlab.integration.test_blank_label_session import scenario
from tests.factorlab.unit.mining.synthetic import mining_folds, publish_demo


@pytest.fixture(scope="module")
def gap(tmp_path_factory):
    data, run, _ = scenario(tmp_path_factory.mktemp("native") / "business", 24, 1)
    times = [s["bar_end"] for s in data.sessions]
    fold = MiningFold("fit", times[0], times[20], times[50], times[56], times[56])
    return data, times, (run.release("dataset"), data.domain, [fold])


def mine(path, source, registry=None, budget=1):
    d1, domain, folds = source
    return run_mining(
        d1, registry=registry, name="momentum", version="1", run_id="same",
        work_dir=path / "work", out_root=path / "publish", domain=domain,
        folds=folds, budget=budget,
    )


def lineage(release):
    definition, = read_rows(release, "factor_def")
    trial, = read_rows(release, "trial")
    run, = read_rows(release, "run")
    config = json.loads(run["config_json"])["candidates"][0]
    return (definition, config["requires"], config["implementation_sha256"],
            trial["implementation_sha256"], trial["inputs"], describe(release)["inputs"])


def test_explicit_native_registration_preserves_every_missing_price(gap, tmp_path):
    _, times, source = gap
    default = mine(tmp_path / "default", source)
    native = factor_plugins()["MOM_20"]
    explicit = mine(tmp_path / "explicit", source, {native.name: native})
    observed = {
        (mode, row["sid"], row["signal_at"]): (row["value"], row["reason"])
        for mode, release in (("default", default), ("explicit", explicit))
        for row in read_rows(release, "factor_value") if times[24] <= row["signal_at"] <= times[44]
    }
    assert observed == {(mode, sid, at): (None, "MISSING_INPUT")
                        for mode in ("default", "explicit") for sid in "ABCD" for at in times[25:45]}


@pytest.mark.parametrize("form", ["single", "complete", "already_declared"])
def test_equivalent_native_inputs_and_recovery(gap, tmp_path, form):
    data, times, source = gap
    default = mine(tmp_path / "default", source)
    plugin = factor_plugins()["MOM_20"]
    if form == "already_declared":
        plugin = replace(plugin, requires=(*plugin.requires, "sessions"))
    original = plugin.requires
    registry = factor_plugins() if form == "complete" else {plugin.name: plugin}
    explicit = mine(tmp_path / "explicit", source, registry)
    assert registry["MOM_20"].requires == original
    assert lineage(explicit) == lineage(default)
    assert lineage(explicit)[1] == ["bars", "membership", "sessions"]
    values = read_rows(explicit, "factor_value")
    assert values == read_rows(default, "factor_value")
    for sid in "ABCD":
        closes = {r["bar_end"]: r["close"] for r in data.bars if r["sid"] == sid}
        recovered, = (r for r in values if r["sid"] == sid and r["signal_at"] == times[45])
        assert recovered["reason"] == "OK"
        assert recovered["value"] == pytest.approx(
            closes[times[45]] / closes[times[25]] - 1, rel=0, abs=1e-12)


def test_old_dataset_without_sessions_has_the_same_lineage(tmp_path):
    demo = publish_demo(tmp_path / "old")
    source = demo.d1, demo.domain, mining_folds(demo.days)[:1]
    default = mine(tmp_path / "default", source)
    native = factor_plugins()["MOM_20"]
    explicit = mine(tmp_path / "explicit", source, {native.name: native})
    assert read_rows(default, "factor_value") == read_rows(explicit, "factor_value")
    assert lineage(default) == lineage(explicit)
    assert lineage(explicit)[1] == ["bars", "membership"]
    required = replace(native, requires=(*native.requires, "sessions"))
    with pytest.raises(ValueError, match="MISSING_REQUIRED_INPUT: sessions"):
        mine(tmp_path / "unavailable", source, {required.name: required})


@pytest.mark.parametrize("mode", ["same_name", "mixed", "outside_budget"])
def test_external_supply_depends_only_on_the_executed_plugin(gap, tmp_path, mode):
    _, times, source = gap
    native = factor_plugins()["MOM_20"]
    seen = []
    name = native.name if mode == "same_name" else "independent"

    def external(data, signals, params):
        seen.append((set(data), all("volume" in r for r in data["bars"])))
        return [dict(r, name=name) for r in native.compute(data, signals, params)]

    plugin = replace(native, name=name, compute=external)
    registry = {native.name: native, name: plugin}
    release = mine(tmp_path, source, registry, 2 if mode == "mixed" else 1)
    if mode == "outside_budget":
        assert seen == []
        assert "volume" not in describe(release)["inputs"][0]["projection"]["bars"]
        return
    assert seen and all(keys == {"bars", "membership"} and volume for keys, volume in seen)
    definitions = {row["name"]: json.loads(row["requires"]) for row in read_rows(release, "factor_def")}
    assert definitions[name] == ["bars", "membership"]
    if mode == "mixed":
        assert definitions[native.name] == ["bars", "membership", "sessions"]
        assert {r["reason"] for r in read_rows(release, "factor_value")
                if r["signal_at"] == times[25] and r["name"] == native.name} == {"MISSING_INPUT"}
