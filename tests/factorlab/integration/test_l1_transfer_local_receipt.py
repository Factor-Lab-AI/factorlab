"""Legacy transfers use the locally audited conversion receipt."""
from test_l1_inference import channel as channel
from test_l1_inference import original as original
from test_l1_inference import workspace as workspace
from test_l1_legacy_yfinance_transfer import _direct, _legacy


def test_legacy_transfer_uses_local_preview_receipt(channel, monkeypatch):
    _, client, _, _, calls = channel
    info, _, saved = _legacy(client, monkeypatch)
    scope = {"run_id": info["run_id"], "revision": info["revision"]}
    legacy_pin = saved["source_id"]
    preview = _direct(client, "preview_transfer_source", scope | {"pin": legacy_pin}, "preview")
    draft = preview.json()["preview"]
    payload = scope | {
        "draft_id": draft["draft_id"],
        "pin": draft["pin"],
        "legacy_pin": legacy_pin,
    }
    response = _direct(client, "transfer_source", payload, "transfer")

    assert response.status_code == 200, response.text
    assert response.json()["collector"]["pin"] == draft["pin"]
    assert not calls.exists()


def test_reviewed_legacy_script_publishes_core_snapshot_with_offline_market(channel, monkeypatch):
    from datetime import date, timedelta

    from factorlab.production.collectors import collect_source, runner
    from factorlab.production.collectors.output import validate
    from test_l1_legacy_yfinance_transfer import SESSIONS, _install_fake_market, _load_script

    app, client, _, _, _ = channel
    info, _, saved = _legacy(client, monkeypatch, SESSIONS)
    scope = {"run_id": info["run_id"], "revision": info["revision"]}
    legacy_pin = saved["source_id"]
    preview = _direct(client, "preview_transfer_source", scope | {"pin": legacy_pin}, "preview")
    draft = preview.json()["preview"]
    payload = scope | {key: draft[key] for key in ("draft_id", "pin", "legacy_pin")}
    assert _direct(client, "transfer_source", payload, "transfer").status_code == 200
    today = date(2026, 1, 24)
    dates = [date(2026, 1, 1) + timedelta(days=offset) for offset in range(23)]
    trading = [day for day in dates if day.weekday() < 5]
    sample = (100.0, 110.0, 99.0, 105.0, 1000, 0.0, 0.0)
    _install_fake_market(monkeypatch, trading, dict.fromkeys(trading, sample))

    def execute_offline(_context, reviewed):
        assert reviewed["script"] == draft["script"]
        script = _load_script(reviewed["script"], "reviewed_legacy")
        script._today_new_york = lambda: today
        rows = script.collect()
        validate(reviewed["spec"], rows)
        return rows

    monkeypatch.setattr(runner, "execute", execute_offline)
    collector = collect_source(app.state.studio.project.root, draft["pin"], run_id=info["run_id"])
    assert collector["status"] == "collected"
    rows = client.get(f"/api/studio/collectors/{draft['pin']}/rows").json()["rows"]
    assert [row["date"] for row in rows] == [day.isoformat() for day in trading[-10:]]
