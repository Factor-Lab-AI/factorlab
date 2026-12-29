"""Create standalone sources from a description. No test connects to a market."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_l1_authoring import boot, post, request, save, version_root
from test_l1_inference import channel as channel
from test_project_studio import client, open_app
from test_project_studio import original as original
from test_project_studio import workspace as workspace

from factorlab.project import load_project

DATA = "创建 SYN 市场 3 只虚构证券、10 个交易日日K线的合成数据源"
EXTERNAL = "我想创建一个新的数据源，用yfinance的接口拉取QQQ近10天的日K线记录"


def blank(info, message=EXTERNAL, **overrides):
    return request(info, source="auto", release="", message=message, **overrides)


def test_independent_data_has_no_stale_benchmark_or_window_dependency(workspace):
    root = workspace[0]
    current = (root / "artifacts/current.json").read_bytes()
    app = open_app(workspace)
    with client(app) as c:
        m = boot(c)
        response = post(c, "generate", blank(m, DATA))
        assert response["status"] == "ready"
        preview = response["preview"]
        assert (preview["rows"], preview["days"], preview["symbols"]) == (30, 10, 3)
        assert preview["parent"] == "" and preview["previous"] is None
        assert "def build(" in preview["script"] and preview["sample"]
        assert "independent" in preview["checks"] and "window" not in preview["checks"]
        assert "RESEARCH_WINDOW_UNMET" in preview["warnings"]
        assert not boot(c)["releases"]
        post(c, "save", save(m, preview) | {"confirm": False}, code="INVALID_COMMAND")
        saved = post(c, "save", save(m, preview), "save-synthetic")
        assert post(c, "save", save(m, preview), "save-synthetic") == saved
        item = saved["release"]
        assert item["name"] == "synthetic_daily" and item["parent"] == ""
        assert boot(c)["current"] == m["current"]
        pinned = version_root(app, item["release_sha256"]) / "project"
        result = load_project(pinned).source()
        assert len(result.bars) == 30 and result.domain["market"] == "SYN"
        assert "A" not in {row["sid"] for row in result.bars}
        assert (root / "artifacts/current.json").read_bytes() == current
    with client(open_app(workspace)) as c:
        detail = c.get("/api/studio/production/" + item["release_sha256"]).json()
        assert detail["warnings"] == preview["warnings"]
        assert boot(c)["current"] == m["current"]


def test_description_only_yfinance_is_a_definition_not_prices(workspace):
    app = open_app(workspace)
    with client(app) as c:
        m = boot(c)
        payload = blank(m)
        result = post(c, "generate", payload, "new-yf")
        assert post(c, "generate", payload, "new-yf") == result
        assert result["status"] == "source_ready"
        plan = result["preview"]
        assert plan["spec"] == dict(provider="yfinance", symbol="QQQ", days=10, unit="calendar", interval="1d")
        assert plan["collected"] is False and "rows" not in plan and "sample" not in plan
        assert "yfinance" in plan["script"] and "QQQ" in plan["script"]
        assert not boot(c)["sources"]
        data = save(m, plan)
        for bad in ({"confirm": False}, {"confirm": 1}, {"script": "unsafe"}):
            post(c, "save_source", data | bad, code="INVALID_COMMAND")
        post(c, "save_source", data | {"digest": "0"*64}, code="PRODUCTION_INVALID_DRAFT")
        post(c, "save", data, code="PRODUCTION_INVALID_DRAFT")
        answer = post(c, "save_source", data, "register")
        assert post(c, "save_source", data, "register") == answer
        assert answer["source_id"] == plan["source_id"] and answer["revision"] == 1
        post(c, "save_source", data, code="STALE_REVISION")
        assert boot(c)["releases"] == []
        assert not list(app.state.studio.production.folder.glob("versions/*"))
        with app.state.studio.registry._db() as db:
            log = db.execute("SELECT response FROM journal WHERE resource='production'").fetchall()
            assert all("import yfinance" not in row[0] and EXTERNAL not in row[0] for row in log)
    with client(open_app(workspace)) as c:
        now = boot(c)
        assert now["current"] == m["current"] and now["revision"] == 1
        assert [s["source_id"] for s in now["sources"]] == [plan["source_id"]]
        resource = "/api/studio/production/sources/"
        stored = c.get(resource + plan["source_id"]).json()
        assert stored["script"] == plan["script"] and stored["spec"] == plan["spec"]
        assert not stored["collected"]
        assert c.get(resource + "bad").status_code >= 400
        assert c.get(resource + "0"*64).status_code >= 400
        assert c.get(resource + plan["source_id"] + "?extra=1").status_code >= 400
        # New price releases still use the shared revision after a source was saved.
        item = post(c, "generate", request(now))["preview"]
        assert post(c, "save", save(now, item))["revision"] == 2
        assert boot(c)["current"] == item["release_sha256"]


def test_other_session_and_cancel_cannot_publish_source(workspace):
    app = open_app(workspace)
    with client(app) as c, client(app) as other:
        m = boot(c)
        p = blank(m, "用 yfinance 获取 QQQ 最近 10 个交易日的日线")
        plan = post(c, "generate", p, "cancel-me")["preview"]
        assert plan["spec"]["unit"] == "sessions"
        post(other, "save_source", save(m, plan), code="PRODUCTION_INVALID_DRAFT")
        post(c, "cancel", {"run_id": m["run_id"], "target": "cancel-me"})
        post(c, "save_source", save(m, plan), code="PRODUCTION_INVALID_DRAFT")
        assert post(c, "generate", p, "cancel-me")["status"] == "cancelled"
        assert not boot(c)["sources"]
        plan = post(c, "generate", p)["preview"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(post, c, "save_source", save(m, plan), "same-key") for _ in range(2)]
        assert jobs[0].result() == jobs[1].result()
        assert len(boot(c)["sources"]) == 1


def test_blank_source_requires_an_unambiguous_request(workspace):
    with client(open_app(workspace)) as c:
        info = boot(c)
        for message in ("给我弄一份最近的数据", "同时使用本地 CSV 和合成行情", "用 yfinance 获取日线",
                        "yfinance QQQ 10 天分时线", "yfinance QQQ 和 AAPL 最近10天日线",
                        "用 yfinance 生成合成行情 QQQ 10天", "给 QQQ 下载真实日线", "从别的项目读行情"):
            reply = post(c, "generate", blank(info, message))
            assert reply["status"] == "clarify" and reply["answer"].strip()
            assert "preview" not in reply
        for changes in ({"mode": "edit"}, {"files": [{"name": "x", "content": "evil"}]}):
            post(c, "generate", blank(info) | changes, code="PRODUCTION_INPUT_INVALID")
        post(c, "generate", blank(info) | {"release": "0"*64}, code="PRODUCTION_SCOPE")
        assert not boot(c)["releases"] and not boot(c)["sources"]


def test_new_source_never_allows_raw_provider_code_or_invented_symbols(channel, monkeypatch):
    _, c, payload, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    p = payload | {"source": "auto", "message": EXTERNAL, "release": ""}
    spec = dict(provider="yfinance", symbol="QQQ", days=10, interval="1d", unit="calendar")
    for obj in ({"recipe": {"days": 10}}, {"source": spec | {"symbol": "SPY"}},
                {"source": spec | {"script": "PRIVATE_SENTINEL"}}, {"source": spec | {"days": True}},
                {"source": spec | {"provider": "fake"}}, {"source": spec | {"unit": "sessions"}},
                {"source": spec | {"days": 11}}, {"source": spec | {"url": "https://invalid"}}):
        output.write_text(json.dumps(obj))
        post(c, "generate", p, code="CHANNEL_OUTPUT_SCHEMA_INVALID")
    output.write_text(json.dumps({"source": spec}))
    assert post(c, "generate", p)["preview"]["spec"] == spec
    sent = json.loads(calls.read_text().splitlines()[-1])[1]
    assert sent["fields"] == sent["counts"] == {} and sent["previous"] == {}
    assert sent["skill"]["name"] == "factorlab-data"
    assert boot(c)["releases"] == boot(c)["sources"] == []


def test_edit_and_copy_of_an_independent_source_remain_independent(workspace):
    with client(open_app(workspace)) as c:
        info = boot(c)
        original_pin = info["current"]
        preview = post(c, "generate", blank(info, DATA))["preview"]
        release = post(c, "save", save(info, preview))["release"]
        for mode, days in (("edit", 15), ("new", 20)):
            info = boot(c)
            pin = release["release_sha256"]
            p = request(info, source="current", mode=mode, release=pin, message="追加 5 个交易日")
            draft = post(c, "generate", p)["preview"]
            assert draft["parent"] == pin and draft["days"] == days and draft["symbols"] == 3
            assert draft["independent"] and "independent" in draft["checks"]
            assert "RESEARCH_WINDOW_UNMET" in draft["warnings"]
            release = post(c, "save", save(info, draft))["release"]
            assert release["independent"] is True
            assert boot(c)["current"] == original_pin
            assert c.get("/api/studio/production/" + pin).json()["days"] == days - 5
    with client(open_app(workspace)) as c:
        assert c.get("/api/studio/production/" + release["release_sha256"]).json()["days"] == 20
        assert boot(c)["current"] == original_pin


def test_auto_keeps_dates_delays_and_follows_only_synthetic_edits(workspace):
    with client(open_app(workspace)) as c:
        info = boot(c)
        prompt = "从 2025-07-01 开始，合成 2 只虚构证券 10 个交易日的日线，收盘后 7 分钟可知"
        first = post(c, "generate", blank(info, prompt))["preview"]
        assert first["rows"] == 20
        assert first["sample"][0]["bar_end"].startswith("2025-07-01")
        assert "16:07" in first["sample"][0]["available_at"]
        second = post(c, "generate", blank(info, "追加 5 个交易日", prior=first["draft_id"]))["preview"]
        assert second["days"] == 15 and second["symbols"] == 2
        third = post(c, "generate", blank(info, "改为 12 个交易日", prior=second["draft_id"]))["preview"]
        assert third["rows"] == 24 and "16:07" in third["sample"][0]["available_at"]
        reply = post(c, "generate", blank(info, "拉取真实行情 10 天", prior=third["draft_id"]))
        assert reply["status"] == "clarify" and "preview" not in reply
        assert not boot(c)["releases"]


def test_unclear_or_unsupported_requests_never_create_invented_data(workspace):
    with client(open_app(workspace)) as c:
        info = boot(c)
        for message in (
            "不要合成，生成真实行情 3 只 10 天", "用 yfinance 获取 10 天的日线",
            "合成 1000 只虚构证券 10 天", "合成 3 只虚构证券 10000 个交易日",
            "合成 10 天日线，覆盖另一个项目", "yfinance QQQ 10 days between 2025-01-01 and 2025-03-01",
            "用 yfinance 取 QQQ 10 天，写入 /tmp/a.py", "合成从 2025-01-01 到 2025-07-01 的日线 10 天",
        ):
            reply = post(c, "generate", blank(info, message))
            assert reply["status"] == "clarify" and "preview" not in reply, message
        plan = post(c, "generate", blank(info, "Use yfinance for QQQ over the last 10 trading sessions."))["preview"]
        assert plan["spec"]["symbol"] == "QQQ" and plan["spec"]["unit"] == "sessions"
        assert not boot(c)["releases"] and not boot(c)["sources"]


def test_provider_with_an_incompatible_selection_still_checks_authorization(channel, monkeypatch):
    _, c, payload, _, calls = channel
    p = payload | {"message": EXTERNAL}
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "0")
    post(c, "generate", p, code="MODEL_CALLS_DISABLED")
    monkeypatch.delenv("FACTORLAB_ENABLE_MODEL_CALLS")
    post(c, "generate", p | {"confirm_calls": False}, code="MODEL_CONFIRMATION_REQUIRED")
    post(c, "generate", p | {"model": p["model"] | {"revision": "a"*64}}, code="CHANNEL_REVISION_STALE")
    assert post(c, "generate", p)["status"] == "clarify"
    local = request(boot(c), message=EXTERNAL)
    assert post(c, "generate", local)["status"] == "clarify"
    post(c, "generate", local | {"model": local["model"] | {"revision": "b"*64}}, code="CHANNEL_REVISION_STALE")
    assert not calls.exists()


def test_conflicting_sources_can_be_listed_in_a_safe_question(channel):
    _, c, payload, output, calls = channel
    p = payload | {"source": "auto", "release": "", "message": "生成合成行情，同时用当前行情和 CSV"}
    # Observed with the native client. Only known source names can form choices.
    text = "请确认本次来源：仅生成合成行情，还是导入已有 CSV/当前行情？若需合成，请补充天数、证券 ID 与起始日期。"
    output.write_text(json.dumps({"question": text}))
    reply = post(c, "generate", p)
    assert reply["status"] == "clarify" and "preview" not in reply
    assert "CSV" in reply["answer"] and "当前行情" in reply["answer"]
    assert not json.loads(calls.read_text())[1]["fields"]
    for unsafe in (
        "/Users/PRIVATE_SENTINEL/CSV/当前行情", "CSV/当前行情.txt", "CSV/当前行情/PRIVATE_SENTINEL",
        "CSV/当前行情 password=PRIVATE_SENTINEL", "CSV/PRIVATE_SENTINEL", "file:///CSV/当前行情",
        "CSV/当前行情 <script>", "CSV/当前行情 ../test", "CSV/当前行情 `shell`",
    ):
        output.write_text(json.dumps({"question": unsafe}))
        post(c, "generate", p, code="CHANNEL_OUTPUT_SCHEMA_INVALID")
    output.write_text('{"recipe":{"rebuild":true}}')
    post(c, "generate", p, code="CHANNEL_OUTPUT_SCHEMA_INVALID")
    assert not boot(c)["releases"] and not boot(c)["sources"]


def test_new_recipe_respects_bound_quantities_and_rejects_conflicting_actions(channel):
    _, c, payload, output, _ = channel
    p = payload | {"source": "auto", "release": "", "message": DATA}
    for recipe in ({"symbols": ["QQQ"]}, {"days": 12}, {"append_days": 9}, {"rename": {"a": "sid"}}):
        output.write_text(json.dumps({"recipe": recipe}))
        post(c, "generate", p, code="CHANNEL_OUTPUT_SCHEMA_INVALID")
    output.write_text('{"recipe":{"days":10}}')
    preview = post(c, "generate", p)["preview"]
    assert preview["days"] == 10 and preview["symbols"] == 3 and preview["rows"] == 30
    assert not boot(c)["releases"]


def test_same_definition_twice_does_not_occupy_a_second_revision(workspace):
    with client(open_app(workspace)) as c:
        info = boot(c)
        for _ in range(2):
            preview = post(c, "generate", blank(info))["preview"]
            result = post(c, "save_source", save(info, preview))
            assert result["revision"] == 1 and result["source_id"] == preview["source_id"]
            info = boot(c)
            assert len(info["sources"]) == 1
        assert post(c, "generate", blank(info, "合成从 2025-02-30 起的 2 只虚构证券"))["status"] == "clarify"
        assert post(c, "generate", blank(info, "生成合成行情"))["preview"]["days"] == 60
