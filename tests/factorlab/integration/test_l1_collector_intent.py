"""Explicit collection intent is provider-agnostic; existing synthetic, CSV and yfinance flows stay intact."""
from __future__ import annotations

import json

from test_l1_inference import channel as channel, original as original, workspace as workspace

SPEC = dict(
    version=1,
    title="样本",
    provider="Fixture",
    description="两条离线记录",
    dependencies=[],
    table="quotes",
    keys=["day"],
    time_column="day",
    expected_rows=2,
    columns=[dict(name="day", type="TEXT"), dict(name="value", type="REAL")],
)
CODE = 'def collect():\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\n'
COLLECTOR = json.dumps({"kind": "collector", "spec": SPEC, "code": CODE})


def _post(c, action, payload, key):
    res = c.post(
        "/api/studio/production",
        json={"command_id": key, "action": action, "payload": payload},
    )
    assert "PRIVATE_SENTINEL" not in res.text
    return res


def _last(calls) -> dict:
    return json.loads(calls.read_text().splitlines()[-1])[1]


def _collector_messages():
    return [
        "用 BlueFeed 的 CSV 接口写一个采集脚本并新建数据源",
        "新建来源并采集 Fixture 提供的行情数据",
        "Create a collection script for BlueFeed CSV and add it as a new source",
        "Add a new data source that fetches from the ExampleFeed API using a collection script",
    ]


def test_explicit_collection_requests_are_provider_agnostic_collector_plans(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    providers = ("BlueFeed", "Fixture", "BlueFeed", "ExampleFeed")
    for index, (message, provider) in enumerate(zip(_collector_messages(), providers, strict=True)):
        output.write_text(json.dumps(dict(kind="collector", spec=SPEC | {"provider": provider}, code=CODE)))
        res = _post(
            c,
            "generate",
            body | dict(source="auto", release="", message=message),
            f"intent-collector-{index}",
        )
        assert res.status_code == 200, res.text
        doc = res.json()
        assert doc["status"] == "collector_ready", (message, doc)
        assert doc["answer"] == "COLLECTOR_READY"
        assert doc["preview"]["kind"] == "collector"
        sent = _last(calls)
        assert sent["message"] == message
        assert sent["skill"]["name"] == "factorlab-data"
        assert "def collect" in sent["skill"]["collector"]
        assert "fields" not in sent["skill"]


def test_local_offline_mode_cannot_fabricate_a_collector_and_asks_for_a_model(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    info = c.get("/api/studio/production").json()
    local = info["local"]
    payload = body | dict(
        source="auto",
        release="",
        message="用 BlueFeed 的 CSV 接口写一个采集脚本并新建数据源",
        model=dict(
            mode="local",
            provider=local["provider"],
            model="local-fast",
            effort="medium",
            revision=local["revision"],
        ),
        confirm_calls=False,
    )
    doc = _post(c, "generate", payload, "intent-local").json()
    assert doc["status"] == "clarify"
    assert "模型" in doc["answer"] or "model" in doc["answer"].lower()
    assert not calls.exists()
    listed = c.get("/api/studio/collectors").json()
    assert isinstance(listed, dict) and listed.get("collectors") == []


def test_synthetic_yfinance_and_research_csv_flows_keep_their_existing_references(
    channel, monkeypatch, workspace
):
    from test_l1_authoring import as_files

    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text(json.dumps({"kind": "collector", "spec": SPEC, "code": CODE}))
    local = c.get("/api/studio/production").json()["local"]
    local_model = dict(
        mode="local",
        provider=local["provider"],
        model="local-fast",
        effort="medium",
        revision=local["revision"],
    )
    # Synthetic requests still produce a synthetic preview, never a collector.
    synthetic = _post(
        c,
        "generate",
        body | dict(
            source="auto",
            release="",
            message="创建 SYN 市场 3 只虚构证券、10 个交易日日K线的合成数据源",
            model=local_model,
            confirm_calls=False,
        ),
        "intent-synthetic",
    ).json()
    assert synthetic["status"] == "ready"
    assert synthetic["preview"]["rows"] == 30
    # The exact yfinance definition path keeps returning source_ready.
    yfinance = _post(
        c,
        "generate",
        body | dict(
            source="auto",
            release="",
            message="我想创建一个新的数据源，用yfinance的接口拉取QQQ近10天的日K线记录",
            model=local_model,
            confirm_calls=False,
        ),
        "intent-yfinance",
    ).json()
    assert yfinance["status"] == "source_ready"
    assert yfinance["preview"]["spec"] == dict(
        provider="yfinance", symbol="QQQ", days=10, unit="calendar", interval="1d"
    )
    # Research CSV flow is an explicit CSV source, not a collector flow.
    output.write_text('{"recipe":{"rebuild":true}}')
    files = as_files(workspace[0])
    csv = _post(
        c,
        "generate",
        body | dict(source="csv", files=files, message="导入 CSV 行情"),
        "intent-csv",
    ).json()
    assert csv["status"] == "ready"
    sent = _last(calls)
    assert "execution_open" in sent["skill"]["fields"]
    assert "collector" not in sent["skill"]


def test_unclear_requests_still_clarify_and_collector_is_rejected_outside_its_context(
    channel, monkeypatch
):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"question":"请说明要采集的数据源和字段。"}')
    for index, message in enumerate(
        ["给我弄一份最近的数据", "同时使用本地 CSV 和合成行情", "用 yfinance 获取日线", "给 QQQ 下载真实日线"]
    ):
        doc = _post(
            c,
            "generate",
            body | dict(source="auto", release="", message=message),
            f"intent-unclear-{index}",
        ).json()
        assert doc["status"] == "clarify", (message, doc)
    # A collector object is not accepted for an ordinary synthetic edit request.
    output.write_text(COLLECTOR)
    res = _post(
        c,
        "generate",
        body | dict(mode="edit", source="current", message="收盘后 3 分钟才可知"),
        "intent-forbidden-collector",
    )
    assert res.status_code == 422
    assert res.json()["code"] == "CHANNEL_OUTPUT_SCHEMA_INVALID"
    # A model-supplied wrong source replacement is rejected for a collector intent.
    output.write_text(json.dumps({"source": dict(provider="yfinance", symbol="QQQ", days=10, unit="calendar", interval="1d")}))
    res = _post(
        c,
        "generate",
        body | dict(source="auto", release="", message="新建来源并采集 Fixture 提供的行情数据"),
        "intent-wrong-source",
    )
    assert res.status_code == 422
    assert res.json()["code"] == "CHANNEL_OUTPUT_SCHEMA_INVALID"
# New Red cycle v2: reroutes collector intent while preserving the legacy yfinance exact-match path.




def test_collector_flow_accepts_a_model_question_but_not_an_empty_plan(channel, monkeypatch):
    _, c, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"question":"请说明要采集的字段与频率。"}')
    doc = _post(
        c,
        "generate",
        body | dict(source="auto", release="", message="新建来源并采集 Fixture 提供的行情数据"),
        "intent-collector-question",
    ).json()
    assert doc.get("status") == "clarify"
    assert doc.get("answer") == "请说明要采集的字段与频率。"



