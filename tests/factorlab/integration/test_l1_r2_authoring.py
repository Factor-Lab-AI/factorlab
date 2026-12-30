"""R2 authorization, model protocol, and durable publication."""
import json
import sqlite3
from contextlib import contextmanager

import pytest

from factorlab.six.authoring import sources
from test_l1_collector_intent import CODE, SPEC, _last, _post
from test_l1_inference import channel as channel, original as original, workspace as workspace
from test_l1_legacy_yfinance_transfer import _direct, _legacy
from test_l1_r1_collector_transaction import _cli_result, _scope


@pytest.mark.parametrize("message,provider", [
    ("用 BlueFeed 采集 QQQ 最近 10 个交易日的行情，生成采集脚本", "BlueFeed"),
    ("请为 BlueFeed 写采集脚本，输出日线行情", "BlueFeed"),
    ("采集 BlueFeed 的分钟线行情，写采集脚本", "BlueFeed"),
    ("请用我指定的 BlueFeed 采集 QQQ 日线行情", "BlueFeed"),
    ("用 BlueFeed 生成采集脚本，不要执行", "BlueFeed"),
    ("用 BlueFeed 生成采集脚本，不要联网，仅生成", "BlueFeed"),
    ("Write a collection script for quotes.csv; do not run it", "quotes.csv"),
    ("我不想生成采集脚本，只想了解 BlueFeed", None),
    ("请帮我解释如何用 BlueFeed 写采集脚本", None),
    ("Do not create a collection script for BlueFeed CSV", None),
    ("Explain how to write a collection script for BlueFeed CSV", None),
    ("用 BlueFeed 或 OtherFeed 写采集脚本", None),
    ("Write a collection script for BlueFeed or OtherFeed.", None),
    ("Collect QQQ prices from BlueFeed.", "BlueFeed"),
    ("Use my selected BlueFeed API to write a collection script; do not run it.", "BlueFeed"),
    ("请写采集脚本", None),
])
def test_intent(message, provider):
    request = sources.intent(message, {})
    assert (request.kind, request.fields.get("provider")) == (
        ("collector", provider) if provider else ("clarify", None)
    )


@pytest.mark.parametrize("message", [
    "用 yfinance 拉取 QQQ 最近 10 个交易日日线，生成并保存项目采集代码",
    "QQQ · yfinance · 10 个交易日",
])
def test_controlled(channel, monkeypatch, message):
    _, client, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    payload = body | dict(source="auto", release="", message=message)
    spec = dict(provider="yfinance", symbol="QQQ", days=10, unit="sessions", interval="1d")
    for index, change in enumerate([
        {"symbol": "SPY"}, {"days": 9}, {"unit": "calendar"},
        {"provider": "OtherFeed"}, {"interval": "1m"}, {"days": 10.0},
    ]):
        output.write_text(json.dumps({"source": spec | change}))
        assert _post(client, "generate", payload, f"r2-bad-{index}").json()["code"] == "CHANNEL_OUTPUT_SCHEMA_INVALID"
    output.write_text(json.dumps({"source": spec}))
    response = _post(client, "generate", payload, "r2-controlled")
    assert response.status_code == 200, response.text
    doc = response.json()
    assert doc["status"] == "collector_ready"
    assert 'SYMBOL = "QQQ"' in doc["preview"]["script"]
    sent = _last(calls)
    assert "exactly five fields" in sent["instruction"]
    assert "collector" not in sent["skill"]
    assert client.get("/api/studio/collectors").json()["collectors"] == []
    assert _direct(client, "save_collector", _scope(client) | {
        key: doc["preview"][key] for key in ("draft_id", "pin")
    }, "r2-controlled-confirm").json()["status"] == "collector_saved"


