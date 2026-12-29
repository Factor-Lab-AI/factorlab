"""Hand-written validation for the controlled hypothesis specification language."""

import copy
import json

import pytest

from factorlab.six.hypotheses import spec as design
from factorlab.six.hypotheses import store


def l2(**changes):
    base = {
        "version": 1,
        "operator": "price_return",
        "params": {"lookback": 3, "direction": 1},
        "choices": {"lookback": [3, 5]},
        "metric": "mean_rank_ic",
    }
    return base | changes


def l3_mean(**changes):
    base = {
        "version": 1,
        "operator": "label_mean",
        "features": ["factor:drift"],
        "params": {"offset": 0.0},
        "choices": {"offset": [0.0, 0.01]},
        "metric": "neg_mse",
    }
    return base | changes


def l3_ridge(**changes):
    base = {
        "version": 1,
        "operator": "ridge_linear",
        "features": ["factor:drift"],
        "params": {"ridge_lambda": 0.0},
        "choices": {"ridge_lambda": [0.0, 0.1]},
        "metric": "mean_rank_ic",
    }
    return base | changes


def l4(**changes):
    base = {
        "version": 1,
        "operator": "top_fixed_weight",
        "params": {"count": 2, "weight": 0.4, "ascending": False},
        "choices": {"count": [1, 2]},
        "metric": "total_return",
    }
    return base | changes


def invalid(layer, value, features=None):
    with pytest.raises(ValueError) as caught:
        design.validate_spec(layer, value, available_features=features)
    assert str(caught.value) == "HYPOTHESIS_SPEC_INVALID"


def test_valid_specs_normalize_and_reject_mutation():
    cases = [
        ("L2", l2(), None),
        ("L2", l2(operator="intraday_return", params={"direction": 1}, choices={"direction": [1, -1]}), None),
        (
            "L2",
            l2(
                operator="return_spread",
                params={"short": 2, "long": 4, "direction": 1},
                choices={"short": [2], "long": [4, 5]},
            ),
            None,
        ),
        ("L3", l3_mean(), ["factor:drift", "d1:close"]),
        ("L3", l3_ridge(metric="neg_mse"), ["factor:drift"]),
        ("L4", l4(), None),
        ("L4", l4(operator="top_equal_weight", params={"count": 2, "ascending": True}), None),
    ]
    for layer, raw, features in cases:
        snapshot = copy.deepcopy(raw)
        normalized = design.validate_spec(layer, raw, available_features=features)
        assert raw == snapshot
        assert design.validate_spec(layer, normalized, available_features=features) == normalized
        assert normalized["metric"]
        assert normalized["params"]
        design.build_plugin(layer, "hyp_test", "1.0+abc", normalized)


@pytest.mark.parametrize(
    "value",
    [
        {**l2(), "extra": 1},
        l2(version=2),
        l2(version=True),
        l2(operator="unknown"),
        l2(operator=[]),
        l2(params={"lookback": 3}),
        l2(params={"lookback": 3, "direction": 1, "x": 1}),
        l2(params={"lookback": 3.0, "direction": 1}),
        l2(params={"lookback": True, "direction": 1}),
        l2(params={"lookback": 0, "direction": 1}),
        l2(params={"lookback": 121, "direction": 1}),
        l2(params={"lookback": 3, "direction": 0}),
        l2(params={"lookback": 3, "direction": 2}),
        l2(params={"lookback": 3, "direction": True}),
        l2(choices={"lookback": []}),
        l2(choices={"lookback": [3, 3]}),
        l2(choices={"lookback": [5]}),
        l2(choices={"lookback": [3.0, 5.0]}),
        l2(choices={"lookback": [3, True]}),
        l2(choices={"missing": [1]}),
        l2(choices=[]),
        l2(metric="total_return"),
        l2(
            operator="return_spread",
            params={"short": 4, "long": 4, "direction": 1},
            choices={},
        ),
        l2(
            operator="return_spread",
            params={"short": 3, "long": 5, "direction": 1},
            choices={"short": [3, 5], "long": [4, 6]},
        ),
    ],
)
def test_invalid_l2_specs(value):
    invalid("L2", value)


