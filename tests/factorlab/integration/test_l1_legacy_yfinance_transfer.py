"""Legacy yfinance definitions stay read-only until an explicit two-step legacy v1 transfer."""
from __future__ import annotations

import hashlib
import sys
import types
from datetime import date

import pytest
from test_l1_authoring import boot, post, save

from test_l1_inference import channel as channel
from test_l1_inference import original as original
from test_l1_inference import workspace as workspace

from factorlab.six.authoring import ledger

EXTERNAL = "我想创建一个新的数据源，用yfinance的接口拉取QQQ近10天的日K线记录"
SESSIONS = "我想创建一个新的数据源，用yfinance的接口拉取QQQ最近10个交易日的日线"


def _direct(c, action, payload, key):
    res = c.post(
        "/api/studio/production",
        json={"command_id": key, "action": action, "payload": payload},
    )
    assert "PRIVATE_SENTINEL" not in res.text
    return res


def _fingerprint(root):
    return sorted(
        (p.relative_to(root).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest())
        for p in root.rglob("*")
        if p.is_file() and p.relative_to(root).parts[:2] != ("artifacts", "logs")
    )


def _legacy(c, monkeypatch, message=EXTERNAL):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    info = boot(c)
    payload = dict(
        run_id=info["run_id"],
        revision=info["revision"],
        mode="new",
        release="",
        source="auto",
        message=message,
        files=[],
        prior="",
        model=dict(
            mode="local",
            provider="LOCAL_RECIPE",
            model="local-fast",
            effort="medium",
            revision=info["local"]["revision"],
        ),
        confirm_calls=False,
    )
    request = post(c, "generate", payload, "legacy-yf-" + ("s" if message == SESSIONS else "c"))
    assert request["status"] == "source_ready"
    draft = request["preview"]
    answer = post(c, "save_source", save(info, draft), "legacy-keep-" + ("s" if message == SESSIONS else "c"))
    return boot(c), draft, answer


def test_legacy_source_reads_stay_unmodified_and_only_explicit_transfer_binds_a_collector(
    channel, monkeypatch
):
    app, c, body, output, calls = channel
    info, draft, answer = _legacy(c, monkeypatch)
    root = app.state.studio.project.root
    source_id = answer["source_id"]
    assert source_id == draft["source_id"]
    before = _fingerprint(root)
    detail = c.get(f"/api/studio/production/sources/{source_id}")
    assert detail.status_code == 200 and detail.json()["script"] == draft["script"]
    assert detail.json().get("collector", "missing") is None
    assert c.get("/api/studio/collectors").json() == {"collectors": []}
    assert not (root / "production" / "collectors").exists()
    assert _fingerprint(root) == before

    res = _direct(
        c,
        "preview_transfer_source",
        {"run_id": info["run_id"], "revision": info["revision"], "pin": source_id},
        "legacy-preview",
    )
    assert res.status_code == 200, res.text
    preview = res.json().get("preview")
    assert list(preview) == [
        "kind", "draft_id", "revision", "legacy_pin", "pin", "spec",
        "script", "script_sha256", "script_path", "command",
    ]
    assert preview["kind"] == "collector" and preview["legacy_pin"] == source_id
    assert preview["revision"] == info["revision"]
    assert preview["spec"]["provider"] == "yfinance" and preview["spec"]["expected_rows"] is None
    assert [col["name"] for col in preview["spec"]["columns"]] == [
        "date", "open", "high", "low", "close", "volume", "dividends", "stock_splits"
    ]
    assert preview["spec"]["dependencies"] == ["exchange-calendars==4.13.4", "yfinance==0.2.40"]
    assert len(preview["pin"]) == 64 and preview["pin"] == preview["pin"].lower()
    assert preview["script_path"] == f"production/collectors/{preview['pin']}/collect.py"
    assert len(preview["draft_id"]) == 64 and "digest" not in preview
    assert len(preview["script_sha256"]) == 64 and preview["script_sha256"] == preview["script_sha256"].lower()
    assert "def collect():" in preview["script"] and "QQQ" in preview["script"]
    assert not (root / "production" / "collectors").exists()
    assert not list(root.rglob("collect.py"))
    assert c.get("/api/studio/collectors").json() == {"collectors": []}

    confirm = dict(
        run_id=info["run_id"],
        revision=preview["revision"],
        draft_id=preview["draft_id"],
        pin=preview["pin"],
        legacy_pin=source_id,
    )
    for bad in (
        {"legacy_pin": "0" * 64},
        {"pin": "0" * 64},
        {"draft_id": "0" * 64},
        {"confirm": True},
    ):
        assert 400 <= _direct(c, "transfer_source", confirm | bad, "bad-transfer").status_code < 500
    done = _direct(c, "transfer_source", confirm, "legacy-transfer")
    assert done.status_code == 200, done.text
    doc = done.json()
    collector = doc["collector"]
    assert doc == {
        "ok": True,
        "status": "collector_saved",
        "answer": "COLLECTOR_SAVED",
        "legacy_pin": source_id,
        "collector": {
            "pin": preview["pin"],
            "spec": preview["spec"],
            "script_sha256": preview["script_sha256"],
            "script_path": preview["script_path"],
            "collected": False,
            "status": "saved",
            "last_attempt": None,
            "latest": None,
            "command": preview["command"],
        },
    }
    assert "script" not in collector
    assert _direct(c, "transfer_source", confirm, "legacy-transfer").json() == doc
    stale = _direct(c, "transfer_source", confirm, "legacy-transfer-stale")
    assert stale.json()["code"] == "STALE_REVISION"
    revision = boot(c)["revision"]
    fresh = _direct(c, "preview_transfer_source",
                    {"run_id": info["run_id"], "revision": revision, "pin": source_id},
                    "legacy-preview-fresh").json()["preview"]
    refreshed = confirm | {"revision": revision, "draft_id": fresh["draft_id"]}
    assert _direct(c, "transfer_source", refreshed, "legacy-transfer-retry").json() == doc
    assert boot(c)["revision"] == revision
    script = root / "production" / "collectors" / preview["pin"] / "collect.py"
    assert script.read_text() == preview["script"]

    with app.state.studio.registry._db() as db:
        assert ledger.transfer_of(db, source_id) == preview["pin"]
    legacy = c.get(f"/api/studio/production/sources/{source_id}").json()
    assert legacy["script"] == draft["script"] and legacy["source_id"] == source_id
    assert legacy["spec"] == draft["spec"]
    assert legacy["collector"] == collector
    after = _fingerprint(root)
    assert c.get(f"/api/studio/production/sources/{source_id}").json() == legacy
    assert c.get("/api/studio/collectors").json()["collectors"][0] == collector
    assert _fingerprint(root) == after
    listing = boot(c)["sources"]
    assert [item["source_id"] for item in listing] == [source_id]