@pytest.mark.parametrize("message,provider", [
    ("用 BlueFeed 采集 QQQ 最近 10 个交易日的行情，生成采集脚本", "BlueFeed"),
    ("用 yfinance 写自定义分钟线采集脚本", "yfinance"),
])
def test_open_collector(channel, monkeypatch, message, provider):
    _, client, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    payload = body | dict(source="auto", release="", message=message)
    model = {"kind": "collector", "spec": SPEC | {"provider": "OtherFeed"}, "code": CODE}
    output.write_text(json.dumps(model))
    assert _post(client, "generate", payload, "r2-replaced").json()["code"] == "CHANNEL_OUTPUT_SCHEMA_INVALID"
    model["spec"]["provider"] = provider
    output.write_text(json.dumps(model))
    result = _post(client, "generate", payload, "r2-open").json()
    assert result["status"] == "collector_ready"
    assert result["preview"]["script"] == CODE
    assert "collector" in _last(calls)["skill"]


@pytest.mark.parametrize("table,assignment", [
    ("journal", "response='{}'"),
    ("production_collector_revisions", "revision=revision+1"),
    ("production_transfers", "pin='wrong'"),
])
@pytest.mark.parametrize("ignore", [True, False])
def test_ledger(channel, monkeypatch, table, assignment, ignore):
    app, client, body, _, _ = channel
    _, _, saved = _legacy(client, monkeypatch)
    scope = _scope(client)
    preview = _direct(client, "preview_transfer_source", scope | {"pin": saved["source_id"]},
                      "r2-preview").json()["preview"]
    payload = scope | {key: preview[key] for key in ("draft_id", "pin", "legacy_pin")}
    runtime = app.state.studio
    db_factory = runtime.production.db
    timing = "BEFORE" if ignore else "AFTER"
    operation = "SELECT RAISE(IGNORE)" if ignore else f"UPDATE {table} SET {assignment} WHERE rowid=NEW.rowid"
    tables = ("journal", "production_collector_revisions", "production_transfers")
    def rows(db):
        return [[tuple(row) for row in db.execute(f"SELECT * FROM {name}")] for name in tables]
    with db_factory() as db:
        before = rows(db)
        db.execute(f"CREATE TRIGGER r2_fault {timing} INSERT ON {table} BEGIN {operation}; END")
    failure = _direct(client, "transfer_source", payload, "r2-transfer")
    assert failure.json().get("code") == "PRODUCTION_UNAVAILABLE", failure.text
    with db_factory() as db:
        assert rows(db) == before
        db.execute("DROP TRIGGER r2_fault")
    assert client.get("/api/studio/collectors").json()["collectors"] == []
    assert not (runtime.project.root / preview["script_path"]).exists()
    assert _direct(client, "transfer_source", payload, "r2-transfer").status_code == 200


def test_busy(channel, monkeypatch):
    app, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    from test_l1_r1_collector_transaction import _collector_draft

    draft = _collector_draft(client, output, body, "r2-busy-draft", CODE)
    assert _direct(client, "save_collector", draft, "r2-busy-save").status_code == 200
    scope = _scope(client)
    runtime = app.state.studio
    db_factory = runtime.production.db

    @contextmanager
    def immediate_timeout():
        with db_factory() as db:
            db.execute("PRAGMA busy_timeout=0")
            yield db

    monkeypatch.setattr(runtime.production, "db", immediate_timeout)
    with db_factory() as writer:
        writer.execute("BEGIN IMMEDIATE")
        write = _direct(client, "cancel", scope | {"target": "r2-busy-draft"}, "r2-busy")
        writer.rollback()
        writer.execute("BEGIN EXCLUSIVE")
        read = client.get("/api/studio/production")
        cli = _cli_result(runtime.project.root, draft["pin"])
    assert (write.json()["code"], read.json()["code"], cli) == (
        "STATE_LOCKED", "STATE_LOCKED", (1, "", {"error": "COLLECTION_BUSY"})
    )