@pytest.mark.parametrize(
    "value,features",
    [
        (l3_mean(metric="mean_rank_ic"), ["factor:drift"]),
        (l3_mean(params={"offset": 0}), ["factor:drift"]),
        (l3_mean(params={"offset": float("nan")}), ["factor:drift"]),
        (l3_mean(params={"offset": float("inf")}), ["factor:drift"]),
        (l3_mean(params={"offset": 1_000_001.0}), ["factor:drift"]),
        (l3_mean(params={"offset": 0.0, "x": 0.0}), ["factor:drift"]),
        (l3_mean(choices={"offset": [0.01]}), ["factor:drift"]),
        (l3_mean(choices={"offset": [0, 1]}), ["factor:drift"]),
        (l3_mean(features=[]), ["factor:drift"]),
        (l3_mean(features=["factor:drift", "factor:drift"]), ["factor:drift"]),
        (l3_mean(features=["factor:unknown"]), ["factor:drift"]),
        (l3_mean(features=["../x"]), ["factor:drift"]),
        (l3_mean(features=["factor:drift"]), ["d1:close"]),
        (l3_mean(), None),
        (l3_mean(features="factor:drift"), ["factor:drift"]),
        (l3_ridge(params={"ridge_lambda": -0.1}), ["factor:drift"]),
        (l3_ridge(params={"ridge_lambda": True}), ["factor:drift"]),
        (l3_ridge(metric="market_ic"), ["factor:drift"]),
        (l3_ridge(choices={"ridge_lambda": [0.1]}), ["factor:drift"]),
        ({**l3_mean(), "extra": 1}, ["factor:drift"]),
        ({k: v for k, v in l3_mean().items() if k != "features"}, ["factor:drift"]),
    ],
)
def test_invalid_l3_specs(value, features):
    invalid("L3", value, features)


@pytest.mark.parametrize(
    "value",
    [
        l4(metric="mean_rank_ic"),
        l4(params={"count": 2, "weight": 0.4}),
        l4(params={"count": 2, "weight": 0.4, "ascending": False, "x": 1}),
        l4(params={"count": 0, "weight": 0.4, "ascending": False}),
        l4(params={"count": 33, "weight": 0.4, "ascending": False}),
        l4(params={"count": True, "weight": 0.4, "ascending": False}),
        l4(params={"count": 2.0, "weight": 0.4, "ascending": False}),
        l4(params={"count": 2, "weight": 0, "ascending": False}),
        l4(params={"count": 2, "weight": 0.0, "ascending": False}),
        l4(params={"count": 2, "weight": -0.1, "ascending": False}),
        l4(params={"count": 2, "weight": 1.1, "ascending": False}),
        l4(params={"count": 2, "weight": 1, "ascending": False}),
        l4(params={"count": 2, "weight": 0.4, "ascending": 1}),
        l4(params={"count": 2, "weight": 0.4, "ascending": False}, choices={"count": [2, 3]}),
        l4(params={"count": 2, "weight": 0.4, "ascending": False}, choices={"weight": [0.4, 0.6]}),
        l4(params={"count": 2, "weight": 0.4, "ascending": False}, choices={"count": [1, 1]}),
        l4(params={"count": 2, "weight": 0.4, "ascending": False}, choices={"count": [1.0, 2.0]}),
        l4(params={"count": 2, "weight": 0.4, "ascending": False}, choices={"unknown": [1]}),
        l4(params={"count": 2, "weight": 0.4, "ascending": False}, choices={"count": list(range(1, 18))}),
        l4(operator="top_equal_weight", params={"count": 2}, choices={}),
    ],
)
def test_invalid_l4_specs(value):
    invalid("L4", value)


def test_choice_combination_limit_is_enforced():
    weights = [round(0.001 * (i + 1), 3) for i in range(16)]
    spec = l4(
        params={"count": 1, "weight": 0.001, "ascending": False},
        choices={"count": list(range(1, 17)), "weight": weights, "ascending": [False, True]},
    )
    invalid("L4", spec)
    allowed = l4(
        params={"count": 1, "weight": 0.001, "ascending": False},
        choices={"count": list(range(1, 9)), "weight": weights, "ascending": [False, True]},
    )
    assert len(
        design.validate_spec("L4", allowed)["choices"]
    ) == 3


def test_parse_reply_accepts_question_spec_and_single_fence():
    layer_spec = l2()
    parsed = design.parse_reply(json.dumps({"spec": layer_spec}), layer="L2")
    assert parsed["spec"] == design.validate_spec("L2", layer_spec)
    question = design.parse_reply('{"question":"请明确窗口单位。"}', layer="L2")
    assert question == {"question": "请明确窗口单位。"}
    fenced = "```json\n" + json.dumps({"spec": layer_spec}) + "\n```"
    assert design.parse_reply(fenced, layer="L2")["spec"] == parsed["spec"]
    assert design.parse_reply("```\n{\"question\":\"请说明假设。\"}\n```", layer="L3") == {
        "question": "请说明假设。"
    }


