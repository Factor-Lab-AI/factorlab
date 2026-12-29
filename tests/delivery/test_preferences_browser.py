"""Installed Studio: project preferences survive reload, history restore and server restart."""

from contextlib import contextmanager
import socket
import subprocess
import sys
import time

from playwright.sync_api import expect, sync_playwright
import pytest

from .test_browser import ROOT, chromium, fit_window, serve_installed


@contextmanager
def _serve(target, home):
    home.mkdir(parents=True, exist_ok=True)
    env = dict(
        PATH="/usr/bin:/bin", HOME=str(home), CODEX_HOME=str(home / "codex"), LANG="en_US.UTF-8"
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = subprocess.Popen(
        [target / ".venv/bin/factorlab", "studio", "--port", str(port), "--seconds", "0.25"],
        cwd=target,
        env=env,
    )
    try:
        for _ in range(200):
            assert server.poll() is None
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.08)
        else:
            pytest.fail("installed server did not start")
        yield f"http://127.0.0.1:{port}/studio/"
    finally:
        server.terminate()
        server.wait(timeout=20)


def _prefs(page, url):
    return page.evaluate("async () => (await fetch('/api/studio/preferences')).json()")


def test_installed_agent_history_accepts_real_action_names_and_restores(wheel, tmp_path):
    """Check the wire format and restoration without access to a model executable."""
    project = tmp_path / "history"
    subprocess.run(
        [
            sys.executable,
            "-I",
            ROOT / "skills/factorlab-init/scripts/create.py",
            project,
            "--wheel",
            wheel,
            "--offline",
        ],
        cwd=tmp_path,
        check=True,
        timeout=180,
    )
    tools = tmp_path / "tools"
    tools.mkdir()
    tripwire = tmp_path / "executed"
    tool = tools / "codebuddy"
    tool.write_text(f"#!/bin/sh\ntouch '{tripwire}'\nexit 1\n")
    tool.chmod(0o700)
    with serve_installed(project, FACTORLAB_AGENT_PATH=str(tools)) as (browser, url):
        page = browser.new_page(viewport={"width": 1300, "height": 940})
        page.goto(url + "#/settings")
        expect(page.get_by_text("本地服务在线")).to_be_visible()
        api = url.split("/studio/")[0] + "/api"
        csrf = page.request.get(api + "/session").json()["csrf_token"]
        channels = page.request.get(api + "/studio/channels").json()
        channel = next(v for v in channels if v["provider"] == "CODEBUDDY")
        current = _prefs(page, url)["agents"]["id"]

        def save(action, **fields):
            nonlocal current
            payload = dict(
                provider="CODEBUDDY",
                revision=channel["revision"],
                expected_revision=current,
                **fields,
            )
            r = page.request.post(
                api + "/studio/agents",
                headers={"X-CSRF-Token": csrf},
                data=dict(action=action, command_id=action, payload=payload),
            )
            assert r.ok, r.text()
            current = r.json()["id"]
            return current

        save("enable", enabled=False)
        # Enabling is a separate deliberate action. Restoration must not re-enable.
        page.locator(
            ".agent-detected [data-provider=CODEBUDDY] button[aria-expanded]"
        ).first.click()
        enable = page.get_by_label("启用 CodeBuddy", exact=True)
        expect(enable).not_to_be_checked()
        with page.expect_response(
            lambda r: r.url.endswith("/agents") and r.request.method == "POST"
        ):
            enable.check()
        current = _prefs(page, url)["agents"]["id"]
        previous = save("default")
        save("defaults", model="hy4.1-flash", effort="medium")
        page.reload()
        page.locator('[data-section="history"]').click()
        rows = page.locator('[data-history-kind="agents"] .history-row')
        saved = _prefs(page, url)
        assert {row["action"] for row in saved["history"]["agents"]} >= {
            "default",
            "defaults",
            "enable",
        }
        expect(rows).to_have_count(len(saved["history"]["agents"]))
        fit_window(page)
        page.set_viewport_size({"width": 390, "height": 844})
        with page.expect_response(
            lambda r: r.url.endswith("/preferences") and r.request.method == "PUT"
        ) as event:
            page.locator(f'[data-restore-kind="agents"][data-version="{previous}"]').click()
        assert event.value.ok
        assert event.value.request.post_data_json["payload"] == {
            "kind": "agents",
            "id": previous,
            "expected_revision": current,
        }
        expect(page.locator("[data-preference-history] [role=status]")).to_be_visible()
        assert _prefs(page, url)["agents"]["id"] == previous
        page.locator("[data-locale]").click()
        expect(page.locator('[data-history-kind="roles"]')).to_contain_text("Lead")
        expect(rows.filter(has=page.locator(f'[data-version="{previous}"]'))).to_contain_text(
            "Default agent"
        )
        expect(
            page.locator(f'[data-restore-kind="agents"][data-version="{previous}"]')
        ).to_be_disabled()
    assert not tripwire.exists()