def test_transfer_rejects_stale_revision_unknown_source_and_wrong_run(channel, monkeypatch):
    app, c, body, output, calls = channel
    info, draft, answer = _legacy(c, monkeypatch)
    source_id = answer["source_id"]
    missing = _direct(
        c,
        "preview_transfer_source",
        {"run_id": info["run_id"], "revision": info["revision"], "pin": "0" * 64},
        "missing-preview",
    )
    assert missing.status_code == 409
    assert missing.json()["code"] == "PRODUCTION_SCOPE"
    assert missing.json()["message"] == "当前运行已变化，请刷新后重试。"
    wrong_run = _direct(
        c,
        "preview_transfer_source",
        {"run_id": "run-other", "revision": info["revision"], "pin": source_id},
        "wrong-run-preview",
    )
    assert wrong_run.status_code == 409
    assert wrong_run.json() == {
        "code": "PRODUCTION_SCOPE",
        "message": "当前运行已变化，请刷新后重试。",
    }
    preview = _direct(
        c,
        "preview_transfer_source",
        {"run_id": info["run_id"], "revision": info["revision"], "pin": source_id},
        "preview-b",
    ).json().get("preview")
    assert preview is not None and isinstance(preview, dict)
    confirm = dict(
        run_id=info["run_id"],
        revision=preview["revision"],
        draft_id=preview["draft_id"],
        pin=preview["pin"],
        legacy_pin=source_id,
    )
    stale = _direct(c, "transfer_source", confirm | {"revision": preview["revision"] + 1},
                    "stale-transfer")
    assert stale.status_code == 409
    assert stale.json() == {
        "code": "STALE_REVISION",
        "message": "草稿修订已过期，请重新生成。",
    }
    illegal = _direct(
        c,
        "transfer_source",
        confirm | {"draft_id": "0" * 64},
        "illegal-transfer",
    )
    assert illegal.status_code == 422
    assert illegal.json() == {
        "code": "PRODUCTION_INVALID_DRAFT",
        "message": "草稿不可保存。",
    }
    assert not list(app.state.studio.project.root.rglob("collect.py"))
    assert not (app.state.studio.project.root / "production" / "collectors").exists()