@pytest.mark.parametrize("layer,wire,expected,key", [
    ("L3", l3_mean(params={"offset": 0}, choices={"offset": [0, 0.01]}), l3_mean(), "offset"),
    ("L3", l3_mean(choices={"offset": [0, 0.01]}), l3_mean(), "offset"),
    ("L3", l3_ridge(params={"ridge_lambda": 0}, choices={"ridge_lambda": [0, 0.1]}),
     l3_ridge(), "ridge_lambda"),
    ("L4", l4(params={"count": 1, "weight": 1, "ascending": False}, choices={}),
     l4(params={"count": 1, "weight": 1.0, "ascending": False}, choices={}), "weight"),
])
def test_parse_json_numeric_spelling_only_for_declared_floats(layer, wire, expected, key):
    normalized = design.parse_reply(
        json.dumps({"spec": wire}), layer=layer, available_features=["factor:drift"]
    )["spec"]
    assert type(normalized["params"][key]) is float
    assert all(type(v) is float for v in normalized["choices"].get(key, []))
    assert json.dumps(normalized, sort_keys=True) == json.dumps(expected, sort_keys=True)
    # Stored definitions must still be in canonical form.
    invalid(layer, wire, ["factor:drift"])


@pytest.mark.parametrize("raw", [
    l3_mean(params={"offset": True}), l3_mean(params={"offset": "0"}),
    l3_mean(params={"offset": 10**400}), l3_mean(params={"offset": -1_000_001}),
    l3_mean(choices={"offset": [0, 0.0]}), l3_mean(choices={"offset": [False, 0.01]}),
    l3_mean(choices={"offset": [0, 10**400]}), l3_mean(choices={"offset": "0"}),
    l3_mean(params={}), l3_mean(choices=None), l3_mean(params=[]), l3_mean(operator=[]),
    l3_mean(version=1.0), l3_mean(choices={"bogus": [0]}),
])
def test_json_float_compatibility_keeps_invalid_designs_out(raw):
    with pytest.raises(ValueError, match="HYPOTHESIS_SPEC_INVALID"):
        design.parse_reply(json.dumps({"spec": raw}), layer="L3", available_features=["factor:drift"])
    with pytest.raises(ValueError, match="HYPOTHESIS_SPEC_INVALID"):
        design.parse_reply(json.dumps({"spec": l2(params={"lookback":3.0,"direction":1})}), layer="L2")


@pytest.mark.parametrize(
    "raw,code",
    [
        ('{"spec":{},"spec":{}}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"spec":{"version":NaN}}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"spec":{"version":Infinity}}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"spec":{}} trailing', "HYPOTHESIS_REPLY_INVALID"),
        ("plain prose", "HYPOTHESIS_REPLY_INVALID"),
        ('["spec"]', "HYPOTHESIS_REPLY_INVALID"),
        ('{"spec":[]}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"question":""}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"question":"' + "x" * 501 + '"}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"question":"read /tmp/a.py"}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"question":"<script>x</script>"}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"question":"use `exec`"}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"question":"token=PRIVATE"}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"question":"ok","extra":1}', "HYPOTHESIS_REPLY_INVALID"),
        ('{"spec":{}}', "HYPOTHESIS_SPEC_INVALID"),
        ('{"spec":{"version":1,"operator":"price_return","params":{"lookback":3,"direction":1},"choices":{"lookback":[3,5]},"metric":"mean_rank_ic","extra":1}}', "HYPOTHESIS_SPEC_INVALID"),
        ('{"spec":{"version":1,"operator":"price_return","params":{"lookback":3.0,"direction":1},"choices":{},"metric":"mean_rank_ic"}}', "HYPOTHESIS_SPEC_INVALID"),
        ("```json\n{\"spec\":{}}\n```\n```", "HYPOTHESIS_REPLY_INVALID"),
    ],
)
def test_parse_reply_rejects_bad_or_unsafe_replies(raw, code):
    with pytest.raises(ValueError) as caught:
        design.parse_reply(raw, layer="L2")
    assert str(caught.value) == code


