"""Service-level hypothesis design, confirmation, search, archive and restart."""

from __future__ import annotations

import hashlib
import json
import math
import sys

import pytest
from test_project_studio import open_app

from factorlab import model_events
from factorlab.io.artifacts import read_rows
from factorlab.six.hypotheses import Hypotheses
from test_project_studio import original as original
from test_project_studio import workspace as workspace

__all__ = ["original", "workspace", "channel_runtime"]

L2_SPEC_1 = {
    "version": 1,
    "operator": "price_return",
    "params": {"lookback": 3, "direction": 1},
    "choices": {"lookback": [3, 5]},
    "metric": "mean_rank_ic",
}
L2_SPEC_2 = {
    "version": 1,
    "operator": "price_return",
    "params": {"lookback": 5, "direction": 1},
    "choices": {"lookback": [3, 5]},
    "metric": "mean_rank_ic",
}
L3_SPEC_1 = {
    "version": 1,
    "operator": "label_mean",
    "features": ["factor:drift"],
    "params": {"offset": 0.0},
    "choices": {"offset": [0.0, 0.01]},
    "metric": "neg_mse",
}
L3_SPEC_2 = {
    "version": 1,
    "operator": "label_mean",
    "features": ["factor:drift"],
    "params": {"offset": 0.01},
    "choices": {"offset": [0.0, 0.01]},
    "metric": "neg_mse",
}
L4_SPEC_1 = {
    "version": 1,
    "operator": "top_fixed_weight",
    "params": {"count": 2, "weight": 0.4, "ascending": False},
    "choices": {"count": [1, 2]},
    "metric": "total_return",
}
L4_SPEC_2 = {
    "version": 1,
    "operator": "top_fixed_weight",
    "params": {"count": 1, "weight": 0.4, "ascending": False},
    "choices": {"count": [1, 2]},
    "metric": "total_return",
}
CASES = {
    "L2": (
        L2_SPEC_1,
        L2_SPEC_2,
        "只用本项目的合成日线。创建新的因子：相隔 3 个交易日的收盘收益，窗口候选为整数 3 和 5；"
        "缺失任一端价格时返回空值并说明原因。先给我新插件和搜索参数预览。",
        "把默认窗口改为 5，保留 3 和 5 两个候选及上一版本。",
        {"lookback"},
        "factorlab-factors",
    ),
    "L3": (
        L3_SPEC_1,
        L3_SPEC_2,
        "用本项目已有的合成 factor:drift，创建独立模型，以训练折的标签均值作为每个证券的预测；"
        "搜索参数为有限偏移量 0.0 和 0.01，默认 0.0。缺特征不改变这个常量预测。先预览，不启动。",
        "默认偏移量改为 0.01，保留上一版本和搜索范围。",
        {"offset"},
        "factorlab-models",
    ),
    "L4": (
        L4_SPEC_1,
        L4_SPEC_2,
        "只用当前合成证券信号，创建独立策略：分数从高到低选前两只，并列按证券 ID 排序；"
        "每只固定权重 0.4，缺名额留现金，空分不入选。数量候选为整数 1 和 2，默认 2。先预览。",
        "默认数量改为 1，保留两个候选和旧版本。",
        {"count"},
        "factorlab-strategies",
    ),
}


@pytest.fixture
def channel_runtime(workspace, monkeypatch, tmp_path):
    home = tmp_path / "empty"
    home.mkdir()
    for name in ("HOME", "CODEX_HOME", "PATH"):
        monkeypatch.setenv(name, str(home))
    for name in ("ENABLE_MODEL_CALLS", "CHANNELS_CATALOG", "HTTP_MODELS", "DEMO_AGENT_DIRS"):
        monkeypatch.delenv("FACTORLAB_" + name, raising=False)
    calls = tmp_path / "inputs"
    output = tmp_path / "reply"
    output.write_text("")
    exe = tmp_path / "test_model"
    exe.write_text(f"""#!{sys.executable}
import json, sys
with open({str(calls)!r}, 'a') as dst:
    print(json.dumps([sys.argv[1:], json.load(sys.stdin)]), file=dst)
print(open({str(output)!r}).read())
""")
    exe.chmod(0o700)
    file = tmp_path / "commands.json"
    file.write_text(
        json.dumps(
            {
                "commands": [
                    dict(
                        provider="LAB",
                        name="Synthetic",
                        executable=str(exe),
                        args=["{model}", "{effort}"],
                        models=[dict(id="unit", efforts=["low", "high"])],
                        timeout_s=10,
                    )
                ]
            }
        )
    )
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", str(file))
    app = open_app(workspace)
    runtime = app.state.studio
    if not hasattr(runtime, "hypotheses"):
        runtime.hypotheses = Hypotheses(runtime)
    row = next(item for item in runtime.channels() if item["provider"] == "LAB")
    model = {
        "mode": "command",
        "provider": "LAB",
        "revision": row["revision"],
        "model": "unit",
        "effort": "high",
    }
    yield {
        "app": app,
        "runtime": runtime,
        "model": model,
        "output": output,
        "calls": calls,
        "workspace": workspace,
        "tmp": tmp_path,
    }