def test_installed_preferences_persist_restore_and_never_call_models(wheel, tmp_path):
    project = tmp_path / "isolated"
    subprocess.run(
        [
            sys.executable,
            "-I",
            ROOT / "skills/factorlab-init/scripts/create.py",
            project,
            "--wheel",
            wheel,
            "--offline",
        ],
        cwd=tmp_path,
        check=True,
        timeout=180,
    )
    home = tmp_path / "studio-home"
    errors, posts = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            with _serve(project, home) as url:
                page = browser.new_page(viewport={"width": 1440, "height": 940})
                page.set_default_timeout(10000)
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
                page.on(
                    "request",
                    lambda r: (
                        posts.append((r.url, r.method)) if r.method in ("POST", "PUT") else None
                    ),
                )
                page.goto(url + "#/settings")
                expect(page.get_by_text("本地服务在线")).to_be_visible()
                expect(page.get_by_role("heading", name="模型与角色")).to_be_visible()
                expect(page.get_by_text("按项目保存").first).to_be_visible()
                assert "当前项目的当前运行" not in page.locator("body").inner_text()

                # Save two role-default versions, then explicitly restore the older version.
                lead = page.locator('select[aria-label="角色 负责人"]')
                reviewer = page.locator('select[aria-label="角色 审查"]')
                lead.select_option("manual")
                page.get_by_role("button", name="保存默认分工", exact=True).click()
                expect(page.get_by_text("已保存角色默认")).to_be_visible()
                reviewer.select_option("manual")
                page.get_by_role("button", name="保存默认分工", exact=True).click()
                expect(page.locator('[data-history-kind="roles"] .history-row')).to_have_count(2)
                with page.expect_response(
                    lambda r: (
                        r.url.endswith("/api/studio/preferences") and r.request.method == "PUT"
                    )
                ) as restored:
                    page.locator(
                        '[data-history-kind="roles"] '
                        'button[data-restore-kind="roles"]:not([disabled])'
                    ).click()
                assert restored.value.ok
                expect(page.locator('[data-preference-history] [role="status"]')).to_contain_text(
                    "已恢复所选历史版本"
                )
                expect(lead).to_have_value("manual")
                expect(reviewer).to_have_value("")

                # Team template is saved per project and visible in its own list.
                page.get_by_label("团队模板名称", exact=True).fill("浏览器模板")
                page.get_by_role("button", name="存为团队模板", exact=True).click()
                expect(page.get_by_text("团队模板已保存")).to_be_visible()

                # Explicit chat model and effort picks are saved under the current layer.
                page.goto(url + "#/data/produce?mode=new")
                trigger = page.locator(".model-trigger")
                expect(trigger).to_be_visible()
                trigger.click()
                with page.expect_response(
                    lambda r: (
                        r.url.endswith("/api/studio/preferences") and r.request.method == "PUT"
                    )
                ) as saved_model:
                    page.locator('[data-model-key="LOCAL_RECIPE::local-review"]').click()
                assert saved_model.value.ok
                page.locator(".effort-trigger").click()
                with page.expect_response(
                    lambda r: (
                        r.url.endswith("/api/studio/preferences") and r.request.method == "PUT"
                    )
                ) as saved_effort:
                    page.locator('[data-effort="high"]').click()
                assert saved_effort.value.ok
                prefs = _prefs(page, url)
                selection = prefs["chat"]["L1"]["value"]
                assert selection["provider"] == "LOCAL_RECIPE"
                assert selection["model"] == "local-review"
                assert selection["effort"] == "high"
                assert selection["local"] is True
                assert len(prefs["history"]["chat"]["L1"]) >= 2
                assert not any(
                    "/api/studio/assistant" in u or "/api/studio/jobs" in u for u, _ in posts
                )

                # Reload restores the exact saved selection and history without writing.
                def business_writes():
                    return [
                        request
                        for request in posts
                        if not request[0].endswith("/api/studio/diagnostics/events")
                    ]

                writes = business_writes()
                page.reload()
                expect(page.locator(".model-trigger")).to_contain_text("local-review")
                expect(page.locator(".effort-trigger")).to_contain_text("高")
                assert business_writes() == writes

            # Restarting the server keeps settings, history, templates and layer selection.
            with _serve(project, home) as url:
                page = browser.new_page(viewport={"width": 1440, "height": 940})
                page.set_default_timeout(10000)
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
                page.goto(url + "#/data/produce?mode=new")
                expect(page.locator(".model-trigger")).to_contain_text("local-review")
                expect(page.locator(".effort-trigger")).to_contain_text("高")
                page.goto(url + "#/settings")
                expect(page.get_by_text("浏览器模板")).to_be_visible()
                expect(page.locator('select[aria-label="角色 负责人"]')).to_have_value("manual")
                expect(page.locator('select[aria-label="角色 审查"]')).to_have_value("")
                prefs = _prefs(page, url)
                assert prefs["chat"]["L1"]["value"]["model"] == "local-review"
                assert prefs["history"]["agents"] == []
                assert (project / "artifacts" / "preferences" / "studio.sqlite").is_file()
        finally:
            browser.close()
    assert not errors