def test_parse_reply_rejects_oversized_and_non_string():
    for raw in (None, 3, {"spec": {}}, "x" * (256 * 1024 + 1)):
        with pytest.raises(ValueError) as caught:
            design.parse_reply(raw, layer="L2")
        assert str(caught.value) == "HYPOTHESIS_REPLY_INVALID"


def test_hypothesis_is_single_line_500_chars_and_safe():
    assert design.safe_hypothesis("创建新因子") == "创建新因子"
    for value in (None, "", "  x", "x " * 2, "line1\nline2", "a" * 501, "a" * 500 + "b"):
        with pytest.raises(ValueError) as caught:
            design.safe_hypothesis(value)
        assert str(caught.value) == "HYPOTHESIS_INPUT_INVALID"
    for value in ("read /tmp/a.py", "token=abc", "use `python`", "http://example.com"):
        with pytest.raises(ValueError) as caught:
            design.safe_hypothesis(value)
        assert str(caught.value) == "HYPOTHESIS_INPUT_INVALID"


def test_identity_and_seals_bind_every_input():
    spec = design.validate_spec("L3", l3_mean(), available_features=["factor:drift"])
    base = design.plugin_identity(
        project_id="p", layer="L3", hypothesis="h", spec=spec,
        input_sha256="a" * 64, skill_sha256="b" * 64,
    )
    assert base[0] == "hyp_" + base[2][:16]
    assert base[1] == "1.0+" + base[2][:12]
    assert design.plugin_identity(
        project_id="p", layer="L3", hypothesis="h", spec=spec,
        input_sha256="a" * 64, skill_sha256="b" * 64,
    ) == base
    for change in (
        {"project_id": "q"},
        {"layer": "L4"},
        {"hypothesis": "other"},
        {"spec": design.validate_spec("L3", l3_mean(params={"offset": 0.01}, choices={"offset": [0.0, 0.01]}), available_features=["factor:drift"])},
        {"input_sha256": "c" * 64},
        {"skill_sha256": "d" * 64},
    ):
        args = {
            "project_id": "p", "layer": "L3", "hypothesis": "h", "spec": spec,
            "input_sha256": "a" * 64, "skill_sha256": "b" * 64,
        } | change
        assert design.plugin_identity(**args) != base


def test_summary_prompt_and_metadata_are_controlled():
    spec = design.validate_spec("L4", l4())
    text = design.summary("L4", spec)
    assert "固定权重" in text and "total_return" in text and len(text) <= 500
    assert "{" in text or "count" in text
    skill = {"name": "factorlab-strategies", "sha256": "a" * 64, "instructions": "SKILL BYTES"}
    meta = design.metadata("L4", None, "model:trend_score")
    prompt = json.loads(
        design.prompt(
            layer="L4",
            skill=skill,
            meta=meta,
            hypothesis="创建独立策略",
            previous=spec,
        )
    )
    assert prompt["skill"] == skill
    assert prompt["inputs"] == {"signal": "model:trend_score"}
    assert prompt["hypothesis"] == "创建独立策略"
    assert prompt["previous"] == spec
    assert "controlled schema" in prompt["instruction"].lower()
    assert "code" in prompt["instruction"]
    assert not {"project", "run_id", "model", "effort", "history"}.intersection(prompt)
    for layer, expected in (
        ("L2", {"fields"}),
        ("L3", {"features"}),
        ("L4", {"signal"}),
    ):
        metadata = design.metadata(
            layer,
            ["factor:drift"] if layer == "L3" else None,
            "model:trend_score" if layer == "L4" else None,
        )
        sent = {
            key: value
            for key, value in metadata.items()
            if key in {"fields", "features", "signal"} and value
        }
        assert set(sent) == expected
    digest_a = design.input_digest(
        layer="L3", project_id="p", run_id="r", releases={"a": "b"},
        meta=design.metadata("L3", ["factor:drift"], None),
    )
    digest_b = design.input_digest(
        layer="L3", project_id="p", run_id="r", releases={"a": "b"},
        meta=design.metadata("L3", ["factor:drift", "d1:close"], None),
    )
    assert digest_a != digest_b and len(digest_a) == 64