def reply(channel, obj):
    channel["output"].write_text(json.dumps(obj, ensure_ascii=False))


def count_calls(channel):
    path = channel["calls"]
    return len(path.read_text().splitlines()) if path.exists() else 0


def payload(runtime, layer, hypothesis, model, prior="", **changes):
    return {
        "run_id": runtime.options["run_id"],
        "layer": layer,
        "hypothesis": hypothesis,
        "model": model,
        "confirm_calls": True,
        "max_calls": 1,
        "prior": prior,
    } | changes


def expect_code(fn, code):
    with pytest.raises(ValueError) as caught:
        fn()
    assert str(caught.value) == code
    return caught.value


def job_config(preview, **changes):
    return {
        "name": "Hypothesis study",
        "layer": preview["layer"],
        "dataset": "project",
        "generations": 1,
        "iterations": 1,
        "candidates": 2,
        "patience": 0,
        "min_delta": 0.0,
        "budget": 2,
        "seed": 7,
        "params": {"plugin": preview["plugin"]["id"]},
    } | changes


def start_payload(runtime, preview, config, **changes):
    return {
        "run_id": runtime.options["run_id"],
        "draft_id": preview["draft_id"],
        "digest": preview["digest"],
        "confirm": True,
        "config": config,
    } | changes


def run_job(runtime, job_id, limit=30):
    for _ in range(limit):
        runtime.advance()
        detail = runtime.jobs.detail(job_id)
        if detail["state"] in ("completed", "failed", "stopped"):
            return detail
    return runtime.jobs.detail(job_id)


def _independent_neg_mse(release_path, model_name):
    predictions = read_rows(release_path, "prediction")
    labels = read_rows(release_path, "label_value")
    folds = read_rows(release_path, "fold")
    assert [row["fold"] for row in folds] == ["search"]
    as_of = folds[0]["as_of"]
    wanted = {}
    for row in labels:
        if row["fold"] == "search" and row["stage"] == "score" and row["usable"] == 1:
            if row["value"] is not None and row["label_known_at"] <= as_of:
                wanted[(row["sid"], row["signal_at"])] = row["value"]
    errors = []
    for row in predictions:
        if row["fold"] == "search" and row["model"] == model_name and row["selected"] == 1:
            key = (row["sid"], row["signal_at"])
            if key in wanted and row["score"] is not None:
                errors.append((row["score"] - wanted[key]) ** 2)
    assert errors
    return -sum(errors) / len(errors)