def test_a_fresh_browser_restores_the_same_choice_on_reload_restart_and_run_change(wheel, tmp_path):
    import json

    studio = tmp_path / "clean-home"
    project = tmp_path / "test-layer"
    subprocess.run(
        [
            sys.executable,
            "-I",
            ROOT / "skills/factorlab-init/scripts/create.py",
            project,
            "--wheel",
            wheel,
            "--offline",
        ],
        check=True,
        cwd=tmp_path,
        timeout=210,
    )
    snapshots, runs, writes = [], [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            for index in range(3):
                if index == 2:
                    source = project / "configs/research.toml"
                    source.write_text(source.read_text().replace("seed = 7", "seed = 8"))
                    subprocess.run(
                        [project / ".venv/bin/factorlab", "run"],
                        cwd=project,
                        check=True,
                        timeout=100,
                        capture_output=True,
                    )
                with _serve(project, studio) as url:
                    page = browser.new_page(viewport={"width": 1300, "height": 900})
                    page.on(
                        "request", lambda r: writes.append(r.method) if r.method == "POST" else None
                    )
                    page.goto(url)
                    expect(page.get_by_text("本地服务在线")).to_be_visible()
                    api = url.split("/studio/")[0] + "/api"
                    production = page.request.get(api + "/studio/production").json()
                    runs.append(production["run_id"])
                    if index == 0:
                        local = production["local"]
                        selection = {key: local[key] for key in ("mode", "revision", "provider")}
                        selection.update(model="local-review", effort="high", local=True)
                        csrf = page.request.get(api + "/session").json()["csrf_token"]
                        saved = page.request.put(
                            api + "/studio/preferences",
                            headers={"X-CSRF-Token": csrf},
                            data={
                                "action": "chat",
                                "command_id": "synthetic-seed",
                                "payload": {
                                    "layer": "L1",
                                    "selection": selection,
                                    "expected_revision": "",
                                },
                            },
                        )
                        assert saved.ok
                    assert _prefs(page, url)["chat"]["L1"]["value"] == selection
                    page.goto(url + "#/data/produce?mode=new")
                    for check in range(2):
                        if check:
                            page.reload()
                        expect(page.locator(".model-trigger")).to_be_visible()
                        snapshots.append(
                            (
                                page.locator(".model-trigger").inner_text(),
                                page.locator(".effort-trigger").inner_text(),
                            )
                        )
                    assert page.request.get(api + "/studio/jobs").json() == []
                    tally = page.request.get(api + "/studio/diagnostics?component=model").json()
                    assert tally["models"]["starts"] == 0
                    page.close()
        finally:
            browser.close()
    print(
        json.dumps(
            {"runs": runs, "selection": snapshots, "implicit_commands": writes}, ensure_ascii=False
        )
    )
    assert not writes and runs[0] == runs[1] != runs[2]
    assert len(snapshots) == 6 and all(
        "local-review" in label and "高" in effort for label, effort in snapshots
    )