def test_plugin_record_seal_and_tamper_detection():
    spec = design.validate_spec("L2", l2())
    plugin_id, version, identity = design.plugin_identity(
        project_id="p", layer="L2", hypothesis="h", spec=spec,
        input_sha256="a" * 64, skill_sha256="b" * 64,
    )
    record = store.plugin_record(
        plugin_id=plugin_id, layer="L2", version=version, spec=spec,
        summary=design.summary("L2", spec), metric=spec["metric"],
        input_sha256="a" * 64, skill_sha256="b" * 64,
        hypothesis_sha256="c" * 64, design_sha256=identity,
        command_id="hyp-ref", created_at="2026-01-01T00:00:00.000+00:00",
    )
    parsed = store.parse_row(record)
    assert parsed is not None
    assert parsed["plugin"] == {
        "id": plugin_id, "version": version,
        "params": spec["params"], "choices": spec["choices"],
    }
    assert store.listing_entry(parsed)["summary"] == design.summary("L2", spec)
    bad = dict(record, summary="tampered")
    assert store.parse_row(bad) is None
    bad = dict(record, id="hyp_0000000000000000")
    assert store.parse_row(bad) is None
    bad = dict(record, spec="{}")
    assert store.parse_row(bad) is None
    bad = dict(record, spec="not json")
    assert store.parse_row(bad) is None
    bad = dict(record, created_at="other")
    assert store.parse_row(bad) is None
    bad = {k: v for k, v in record.items() if k != "design_sha256"}
    assert store.parse_row(bad) is None


def test_build_plugin_series_and_closures():
    l3 = design.validate_spec("L3", l3_mean(), available_features=["factor:drift"])
    plugin = design.build_plugin("L3", "hyp_l3", "1.0+abc", l3)
    assert plugin.name == "hyp_l3" and plugin.entity_kind == "security"
    samples = [{"features": {"factor:drift": 1.0}, "label": 0.02}]
    model = plugin.fit(samples, ("factor:drift",), plugin.default_params, {})
    predicted = plugin.predict(model, [
        {"sid": "A", "signal_at": "2025-01-06T16:00:00.000000Z",
         "features": {"factor:drift": None}},
    ])
    assert predicted == [{
        "sid": "A", "signal_at": "2025-01-06T16:00:00.000000Z",
        "score": 0.02, "reason": "OK",
    }]
    ridge = design.build_plugin(
        "L3", "hyp_ridge", "1.0+abc",
        design.validate_spec("L3", l3_ridge(), available_features=["factor:drift"]),
    )
    assert ridge.preprocessor == "fold_mean_impute+population_stdscale"
    rule = design.build_plugin("L4", "hyp_l4", "1.0+abc", design.validate_spec("L4", l4()))
    assert rule.decide([{"sid": "A", "value": 0.2}], rule.params) == {"A": 0.4}
    assert design.summary("L4", design.validate_spec(
        "L4",
        l4(params={"count": 2, "weight": 0.4, "ascending": False}, choices={}),
    )).endswith("。")
    assert "无（固定默认）" in design.summary("L4", design.validate_spec(
        "L4",
        l4(params={"count": 2, "weight": 0.4, "ascending": False}, choices={}),
    ))


def test_spec_boundary_errors_and_prompt_limit():
    for layer, value in (("L5", l2()), ("L2", []), ("L2", None)):
        with pytest.raises(ValueError) as caught:
            design.validate_spec(layer, value)
        assert str(caught.value) == "HYPOTHESIS_SPEC_INVALID"
    with pytest.raises(ValueError) as caught:
        design.instructions("L5")
    assert str(caught.value) == "HYPOTHESIS_SCOPE"
    with pytest.raises(ValueError) as caught:
        design.prompt(
            layer="L2",
            skill={"name": "s", "sha256": "a" * 64, "instructions": "x" * 40000},
            meta=design.metadata("L2", None, None),
            hypothesis="h",
            previous=None,
        )
    assert str(caught.value) == "CHANNEL_PROMPT_INVALID"


