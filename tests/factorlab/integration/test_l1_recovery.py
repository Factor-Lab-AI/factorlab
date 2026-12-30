"""Cross-request behavior not visible from single service calls."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from test_l1_authoring import as_files, boot, post, request, save, version_root
from test_l1_inference import channel as channel
from test_project_studio import client, open_app
from test_project_studio import original as original
from test_project_studio import workspace as workspace

from factorlab.io.causal import visible_bars
from factorlab.jobs import channels
from factorlab.production.authoring import from_snapshot
from factorlab.six.authoring import ledger


def test_no_close_at_signal_warning_is_not_a_change_to_market_time(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        original_preview = c.get("/api/studio/production/" + info["current"]).json()
        assert not original_preview.get("warnings")
        p = request(info, mode="edit", source="current", message="收盘后 7 分钟才可知")
        draft = post(c, "generate", p)["preview"]
        assert draft.get("warnings") == ["NO_CLOSE_AT_SIGNAL"]
        release = post(c, "save", save(info, draft))["release"]
        selected = c.get("/api/studio/production/" + release["release_sha256"]).json()
        assert selected["warnings"] == draft["warnings"]
        bars = app.state.studio.production.snapshot(release["release_sha256"]).data().bars
        assert not visible_bars(bars, "2025-01-06T16:06:59.000000Z")
        assert len(visible_bars(bars, "2025-01-06T16:07:00.000000Z")) == 4
        normal = request(boot(c), mode="edit", source="current", message="取消延迟")
        restored = post(c, "generate", normal)["preview"]
        assert not restored["warnings"]


def test_append_after_new_sample_keeps_previous_delay_and_exact_input(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        payload = request(info, message="生成 62 个交易日的合成行情")
        d1 = post(c, "generate", payload)["preview"]
        assert d1["days"] == 62
        d2 = post(c, "generate", payload | dict(prior=d1["draft_id"], message="收盘后 3 分钟才可知"))[
            "preview"
        ]
        assert d2["rows"] == 248
        d3 = post(c, "generate", payload | dict(prior=d2["draft_id"], message="追加 5 个交易日"))[
            "preview"
        ]
        assert d3["rows"] == 268
        d4 = post(
            c, "generate", payload | dict(prior=d3["draft_id"], message="生成 70 个交易日的合成行情")
        )["preview"]
        assert d4["days"] == 70
        r = post(c, "save", save(info, d4))["release"]
        data = from_snapshot(
            version_root(app, r["release_sha256"]) / "published/dataset" / r["name"] / r["version"]
        )
        assert len(data.bars) == 280 and all("T16:03" in x["available_at"] for x in data.bars)


def test_save_tamper_and_digest_must_preserve_head(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        for item in (
            "project/production/sample_daily.py",
            "project/factorlab.toml",
            "project/data/bars.csv",
            "published/dataset/sample_daily/1.0/artifact.sqlite",
            "published/dataset/sample_daily/1.0/manifest.json",
        ):
            d = post(c, "generate", request(info))["preview"]
            path = app.state.studio.production.drafts[d["draft_id"]].root() / item
            path.chmod(0o600)
            path.write_bytes(b"CHANGED")
            post(c, "save", save(info, d), code="PRODUCTION_INVALID_DRAFT")
            assert boot(c)["revision"] == 0
        assert boot(c)["releases"] == []


def test_failure_between_rename_and_registration_rolls_back_without_duplicate(workspace, monkeypatch):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        draft = post(c, "generate", request(info))["preview"]
        cmd = save(info, draft)
        original_register = ledger.register

        def fault(*args):
            original_register(*args)
            raise OSError("test interruption")

        with monkeypatch.context() as isolated:
            isolated.setattr(ledger, "register", fault)
            post(c, "save", cmd, "commit1", "PRODUCTION_UNAVAILABLE")
        assert boot(c) == info
        response = c.get("/api/studio/production/" + draft["release_sha256"])
        assert (response.status_code, response.json()["code"]) == (422, "PRODUCTION_SCOPE")
        r = post(c, "save", cmd, "commit1")
        assert r == post(c, "save", cmd, "commit1") and boot(c)["revision"] == 1
        assert len(boot(c)["releases"]) == 1
        post(c, "save", cmd | dict(confirm=False), "commit1", "IDEMPOTENCY_CONFLICT")


def test_published_files_verified_on_every_resolution(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        d = post(c, "generate", request(info, source="example", message="导入示例 CSV"))["preview"]
        r = post(c, "save", save(info, d))["release"]
        sha = r["release_sha256"]
        current = boot(c)
        folder = version_root(app, sha)
        item = folder / "project/data/bars.csv"
        old = item.read_bytes()
        item.write_bytes(b"bad")
        assert c.get("/api/studio/production/" + sha).status_code == 422
        post(
            c,
            "generate",
            request(current, mode="edit", source="current", message="重新生成产物"),
            code="PRODUCTION_INVALID_DRAFT",
        )
        item.write_bytes(old)
        assert c.get("/api/studio/production/" + sha).status_code == 200
        item.unlink()
        item.symlink_to(workspace[0] / "factorlab.toml")
        assert c.get("/api/studio/production/" + sha).status_code == 409


def test_reports_and_named_rows_remain_bound(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        files = as_files(workspace[0]) + [
            dict(
                name="reports.csv",
                content="sid,period_end,available_at,net_profit\nA,2025-01-31T00:00:00Z,2025-02-15T00:00:00Z,-123\n",
            )
        ]
        d = post(c, "generate", request(info, source="csv", message="导入 CSV 行情", files=files))[
            "preview"
        ]
        assert len(d["files"]) == 4
        sha = post(c, "save", save(info, d))["release"]["release_sha256"]
        assert len(c.get("/api/studio/production/" + sha).json()["files"]) == 4
        d2 = post(c, "generate", request(boot(c), mode="edit", source="current", message="重新生成产物"))[
            "preview"
        ]
        assert len(d2["files"]) == 4


def test_stop_before_and_after_call_invalidates_receipt(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        payload = request(info)
        stop = dict(run_id=info["run_id"], target="future")
        post(c, "cancel", stop)
        assert post(c, "generate", payload, "future")["status"] == "cancelled"
        d = post(c, "generate", payload, "late")["preview"]
        post(c, "cancel", stop | dict(target="late"))
        post(c, "save", save(info, d), code="PRODUCTION_INVALID_DRAFT")
        assert post(c, "generate", payload, "late")["status"] == "cancelled"
        post(c, "generate", payload | dict(prior=d["draft_id"]), code="PRODUCTION_INVALID_DRAFT")
        assert not boot(c)["releases"]


def test_restart_does_not_resend_ambiguous_call(channel, monkeypatch, workspace):
    app, c, p, _, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    old = channels.invoke
    invoked = []

    class StopProcess(BaseException):
        pass

    def unreported(profile, prompt):
        invoked.append(profile["provider"])
        raise StopProcess()

    monkeypatch.setattr(channels, "invoke", unreported)
    with pytest.raises(StopProcess):
        app.state.studio.production.dispatch("generate", p, "unknown", "synthetic")
    monkeypatch.setattr(channels, "invoke", old)
    reopened = open_app(workspace)
    with pytest.raises(ValueError, match="PRODUCTION_UNKNOWN"):
        reopened.state.studio.production.dispatch("generate", p, "unknown", "synthetic")
    assert invoked == ["LAB"] and not calls.exists()
    with reopened.state.studio.registry._db() as db:
        row = db.execute("SELECT * FROM production_calls WHERE command_id='unknown'").fetchone()
        assert len(row["prompt_sha"]) == 64 and row["state"] == "interrupted"


def test_real_call_has_bound_context_and_only_disclosed_fields(channel, monkeypatch):
    app, c, p, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    output.write_text('{"recipe":{"delay_minutes":9}}')
    result = post(c, "generate", p | dict(mode="edit", source="current", message="调整收盘可知时间"))
    assert all("T16:09" in row["available_at"] for row in result["preview"]["sample"])
    prompt = json.loads(calls.read_text())[1]
    assert prompt["counts"]["bars"] == 240 and "close" in prompt["fields"]["bars"]
    assert "2025-01-06T" not in str(prompt["fields"])
    assert not any(
        key in prompt for key in ("path", "release", "files", "project_id", "run_id", "script", "rows")
    )


def test_late_call_after_competing_save_cannot_win(channel, monkeypatch):
    app, c, p, output, calls = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    started, resumed = Event(), Event()
    invoke = channels.invoke

    def wait(profile, prompt):
        started.set()
        assert resumed.wait(20)
        return invoke(profile, prompt)

    monkeypatch.setattr(channels, "invoke", wait)
    with client(app) as peer:
        info = boot(peer)
        d = post(peer, "generate", request(info))["preview"]
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(post, c, "generate", p, "old", "STALE_REVISION")
            try:
                assert started.wait(10)
                post(peer, "save", save(info, d))
            finally:
                resumed.set()
            assert result.result()["code"] == "STALE_REVISION"
        assert boot(peer)["revision"] == 1 and len(calls.read_text().splitlines()) == 1
