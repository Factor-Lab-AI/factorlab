"""Exercise the built-in Studio as an installed business owner would."""
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from playwright.sync_api import expect, sync_playwright
import pytest

ROOT = Path(__file__).resolve().parents[2]


def model_field(page, name):
    """Read the canonical value shared by the responsive picker and native input."""
    return page.locator(f'.responsive-model-select select[aria-label="{name}"]')


def choose_option(field, value):
    """Exercise whichever control is visible at this container width."""
    control = field.locator("..")
    expect(control).to_be_visible()
    if field.is_visible():
        field.select_option(value)
    else:
        trigger = control.locator("[data-model-picker]")
        trigger.click()
        control.locator(f'[data-model-choice][value="{value}"]').click()
        expect(trigger).to_have_attribute("value", value)
    expect(field).to_have_value(value)


def chromium():
    explicit = os.environ.get("FL6_CHROMIUM_EXECUTABLE")
    if explicit:
        return explicit
    for root in ("Library/Caches/ms-playwright", ".cache/ms-playwright"):
        for pattern in ("chrome-mac*/* for Testing.app/Contents/MacOS/Google Chrome for Testing",
                        "chrome-mac*/Chromium.app/Contents/MacOS/Chromium", "chrome-linux*/chrome"):
            choices = sorted((Path.home() / root).glob(f"chromium-*/{pattern}"))
            if choices:
                return str(choices[-1])
    return None  # use the browser installed for this version of Playwright


@pytest.fixture(scope="module")
def studio(wheel, tmp_path_factory):
    folder = tmp_path_factory.mktemp("business-browser")
    target = folder / "alpha"
    subprocess.run([sys.executable, "-I", ROOT / "skills/factorlab-init/scripts/create.py",
                    target, "--wheel", wheel, "--offline"], cwd=folder, check=True, timeout=180)
    with serve_installed(target) as session:
        yield session


@contextmanager
def serve_installed(target, **settings):
    home = target.parent / "studio-home"
    home.mkdir()
    env = dict(PATH="/usr/bin:/bin", HOME=str(home), CODEX_HOME=str(home / "codex"),
               LANG="en_US.UTF-8", **settings)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = subprocess.Popen([target / ".venv/bin/factorlab", "studio", "--port", str(port),
                               "--seconds", "0.25"], cwd=target, env=env)
    try:
        for _ in range(160):
            assert server.poll() is None
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(.08)
        else:
            pytest.fail("installed server did not start")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=chromium())
            try:
                yield browser, f"http://127.0.0.1:{port}/studio/"
            finally:
                browser.close()
    finally:
        server.terminate()
        server.wait(timeout=20)


@pytest.fixture
def page(studio):
    browser, url = studio
    page = browser.new_page(viewport={"width": 1440, "height": 970})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("response", lambda response: errors.append(response.status) if response.status >= 400 else None)
    try:
        page.goto(url)
        expect(page.get_by_text("本地服务在线")).to_be_visible()
        expect(page.get_by_text("策略回放")).to_be_visible()
        yield page
        assert not errors
    finally:
        page.close()


def fit_window(page):
    for width in (320, 768, 1024, 1440):
        page.set_viewport_size({"width": width, "height": 960})
        assert page.evaluate("document.documentElement.scrollWidth") <= width


def test_navigate_and_open_project_plan(page, studio):
    _, url = studio
    fit_window(page)
    page.goto(url + "#/data")
    expect(page.get_by_text("数据中心").last).to_be_visible()
    page.reload()
    expect(page.get_by_text("leaders", exact=False).first).to_be_visible()
    fit_window(page)
    page.goto(url + "#/books?new=1")
    expect(page.locator("select[name=plan] option").first).to_contain_text("strategies")
    fit_window(page)


def test_create_and_reload_project_account_without_editing_defaults(page, studio):
    _, url = studio
    page.goto(url + "#/books?new=1")
    button = page.get_by_role("button", name="创建并启动")
    expect(button).to_be_enabled()
    assert 0 < len(page.locator("input[name=name]").input_value()) <= 60
    button.click()
    expect(page.get_by_role("tab", name="净值曲线")).to_be_visible()
    page.reload()
    expect(page.get_by_role("tab", name="净值曲线")).to_be_visible()
    fit_window(page)


def test_real_research_submission_and_live_result(page, studio):
    _, url = studio
    page.goto(url + "#/research?new=1")
    page.locator('[data-plugin-mode="manual"]').click()
    page.get_by_label("任务名称").fill("短窗试验")
    button = page.get_by_role("button", name="启动研究")
    expect(button).to_be_enabled()
    fit_window(page)
    button.click()
    expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
    page.reload()
    expect(page.locator("main")).to_contain_text("短窗试验")
    expect(page.locator("main")).to_contain_text("已完成")
    fit_window(page)