def test_store_resolve_plugin_corruption_and_missing(tmp_path):
    assert store.resolve_plugin(tmp_path, "L2", "hyp_x") is None
    assert store.resolve_plugin(tmp_path, "L9", "hyp_x") is None
    assert store.resolve_plugin(tmp_path, "L2", None) is None
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "studio.sqlite").write_text("not a database")
    assert store.resolve_plugin(bad, "L2", "hyp_x") is None
    good = tmp_path / "good"
    good.mkdir()
    import sqlite3

    conn = sqlite3.connect(good / "studio.sqlite")
    conn.execute(
        "CREATE TABLE hypothesis_plugins(id TEXT PRIMARY KEY, layer TEXT, version TEXT, "
        "spec TEXT, summary TEXT, metric TEXT, input_sha256 TEXT, skill_sha256 TEXT, "
        "hypothesis_sha256 TEXT, design_sha256 TEXT, command_id TEXT, created_at TEXT, "
        "seal TEXT, state TEXT)"
    )
    conn.execute(
        "INSERT INTO hypothesis_plugins VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("hyp_x", "L2", "1.0", "not json", "s", "m", "a", "b", "c", "d", "e", "f", "g", "registered"),
    )
    conn.execute(
        "INSERT INTO hypothesis_plugins VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("hyp_y", "L3", "1.0", json.dumps({"features": ["factor:drift"]}), "s", "m",
         "a", "b", "c", "d", "e", "f", "g", "registered"),
    )
    conn.execute(
        "INSERT INTO hypothesis_plugins VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("hyp_z", "L2", "1.0", "{}", "s", "m", "a", "b", "c", "d", "e", "f", "g", "pending"),
    )
    conn.commit()
    conn.close()
    for plugin_id in ("hyp_x", "hyp_y", "hyp_z"):
        assert store.resolve_plugin(good, "L2", plugin_id) is None
    record = {"id": "a", "layer": "L2", "version": "1", "spec": "{}", "summary": "s",
              "metric": "m", "input_sha256": "i", "skill_sha256": "k",
              "hypothesis_sha256": "h", "design_sha256": "d",
              "command_id": "old", "created_at": "today"}
    row = dict(record, command_id="new", created_at="tomorrow")
    assert store.content_matches(row, record) is True
    assert store.content_matches(dict(row, summary="other"), record) is False


def test_store_parse_row_type_and_metric_mismatch(tmp_path):
    for bad_spec in (123, "[]", "not json"):
        record = store.plugin_record(
            plugin_id="hyp_x", layer="L2", version="1.0+abc", spec=l2(),
            summary="s", metric="mean_rank_ic", input_sha256="a" * 64,
            skill_sha256="b" * 64, hypothesis_sha256="c" * 64,
            design_sha256="d" * 64, command_id="ref", created_at="t",
        )
        record["spec"] = bad_spec
        record["id"] = "hyp_" + "d" * 16
        record["version"] = "1.0+" + "d" * 12
        record["seal"] = design.plugin_seal(
            plugin_id=record["id"], layer="L2", version=record["version"],
            spec=l2(), summary="s", metric="mean_rank_ic",
            input_sha256="a" * 64, skill_sha256="b" * 64,
            hypothesis_sha256="c" * 64, design_sha256="d" * 64,
            command_id="ref", created_at="t",
        )
        assert store.parse_row(record) is None
    spec = design.validate_spec("L2", l2())
    identity = "e" * 64
    record = store.plugin_record(
        plugin_id="hyp_" + identity[:16], layer="L2", version="1.0+" + identity[:12],
        spec=spec, summary="s", metric="total_return", input_sha256="a" * 64,
        skill_sha256="b" * 64, hypothesis_sha256="c" * 64,
        design_sha256=identity, command_id="ref", created_at="t",
    )
    assert store.parse_row(record) is None

    import sqlite3

    db = tmp_path / "plugin.sqlite"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE hypothesis_plugins(id TEXT PRIMARY KEY, layer TEXT, version TEXT, "
        "spec TEXT, summary TEXT, metric TEXT, input_sha256 TEXT, skill_sha256 TEXT, "
        "hypothesis_sha256 TEXT, design_sha256 TEXT, command_id TEXT, created_at TEXT, "
        "seal TEXT, state TEXT)"
    )
    for plugin_id, layer, raw in (("hyp_l3a", "L3", "[]"), ("hyp_l3b", "L3", "not json")):
        conn.execute(
            "INSERT INTO hypothesis_plugins VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (plugin_id, layer, "1", raw, "s", "m", "a", "b", "c", "d", "e", "f", "g", "registered"),
        )
    conn.commit()
    conn.close()
    folder = tmp_path / "dir"
    folder.mkdir()
    (folder / "studio.sqlite").symlink_to(db)
    assert store.resolve_plugin(folder, "L3", "hyp_l3a") is None
    assert store.resolve_plugin(folder, "L3", "hyp_l3b") is None
    assert store.resolve_plugin(folder, "L2", "hyp_absent") is None
