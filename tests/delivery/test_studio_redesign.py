"""Exercise the integrated Studio in a clean, installed, synthetic project."""
import json
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from .test_browser import choose_option, model_field, chromium
from .test_demo_browser import installed_demo


def _fit(page):
    for width in (320, 390, 768, 1024, 1280, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth") <= width, (width, page.url)


def _exercise(page, url):
    writes, events, errors, other_hosts = [], [], [], []

    def request(req):
        if req.method == "POST":
            writes.append(urlparse(req.url).path)
        if req.url.endswith("/api/studio/events"):
            events.append(req.url)
        if urlparse(req.url).netloc and urlparse(req.url).netloc != urlparse(url).netloc:
            other_hosts.append(urlparse(req.url).hostname)

    page.on("request", request)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(6000)
    page.goto(url)
    expect(page.get_by_text("本地服务在线")).to_be_visible()
    expect(page.get_by_role("heading", name="研究工作台")).to_be_visible()
    assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "dark"
    assert not page.locator(".design-switch, [data-variant]").count()
    plot = page.locator("main [data-replay-plot]")
    expect(plot).to_be_visible()
    expect(page.locator("[data-peer-line]")).to_be_visible()
    plot.focus()
    page.keyboard.press("Home")
    expect(plot).to_have_attribute("aria-valuenow", "1")
    page.keyboard.press("ArrowRight")
    expect(plot).to_have_attribute("aria-valuenow", "2")
    limit = page.locator('[data-range="10"]')
    limit.click()
    expect(plot).to_have_attribute("aria-valuemax", "10")
    _fit(page)

    page.goto(url + "#/research?new=1")
    name = page.locator('.study-form input[maxlength="80"]').first
    name.fill("研究 X | Draft 7")
    page.locator("#design-hypothesis").fill("研究假设 – keep")
    page.locator(".study-form .steps .step").last.click()
    guide = page.locator('[data-quick-guide="budget"]').first
    expect(guide).to_be_visible()
    page.locator("[data-locale]").click()
    expect(page.locator("html")).to_have_attribute("lang", "en")
    expect(name).to_have_value("研究 X | Draft 7")
    expect(page.locator("#design-hypothesis")).to_have_value("研究假设 – keep")
    guide.locator('[data-open-guide="budget"]').click()
    page.locator("[data-full-guide]").click()
    search = page.locator("[data-doc-search]")
    search.fill("滑点")
    page.locator('[data-topic="costs"]').click()
    expect(page.locator("dialog [data-doc-article]")).to_contain_text("0.01%")
    page.keyboard.press("Escape")
    expect(name).to_have_value("研究 X | Draft 7")
    page.keyboard.press("Control+k")
    expect(search).to_be_visible()
    search.fill("invalid <svg>")
    expect(page.locator("dialog")).to_contain_text("No matches")
    page.keyboard.press("Escape")
    expect(page.locator("dialog[open]")).to_have_count(0)
    _fit(page)
    assert not writes and len(events) == 1

    for path in ("data", "books", "records", "help", "settings", "research"):
        page.goto(url + "#/" + path)
        expect(page.locator("main h1").first).to_be_visible()
        _fit(page)
    page.goto(url + "#/settings")
    page.reload()
    expect(page.locator("html")).to_have_attribute("lang", "en")
    page.locator("[data-locale]").click()
    model_name = page.get_by_label("渠道模型名称", exact=True)
    choose_option(model_field(page, "渠道模型通道"), "DEMO")
    model_name.fill("本机 QA 01")
    page.locator("[data-locale]").click()
    page.locator("[data-help-center]").click()
    page.keyboard.press("Escape")
    page.locator("[data-locale]").click()
    expect(model_name).to_have_value("本机 QA 01")
    page.goto(url + "#/books?new=1")
    book = page.locator('input[name="name"]')
    book.fill("模拟 QA 02")
    page.locator('input[name="fee_bps"]').fill("4.5")
    page.locator("[data-locale]").click()
    page.locator("[data-help-center]").click()
    page.keyboard.press("Escape")
    expect(book).to_have_value("模拟 QA 02")
    expect(page.locator('input[name="fee_bps"]')).to_have_value("4.5")
    _fit(page)
    assert not writes
    page.locator("[data-locale]").click()
    page.goto(url + "#/research?new=1")
    page.get_by_label("任务名称", exact=True).fill("本机任务看板")
    page.get_by_role("button", name="启动研究", exact=True).click()
    expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
    page.goto(url + "#/research")
    expect(page.locator(".lane-list")).to_contain_text("本机任务看板")
    expect(page.locator(".board-center")).to_contain_text("本机任务看板")
    assert writes == ["/api/studio/jobs"]
    assert not errors
    assert not other_hosts


def test_installed_studio_design(wheel, tmp_path):
    root = wheel.parents[1]
    receipt = json.loads((root / "var/demo/current.json").read_bytes())
    assert receipt["studio"] == "ok"
    with installed_demo(root, tmp_path) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            _exercise(page, url)
            page.close()
        finally:
            browser.close()
