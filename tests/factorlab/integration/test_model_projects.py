"""Integration through project-specific plugin IDs, search keys and enum sizes."""
import json

import pytest

from factorlab.jobs import bridge
from test_project_studio import client, create, execute, job, load_project, open_app, send
from test_studio_model_roles import team


def custom_workspace(tmp_path):
    root = tmp_path / "project"
    create(root)
    names = {"drift": "wave_a", "trend_score": "curve_a", "leaders": "basket_a"}
    keys = {"lookback": "WindowDays", "ridge": "formula", "count": "approve"}
    path = root / "factorlab.toml"
    catalog = path.read_text()
    path2 = root / "configs/research.toml"
    config = path2.read_text()
    for name, custom in names.items():
        catalog = catalog.replace(f'id = "{name}"', f'id = "{custom}"')
        config = config.replace(":" + name, ":" + custom)
    for name, custom in keys.items():
        catalog = catalog.replace(f"{name} = ", f"{custom} = ")
    catalog = catalog.replace("[5, 3, 8]", str(list(range(1, 257))))
    catalog = catalog.replace("formula = ", 'biasMode = ["slow", "fast"], formula = ')
    path.write_text(catalog)
    path2.write_text(config)
    for folder in ("factors", "models", "strategies"):
        for path in (root / folder).glob("*.py"):
            content = path.read_text()
            for name, custom in (names | keys).items():
                content = content.replace(f'"{name}"', f'"{custom}"')
            path.write_text(content.replace('{"formula": 0.0}', '{"formula": 0.0, "biasMode": "slow"}'))
    execute(load_project(root))
    dist = tmp_path / "assets"
    dist.mkdir()
    (dist / "index.html").write_text("FactorLab Studio")
    return root, dist


@pytest.fixture(scope="module")
def custom(tmp_path_factory):
    return custom_workspace(tmp_path_factory.mktemp("custom"))


def test_registered_parameters_reach_current_plugin(custom, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:1234/v1")
    for key in ("FACTORLAB_HTTP_MODELS", "FACTORLAB_CHANNELS_CATALOG", "FACTORLAB_CHANNELS_FILE"):
        monkeypatch.delenv(key, raising=False)
    requests = []
    def propose(*args):
        prompt = json.loads(json.loads(args[-2])["messages"][1]["content"])
        requests.append(prompt)
        return json.dumps({"choices": [{"message": {"content": json.dumps(expected)}}]}).encode()

    monkeypatch.setattr(bridge, "_post_json", propose)
    app = open_app(custom)
    rt = app.state.studio
    with client(app) as c:
        profile = dict(provider="LOCAL", mode="compatible", name="stub", model="unit")
        pid = send(c, profile, "save", "profiles", "model")["id"]
        for layer, plugin, expected in [
            ("L2", "wave_a", {"WindowDays": 8}),
            ("L3", "curve_a", {"formula": 0.1, "biasMode": "fast"}),
            ("L4", "basket_a", {"approve": 1}),
        ]:
            cfg = job(layer, plugin, design=team(researcher=pid), confirm_calls=True)
            rid = send(c, cfg, key=layer)["run_id"]
            rt.advance()
            rt.bridge()
            rt.advance()
            row = c.get("/api/studio/jobs/" + rid).json()
            assert row["state"] == "completed"
            assert row["trials"][0]["metrics"]["params"] == expected
            assert row["model_calls"][0]["state"] == "success"
            assert set(requests[-1]["allowed_params"]) == {*expected, "note"}
        assert len(requests) == 3
        assert requests[0]["allowed_params"]["WindowDays"]["enum"] == list(range(1, 257))


def test_handoff_fields_do_not_leak_other_stage_instructions(custom, monkeypatch):
    from factorlab.six import planning

    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    app = open_app(custom)
    rt = app.state.studio
    config = job(plugin="wave_a", design=team(lead="manual", reviewer="manual"))
    fields = {"WindowDays": {"enum": [5, 8]}}
    for role, proposal, error in (
        ("lead", None, "INVALID_PARAMS"), ("lead", {"note": " "}, "INVALID_NOTE"),
        ("reviewer", {"approve": 1}, "INVALID_REVIEW"),
        ("engineer", {"note": 1}, "INVALID_NOTE"),
        ("analyst", {"note": "a"*501}, "INVALID_NOTE"),
        ("researcher", {"note": "without parameter"}, "INVALID_PARAMS"),
    ):
        binding = dict(allowed=planning.stage_fields(role, fields, config))
        with pytest.raises(ValueError, match=error):
            planning.check_reply(config, dict(role=role, binding=binding), proposal, rt.options)
    with pytest.raises(ValueError, match="HANDOFF_MISMATCH"):
        planning.stage_binding(config, dict(role="lead", profile_id="other"), {}, rt.options)
    with client(app) as c:
        rid = send(c, config, key="manual-review")["run_id"]
        rt.advance()
        rt.bridge()
        first = rt.model_detail(rt.jobs.detail(rid))
        assert first["handoff"]["context"]["role"] == "lead"
        assert first["model_calls"] == []
        assert "bridge_reason" not in first
        assert not rt.registry.granted(first)


def test_fixed_and_duplicate_candidates_follow_the_registered_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setenv("FACTORLAB_LOCAL_BASE_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.delenv("FACTORLAB_HTTP_MODELS", raising=False)
    monkeypatch.delenv("FACTORLAB_CHANNELS_FILE", raising=False)
    prompts = []
    def answer(*args):
        prompt = json.loads(json.loads(args[-2])["messages"][1]["content"])
        prompts.append(prompt)
        reply = {"WindowDays": 5} if "WindowDays" in prompt["allowed_params"] else {"note": "ready"}
        return json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]}).encode()

    monkeypatch.setattr(bridge, "_post_json", answer)
    app = open_app(custom_workspace(tmp_path))
    rt = app.state.studio
    with client(app) as c:
        p = dict(provider="LOCAL", mode="compatible", name="fixture", model="test")
        pid = send(c, p, "save", "profiles", "prof")["id"]
        design = team(limit=3, researcher=pid, analyst=pid)
        cfg = job(plugin="wave_a", design=design, confirm_calls=True)
        rid = send(c, dict(cfg, params={"plugin":"wave_a", "WindowDays":8}), key="fixed")["run_id"]
        rt.advance()
        rt.bridge()
        rt.advance()
        assert "All parameters are fixed" in prompts[0]["summary"]
        assert rt.jobs.detail(rid)["trials"][0]["metrics"]["params"] == {"WindowDays": 8}
        rid = send(c, dict(cfg, candidates=2, budget=2), key="duplicate")["run_id"]
        for _ in range(8):
            rt.advance()
            rt.bridge()
            if rt.jobs.detail(rid)["state"] == "completed":
                break
        row = rt.model_detail(rt.jobs.detail(rid))
        assert [r["role"] for r in row["model_calls"]] == ["researcher", "analyst", "researcher"]
        assert set(prompts[2]["allowed_params"]) == {"note"}
        assert all("trial" in item for item in prompts[2]["history"])
        assert row["trials"][1]["error"] == "DUPLICATE_CANDIDATE"
        assert not row["trials"][1]["artifact"]
        assert row["trials"][0]["metrics"]["params"] == row["trials"][1]["metrics"]["params"]