@pytest.mark.parametrize("layer", ["L2", "L3", "L4"])
def test_full_generation_revision_search_archive_and_restart(channel_runtime, monkeypatch, layer):
    channel = channel_runtime
    rt = channel["runtime"]
    workspace = channel["workspace"]
    root, _dist = workspace
    spec1, spec2, hypothesis1, hypothesis2, expected_keys, skill_name = CASES[layer]
    original_sources = {
        path: path.read_bytes()
        for path in (
            root / "factorlab.toml",
            root / "factors" / "drift.py",
            root / "models" / "regression.py",
            root / "strategies" / "leaders.py",
        )
    }
    seen_exchanges = []
    original_exchange = model_events.exchange

    def spy(profile, **kwargs):
        seen_exchanges.append((dict(profile), kwargs))
        return original_exchange(profile, **kwargs)

    monkeypatch.setattr(model_events, "exchange", spy)

    listing0 = rt.hypotheses.listing(layer)
    assert listing0["run_id"] == rt.options["run_id"] and listing0["layer"] == layer
    assert listing0["skill"]["name"] == skill_name
    assert listing0["calls_enabled"] is True
    assert listing0["plugins"] == []
    from pathlib import Path

    repo_skill = Path(__file__).resolve().parents[3] / "skills" / skill_name / "SKILL.md"
    assert listing0["skill"]["sha256"] == hashlib.sha256(repo_skill.read_bytes()).hexdigest()

    reply(channel, {"spec": spec1})
    first = rt.hypotheses.dispatch(
        "generate", payload(rt, layer, hypothesis1, channel["model"]), "turn-1", "browser-a"
    )
    assert first["ok"] is True and first["status"] == "ready"
    preview = first["preview"]
    assert set(preview) == {
        "draft_id", "digest", "layer", "plugin", "spec", "summary", "metric",
        "input_sha256", "skill_sha256",
    }
    assert preview["layer"] == layer
    assert set(preview["plugin"]) == {"id", "version", "params", "choices"}
    assert preview["plugin"]["id"].startswith("hyp_")
    assert preview["plugin"]["params"] == spec1["params"]
    assert preview["plugin"]["choices"] == spec1["choices"]
    assert preview["metric"] == spec1["metric"]
    assert preview["spec"] == spec1
    assert isinstance(preview["summary"], str) and preview["summary"]
    assert len(preview["digest"]) == len(preview["input_sha256"]) == 64
    assert preview["skill_sha256"] == listing0["skill"]["sha256"]
    plugin_id = preview["plugin"]["id"]
    assert count_calls(channel) == 1
    assert payload(rt, layer, hypothesis1, channel["model"]) == payload(
        rt, layer, hypothesis1, channel["model"]
    )
    assert rt.hypotheses.dispatch(
        "generate", payload(rt, layer, hypothesis1, channel["model"]), "turn-1", "browser-a"
    ) == first
    assert count_calls(channel) == 1
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "generate",
            payload(rt, layer, hypothesis1, channel["model"], confirm_calls=True, max_calls=2),
            "turn-1",
            "browser-a",
        ),
        "IDEMPOTENCY_CONFLICT",
    )
    assert plugin_id not in [item["id"] for item in rt.options["catalog"][layer]]
    assert rt.hypotheses.listing(layer)["plugins"] == []

    args, prompt = json.loads(channel["calls"].read_text().splitlines()[0])
    assert args == ["unit", "high"]
    assert set(prompt) == {
        "instruction", "skill", "layer", "inputs", "hypothesis", "previous", "response_format",
    }
    assert prompt["hypothesis"] == hypothesis1 and prompt["previous"] is None
    assert prompt["skill"]["name"] == skill_name
    assert hashlib.sha256(prompt["skill"]["instructions"].encode()).hexdigest() == (
        listing0["skill"]["sha256"]
    )
    if layer == "L2":
        assert prompt["inputs"] == {"fields": [
            "bars.open", "bars.close", "bars.volume", "sessions.bar_end", "membership",
        ]}
    if layer == "L3":
        assert prompt["inputs"] == {"features": ["factor:drift"]}
    if layer == "L4":
        assert prompt["inputs"] == {"signal": "model:trend_score"}
    for secret in (
        str(root), rt.options["run_id"], rt.options["project_id"],
        preview["draft_id"], preview["digest"], "PRIVATE_SENTINEL",
    ):
        assert secret not in json.dumps(prompt, ensure_ascii=False)
    profile, kwargs = seen_exchanges[-1]
    assert kwargs["operation"] == "hypothesis" and kwargs["skill"] == skill_name
    assert kwargs["layer"] == layer
    assert profile["provider"] == "LAB" and profile["model"] == "unit"
    assert profile["effort"] == "high" and profile["mode"] == "command"

    cfg1 = job_config(preview)
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start", start_payload(rt, preview, cfg1), "start-stranger", "browser-b"
        ),
        "HYPOTHESIS_INVALID_DRAFT",
    )

    reply(channel, {"spec": spec2})
    second = rt.hypotheses.dispatch(
        "generate",
        payload(rt, layer, hypothesis2, channel["model"], prior=preview["draft_id"]),
        "turn-2",
        "browser-a",
    )
    preview2 = second["preview"]
    assert preview2["plugin"]["id"] != plugin_id
    assert preview2["plugin"]["version"] != preview["plugin"]["version"]
    assert preview2["spec"] == spec2
    assert preview2["plugin"]["choices"] == spec2["choices"]
    assert preview2["plugin"]["params"] == spec2["params"]
    assert count_calls(channel) == 2
    _, prompt2 = json.loads(channel["calls"].read_text().splitlines()[1])
    assert prompt2["hypothesis"] == hypothesis2
    assert prompt2["previous"] == spec1
    assert preview["draft_id"] not in json.dumps(prompt2, ensure_ascii=False)
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start", start_payload(rt, preview, cfg1), "start-old", "browser-a"
        ),
        "HYPOTHESIS_INVALID_DRAFT",
    )
    assert rt.hypotheses.listing(layer)["plugins"] == []
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start",
            start_payload(rt, preview2, cfg1),
            "start-wrong-plugin",
            "browser-a",
        ),
        "INVALID_PLUGIN",
    )
    assert rt.hypotheses.listing(layer)["plugins"] == []

    cfg2 = job_config(preview2)
    receipt = rt.hypotheses.dispatch(
        "start", start_payload(rt, preview2, cfg2), "confirm-2", "browser-a"
    )
    assert set(receipt) == {"ok", "run_id"} and receipt["ok"] is True
    job_id = receipt["run_id"]
    assert rt.hypotheses.dispatch(
        "start", start_payload(rt, preview2, cfg2), "confirm-2", "browser-a"
    ) == receipt
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start", start_payload(rt, preview2, cfg2 | {"seed": 8}), "confirm-2", "browser-a"
        ),
        "IDEMPOTENCY_CONFLICT",
    )
    expect_code(
        lambda: rt.hypotheses.dispatch(
            "start", start_payload(rt, preview2, cfg2), "confirm-3", "browser-a"
        ),
        "HYPOTHESIS_INVALID_DRAFT",
    )
    plugin2_id = preview2["plugin"]["id"]
    catalog = rt.options["catalog"][layer]
    entry = next(item for item in catalog if item["id"] == plugin2_id)
    assert entry == preview2["plugin"]
    plugins = rt.hypotheses.listing(layer)["plugins"]
    assert len(plugins) == 1 and plugins[0]["plugin"] == preview2["plugin"]
    assert plugins[0]["summary"] == preview2["summary"]
    assert plugins[0]["metric"] == preview2["metric"]
    assert plugins[0]["spec"] == spec2
    assert plugins[0]["input_sha256"] == preview2["input_sha256"]
    assert plugins[0]["skill_sha256"] == preview2["skill_sha256"]

    detail = run_job(rt, job_id)
    assert detail["state"] == "completed" and detail["completed"] == 2
    assert len(detail["trials"]) == 2
    assert all(trial["error"] in (None, "") for trial in detail["trials"])
    assert all(trial["score"] is not None and math.isfinite(trial["score"])
               for trial in detail["trials"])
    candidates = []
    for trial in detail["trials"]:
        params = trial["metrics"]["params"]
        assert set(params) == expected_keys
        candidates.append(tuple(sorted(params.items())))
        assert trial["metrics"]["metric"] == preview2["metric"]
        assert trial["metrics"]["plugin"] == plugin2_id
        assert len(trial["metrics"]["spec_sha256"]) == 64
        assert trial["metrics"]["plugin_version"] == preview2["plugin"]["version"]
        artifact = rt.state / trial["artifact"]
        assert (artifact / "manifest.json").is_file()
    assert len(set(candidates)) == 2
    if layer == "L2":
        assert {dict(c)["lookback"] for c in candidates} == {3, 5}
    elif layer == "L3":
        assert {dict(c)["offset"] for c in candidates} == {0.0, 0.01}
        for trial in detail["trials"]:
            artifact = rt.state / trial["artifact"]
            expected = _independent_neg_mse(artifact, plugin2_id)
            assert abs(trial["score"] - expected) <= 1e-12
            metrics = {
                row["metric"]: row["value"]
                for row in read_rows(artifact, "metric")
                if row["metric"] == "mean_rank_ic"
            }
            assert metrics.get("mean_rank_ic") is None
            detail_metric = trial["metrics"]["metric_detail"]
            assert detail_metric["kind"] == "neg_mse"
            assert detail_metric["fold"] == "search" and detail_metric["n_obs"] > 0
    else:
        assert {dict(c)["count"] for c in candidates} == {1, 2}

    for path, content in original_sources.items():
        assert path.read_bytes() == content

    # Same run restart: registered plugin remains in catalog and can run a job.
    app2 = open_app(workspace)
    rt2 = app2.state.studio
    if not hasattr(rt2, "hypotheses"):
        rt2.hypotheses = Hypotheses(rt2)
    assert rt2.options["run_id"] == rt.options["run_id"]
    assert plugin2_id in [item["id"] for item in rt2.options["catalog"][layer]]
    listing2 = rt2.hypotheses.listing(layer)
    assert [item["plugin"]["id"] for item in listing2["plugins"]] == [plugin2_id]
    assert rt2.jobs.detail(job_id)["state"] == "completed"
    restart_cfg = job_config(preview2, candidates=1, budget=1)
    started = rt2.registry.dispatch(rt2, "jobs", "start", restart_cfg, "after-restart", "browser-a")
    assert started["ok"] is True
    restarted = run_job(rt2, started["run_id"])
    assert restarted["state"] == "completed" and restarted["completed"] == 1
    assert math.isfinite(restarted["trials"][0]["score"])
    assert restarted["trials"][0]["metrics"]["plugin"] == plugin2_id
