"""Browser acceptance must use the actual demo produced by the session wheel build."""

from contextlib import contextmanager
import hashlib
import json
import socket
import subprocess
import sys
import time

from playwright.sync_api import expect, sync_playwright
import pytest

from .test_browser import choose_option, model_field, chromium, fit_window


@contextmanager
def installed_demo(root, tmp_path, *, catalog=None):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    sentinel = tmp_path / "unexpected-model-call"
    fake = tmp_path / "codex"
    fake.write_text('#!/bin/sh\ntouch "' + str(sentinel) + '"\nexit 1\n')
    fake.chmod(0o700)
    env = dict(HOME=str(tmp_path), CODEX_HOME=str(tmp_path), PATH=f"{tmp_path}:/usr/bin:/bin",
               FACTORLAB_ENABLE_MODEL_CALLS="1", FACTORLAB_HTTP_MODELS='{"HOST":[]}')
    if catalog is not None:
        env["FACTORLAB_DEMO_CATALOG"] = str(catalog)
    command = [sys.executable, "-I", root / "scripts/demo.py", "--port", str(port)]
    process = subprocess.Popen(command, cwd=tmp_path, env=env)
    try:
        for _ in range(300):
            assert process.poll() is None
            with socket.socket() as conn:
                if not conn.connect_ex(("127.0.0.1", port)):
                    break
            time.sleep(.06)
        else:
            pytest.fail("the verified demo did not start")
        yield f"http://127.0.0.1:{port}/studio/"
        assert not sentinel.exists()
    finally:
        process.terminate()
        process.wait(timeout=25)


def exercise(page, url, receipt):
    errors = []
    page.set_default_timeout(8000)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", lambda response: errors.append(response.status) if response.status >= 400 else None)
    page.goto(url)
    expect(page.get_by_text("本地服务在线")).to_be_visible()
    options = page.evaluate("async () => (await fetch('/api/studio/options')).json()")
    assert options["project"] == "factorlab-demo"
    assert options["run_id"] == receipt["run_id"]
    assert options["project_id"] == receipt["project_id"]
    page.get_by_role("link", name="模型与角色", exact=True).click()
    expect(page.locator("#model-center")).to_be_visible()
    page.reload()
    expect(page.locator(".matrix-row")).to_have_count(5)
    choose_option(model_field(page, "渠道模型通道"), "DEMO")
    model = model_field(page, "渠道模型")
    effort = model_field(page, "渠道模型强度")
    choose_option(model, "demo-large")
    choose_option(effort, "high")
    choose_option(model, "demo-small")
    expect(effort).to_have_value("")
    choose_option(effort, "low")
    page.get_by_label("渠道模型名称", exact=True).fill("离线回归样例")
    page.get_by_role("button", name="创建模型版本", exact=True).click()
    row = page.locator(".profile-entry").filter(has_text="离线回归样例")
    expect(row).to_contain_text("low")
    row.get_by_role("button", name="试调", exact=True).click()
    row.get_by_role("button", name="确认试调", exact=True).click()
    expect(row).to_contain_text("MODEL_CALLS_DISABLED")
    fit_window(page)
    page.goto(url + "#/research?new=1")
    expect(page.locator("#role-researcher")).to_have_value("")
    page.get_by_label("任务名称").fill("演示脚本研究")
    page.get_by_role("button", name="启动研究", exact=True).click()
    expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
    page.reload()
    expect(page.locator("main")).to_contain_text("演示脚本研究")
    assert not errors


def test_studio_built_demo_from_wheel(wheel, tmp_path):
    checkout = wheel.parents[1]
    record = json.loads((checkout / "var/demo/current.json").read_bytes())
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == record["wheel_sha256"]
    with installed_demo(checkout, tmp_path) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=chromium())
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 920})
            exercise(page, url, record)
            page.close()
        finally:
            browser.close()