def _install_fake_market(monkeypatch, sessions, rows):
    class _Series:
        def __init__(self, values):
            self._values = list(values)

        def tolist(self):
            return list(self._values)

    class _Index:
        def __init__(self, labels):
            self._labels = labels

        def __iter__(self):
            return iter(self._labels)

    class _Frame:
        def __init__(self, labels, columns):
            self.index = _Index(labels)
            self.columns = list(columns)
            self._data = columns

        def __getitem__(self, name):
            return _Series(self._data[name])

        def __len__(self):
            return len(self.index._labels)

    class _Ticker:
        def __init__(self, symbol):
            assert symbol == "QQQ"

        def history(self, start, end, interval, auto_adjust, actions, timeout):
            labels = []
            columns = {name: [] for name in (
                "Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits"
            )}
            for when, row in rows.items():
                if start <= when.isoformat() < end:
                    labels.append(when)
                    for position, name in enumerate(columns):
                        columns[name].append(row[position])
            return _Frame(labels, columns)

    class _Calendar:
        def sessions_in_range(self, start, end):
            return [when for when in sessions if start <= when.isoformat() <= end]

    yf = types.ModuleType("yfinance")
    yf.Ticker = _Ticker
    xcals = types.ModuleType("exchange_calendars")
    xcals.get_calendar = lambda name: _Calendar()
    monkeypatch.setitem(sys.modules, "yfinance", yf)
    monkeypatch.setitem(sys.modules, "exchange_calendars", xcals)


def _load_script(script: str, name: str):
    module = types.ModuleType(name)
    exec(compile(script, f"<{name}>", "exec"), module.__dict__)
    return module


@pytest.mark.parametrize(
    ("message", "unit", "days", "expected"),
    [
        (EXTERNAL, "calendar", 3, ["2026-01-13"]),
        (SESSIONS, "sessions", 2, ["2026-01-12", "2026-01-13"]),
    ],
)
def test_generated_collector_keeps_calendar_and_session_semantics_offline(
    channel, monkeypatch, message, unit, days, expected
):
    app, c, body, output, calls = channel
    info, draft, answer = _legacy(c, monkeypatch, message)
    source_id = answer["source_id"]
    assert draft["spec"]["unit"] == unit
    preview = _direct(
        c,
        "preview_transfer_source",
        {"run_id": info["run_id"], "revision": info["revision"], "pin": source_id},
        f"preview-{unit}",
    ).json().get("preview")
    assert preview is not None and isinstance(preview, dict)
    script = preview["script"]
    assert f'UNIT = "{unit}"' in script
    assert "DAYS = 10" in script
    script = script.replace("DAYS = 10", f"DAYS = {days}")
    module = _load_script(script, f"legacy_{unit}")
    module._today_new_york = lambda: date(2026, 1, 16)
    sessions = [date(2026, 1, d) for d in range(2, 15) if d != 14]
    good = (100.0, 110.0, 99.0, 105.0, 1000, 0.0, 0.0)
    rows = {date(2026, 1, d): good for d in (7, 8, 9, 12, 13)}
    rows[date(2026, 1, 13)] = good
    rows[date(2026, 1, 14)] = (0.0, 0.0, 0.0, 0.0, 1000, 0.0, 0.0)
    rows[date(2026, 1, 15)] = (100.0, 110.0, 99.0, 105.0, 1000, 0.0, 0.2)
    _install_fake_market(monkeypatch, sessions, rows)
    result = module.collect()
    assert [row["date"] for row in result] == expected
    assert all(row["volume"] == 1000 for row in result)
    assert all(isinstance(row["open"], float) for row in result)
    assert set(result[0]) == {
        "date", "open", "high", "low", "close", "volume", "dividends", "stock_splits"
    }


def test_sessions_selects_last_valid_distinct_trading_days(monkeypatch):
    from factorlab.six.authoring.legacy import preview_for

    spec = dict(
        provider="yfinance",
        symbol="QQQ",
        interval="1d",
        days=2,
        unit="sessions")
    script = preview_for(spec)["script"]
    module = _load_script(script, "legacy_valid_sessions")
    module._today_new_york = lambda: date(2026, 1, 16)
    sessions = [date(2026, 1, day) for day in (12, 13, 14, 15)]
    good = (100.0, 110.0, 99.0, 105.0, 1000, 0.0, 0.0)
    bad = (0.0, *good[1:])
    _install_fake_market(monkeypatch, sessions, dict(zip(sessions, (good, good, bad, good))))
    try:
        dates = [row["date"] for row in module.collect()]
    except ValueError as exc:
        dates = str(exc)

    assert dates == ["2026-01-13", "2026-01-15"]


def test_converted_legacy_defers_imports_until_collect():
    import ast
    from factorlab.six.authoring.legacy import preview_for

    spec = dict(provider="yfinance", symbol="QQQ", interval="1d", days=10, unit="sessions")
    tree = ast.parse(preview_for(spec)["script"])
    assert not any(isinstance(node, (ast.Import, ast.ImportFrom)) for node in tree.body)