@pytest.mark.parametrize("table,sql,args", [
    ("journal", "INSERT INTO journal VALUES(NULL,?,?,?,?,?,?,?,?)",
     ("date", "production", "save", "object", "new", "checksum", "{}", "actor")),
    ("production_collector_revisions", "INSERT INTO production_collector_revisions VALUES(?,?,?)",
     (2, "transfer", "new")),
    ("production_transfers", "INSERT INTO production_transfers VALUES(?,?)", ("new", "collector")),
])
def test_ledger_memory_ignore_rolls_back_and_preserves_original(table, sql, args):
    from factorlab.six.authoring import ledger

    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE journal(seq INTEGER PRIMARY KEY, at TEXT, resource TEXT, action TEXT,
                object_id TEXT, command_id TEXT UNIQUE, request_sha TEXT, response TEXT, actor TEXT);
            CREATE TABLE changes(seq INTEGER PRIMARY KEY,resource TEXT,digest TEXT);
        """ + ledger.SCHEMA)
        ledger.register_transfer(db, "old", "original")
        ledger.record(db, "actor", "old", "checksum", "transfer_source", "original", {"ok": True})
        original = list(db.iterdump())
        db.commit()
        db.execute(f"CREATE TRIGGER ignore_write BEFORE INSERT ON {table} BEGIN SELECT RAISE(IGNORE); END")
        assert db.row_factory is sqlite3.Row
        with pytest.raises(sqlite3.DatabaseError, match="^PRODUCTION_UNAVAILABLE$"), db:
            db.execute("BEGIN IMMEDIATE")
            assert ledger.register_transfer(db, "old", "original") == "original"
            # Run unaffected writes before the relevant failure to exercise rollback of the entire unit.
            db.execute("INSERT INTO changes VALUES(NULL,'production','pending')")
            cursor = db.execute(sql, args)
            assert cursor.rowcount == 0
            if table == "journal":
                ledger.record(db, "actor", "new", "checksum", "transfer_source", "collector", {"ok": True})
            elif table == "production_collector_revisions":
                ledger.advance_collector_revision(db, "transfer", "new")
            else:
                ledger.register_transfer(db, "new", "collector")
        db.execute("DROP TRIGGER ignore_write")
        assert list(db.iterdump()) == original


@pytest.mark.parametrize("operation,code", [
    ("BEGIN IMMEDIATE", "PRODUCTION_UNAVAILABLE"),
    ("SELECT * FROM missing_private_table", "PRODUCTION_UNAVAILABLE"),
])
def test_busy_nonlock_errors_remain_redacted(channel, monkeypatch, operation, code):
    app, client, _, _, _ = channel
    scope = _scope(client)
    factory = app.state.studio.production.db

    @contextmanager
    def invalid_transaction():
        with factory() as db:
            db.execute(operation)
            yield db

    monkeypatch.setattr(app.state.studio.production, "db", invalid_transaction)
    result = _direct(client, "cancel", scope | {"target": "missing"}, "r2-nonlock")
    assert result.json()["code"] == code
    assert "missing_private_table" not in result.text


def test_controlled_bare_source_uses_wrapped_prompt_and_local_review(channel, monkeypatch):
    _, client, body, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    payload = body | dict(source="auto", release="", message="用 yfinance 为 ABC 写 12 个交易日的采集脚本")
    fields = dict(provider="yfinance", symbol="ABC", days=12, unit="sessions", interval="1d")
    output.write_text(json.dumps(fields))
    reply = _post(client, "generate", payload, "controlled-bare-preview")
    sent = _last(calls)
    response = reply.json()
    assert (
        'outer object with only the "source" key' in sent["instruction"]
        and "inner source object has exactly five fields" in sent["instruction"]
        and json.dumps({"source": fields}) in sent["instruction"]
        and reply.status_code == 200
        and response.get("status") == "collector_ready"
        and 'SYMBOL = "ABC"' in response.get("preview", {}).get("script", "")
    ), (reply.status_code, response.get("status"), sent["instruction"])