def test_explicit_collector_provider_cannot_be_replaced(channel, monkeypatch):
    _, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text(COLLECTOR)
    response = _post(
        client,
        "generate",
        body | dict(source="auto", release="", message="用 BlueFeed 的 CSV 接口写一个采集脚本并新建数据源"),
        "intent-provider-replacement",
    ).json()

    assert response.get("code") == "CHANNEL_OUTPUT_SCHEMA_INVALID", response


def test_original_compact_qqq_request_resolves_locally(channel):
    _, client, body, _, calls = channel
    local = client.get("/api/studio/production").json()["local"]
    payload = body | dict(
        source="auto", release="", message="QQQ · yfinance · 10 个交易日",
        model=dict(mode="local", provider=local["provider"], model="local-fast",
                   effort="medium", revision=local["revision"]),
        confirm_calls=False,
    )
    result = _post(client, "generate", payload, "compact-qqq").json()
    assert result["status"] == "source_ready"
    assert result["preview"]["spec"] == dict(
        provider="yfinance", symbol="QQQ", interval="1d", days=10, unit="sessions",
    )
    assert not calls.exists()


def test_explicit_yfinance_script_still_requires_bounded_days(channel, monkeypatch):
    _, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"question":"请核对天数。"}')
    payload = body | dict(source="auto", release="")
    _post(client, "generate", payload | {"message": "用 yfinance 为 QQQ 写 366 个交易日的采集脚本"},
          "yfinance-unbounded")
    output.write_text(json.dumps(dict(kind="collector", spec=SPEC | {"provider": "yfinance"}, code=CODE)))
    response = _post(client, "generate", payload | {"message": "用 yfinance 为 QQQ 写 366 个交易日的采集脚本"},
                     "yfinance-unbounded-plan")

    assert response.json().get("code") == "CHANNEL_OUTPUT_SCHEMA_INVALID", response.text
