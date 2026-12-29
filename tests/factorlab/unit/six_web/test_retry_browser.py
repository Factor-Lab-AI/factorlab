"""Independent browser regression tests for ambiguous-command retry behaviour."""
from __future__ import annotations

import json
import os
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from factorlab.web.six import create_app


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _chromium_executable() -> str | None:
    configured = os.environ.get("FL6_CHROMIUM_EXECUTABLE")
    if configured and Path(configured).exists():
        return configured
    roots = [
        Path.home() / "Library" / "Caches" / "ms-playwright",
        Path.home() / ".cache" / "ms-playwright",
    ]
    patterns = [
        "chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-linux*/chrome",
        "chromium-*/chrome-linux64/chrome",
    ]
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in patterns:
            matches = sorted(root.glob(pattern))
            if matches:
                return str(matches[-1])
    return None


@contextmanager
def _browser_page():
    with sync_playwright() as playwright:
        executable = _chromium_executable()
        options = {"headless": True}
        if executable:
            options["executable_path"] = executable
        browser = playwright.chromium.launch(**options)
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        try:
            yield page, page_errors
        finally:
            browser.close()


@pytest.fixture
def live_url(release_set, controller):
    app = create_app(release_set["root"], controller)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", access_log=False,
    ))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.025)
    assert server.started, "local server did not start"
    try:
        yield f"http://127.0.0.1:{port}", controller
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def _open_simulation(page, url: str) -> None:
    page.goto(url + "/", wait_until="networkidle")
    page.wait_for_selector("#nav-workspaces [data-workspace]")
    page.locator('#nav-workspaces [data-workspace="simulation"]').click()
    page.wait_for_selector("#view-simulation:not([hidden])")
    page.wait_for_selector("#sim-status-cards .stat-card")


def _fill_start_form(page, initial_cash: int) -> None:
    page.fill("#sim-strategy", "strategy/top2/v1")
    page.fill("#sim-initial-cash", str(initial_cash))
    page.fill("#sim-symbols", "AAA,BBB")
    page.fill("#sim-start", "2026-01-05")
    page.fill("#sim-end-excl", "2026-01-10")
    page.fill("#sim-frequency", "1d")
    page.fill("#sim-benchmark", "DEMO")
    page.fill("#sim-fee-bps", "")
    page.fill("#sim-slippage-bps", "")


def _install_failing_first_command(page):
    posts: list[dict] = []
    remaining = {"failures": 1}

    def handler(route):
        request = route.request
        if request.method != "POST":
            route.continue_()
            return
        posts.append(json.loads(request.post_data or "{}"))
        if remaining["failures"] > 0:
            remaining["failures"] -= 1
            route.abort("failed")
        else:
            route.continue_()

    page.route("**/api/simulation/commands", handler)
    return posts


def test_network_failure_changed_params_requires_confirmation_and_new_command_id(live_url):
    url, controller = live_url
    with _browser_page() as (page, page_errors):
        _open_simulation(page, url)
        _fill_start_form(page, 1000)
        posts = _install_failing_first_command(page)
        page.locator("#sim-start-submit").click()
        expect(page.locator("#sim-command-status")).to_contain_text("提交结果未确认")
        assert len(posts) == 1
        old_command_id = posts[0]["command_id"]
        assert posts[0]["payload"]["initial_cash"] == 1000
        assert controller.command_calls == []

        page.fill("#sim-initial-cash", "2000")
        page.locator("#sim-start-submit").click()
        expect(page.locator("#sim-command-status")).to_contain_text("核对旧任务结果")
        expect(page.locator("#sim-command-status")).to_contain_text("确认后才允许")
        page.wait_for_timeout(300)
        assert len(posts) == 1, posts
        assert controller.command_calls == []
        confirm = page.get_by_role("button", name="我已核对旧任务结果，确认提交新参数")
        expect(confirm).to_be_visible()

        confirm.click()
        expect(page.locator("#sim-command-status")).to_contain_text("命令已受理")
        assert len(posts) == 2, posts
        assert posts[1]["command_id"] != old_command_id
        assert posts[1]["payload"]["initial_cash"] == 2000
        assert len(controller.command_calls) == 1
        action, sent_payload, sent_id = controller.command_calls[0]
        assert action == "start"
        assert sent_payload["initial_cash"] == 2000
        assert sent_id == posts[1]["command_id"]
        assert page_errors == []


@pytest.mark.parametrize("retry_mode", ["start-button", "retry-button"])
def test_same_params_retry_keeps_old_command_id_and_payload(live_url, retry_mode):
    url, controller = live_url
    with _browser_page() as (page, page_errors):
        _open_simulation(page, url)
        _fill_start_form(page, 1000)
        posts = _install_failing_first_command(page)
        page.locator("#sim-start-submit").click()
        expect(page.locator("#sim-command-status")).to_contain_text("提交结果未确认")
        assert len(posts) == 1
        old_command_id = posts[0]["command_id"]
        assert controller.command_calls == []

        if retry_mode == "retry-button":
            page.get_by_role("button", name="重试上次命令").click()
        else:
            page.locator("#sim-start-submit").click()
        expect(page.locator("#sim-command-status")).to_contain_text("命令已受理")
        assert len(posts) == 2, posts
        assert posts[1]["command_id"] == old_command_id
        assert posts[1]["payload"]["initial_cash"] == 1000
        assert len(controller.command_calls) == 1
        action, sent_payload, sent_id = controller.command_calls[0]
        assert action == "start"
        assert sent_payload["initial_cash"] == 1000
        assert sent_id == old_command_id
        assert page_errors == []
