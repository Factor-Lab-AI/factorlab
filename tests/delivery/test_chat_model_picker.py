"""The installed chat picker scopes a large catalog without executing a model."""

import json
import subprocess
import sys

import pytest
from playwright.sync_api import expect, sync_playwright

from .test_browser import ROOT, chromium, serve_installed
from .test_demo_browser import installed_demo


def _activate(control, touch):
    if touch:
        control.tap()
    else:
        control.click()


def test_browse_agents_without_switching_or_sending(wheel, tmp_path):
    cursor = tmp_path / "cursor-agent"
    cursor.write_text(f'#!/bin/sh\ntouch "{tmp_path / "unexpected-model-call"}"\nexit 1\n')
    cursor.chmod(0o700)
    shared = {"id": "shared-model", "efforts": ["high"]}
    catalog = tmp_path / "models.json"
    catalog.write_text(json.dumps({"version": 1, "agents": {
        "codex": [shared] + [{"id": f"sample-{i}", "efforts": []} for i in range(60)],
        "cursor": [shared],
    }}))
    with installed_demo(wheel.parents[1], tmp_path, catalog=catalog) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            for width, height, section in (
                (1440, 900, "data"),
                (320, 640, "research/compose?layer=L2"),
                (390, 844, "books/compose?layer=L5"),
            ):
                touch = width < 600
                page = browser.new_page(
                    viewport={"width": width, "height": height}, has_touch=touch, is_mobile=touch,
                )
                errors, posts = [], []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
                page.goto(url + "#/" + section)
                if section == "data":
                    page.get_by_role("button", name="AI 修改", exact=True).click()
                prompt = page.locator("#prompt")
                prompt.fill("保留这段输入")
                trigger = page.locator(".model-trigger")
                before = trigger.text_content()
                assert "内置离线规则" in before
                _activate(trigger, touch)
                panel = page.locator(".pick-model")
                expect(panel).to_be_in_viewport(ratio=0.99)
                search = panel.locator('input[type="search"]')
                expect(search).to_be_visible()
                rows = panel.locator("[data-model-key]")
                expect(panel.locator('[data-model-key^="CODEX::"]')).to_have_count(0)
                expect(panel.locator('[data-model-key][aria-pressed="true"]')).to_have_count(1)
                search.fill(" SHARED-model ")
                expect(panel.locator("button[data-provider]")).to_have_count(2)
                for agent in ("CODEX", "CURSOR"):
                    _activate(panel.locator(f'[data-provider="{agent}"]'), touch)
                    expect(rows).to_have_count(1)
                    expect(rows).to_have_attribute("data-model-key", f"{agent}::shared-model")
                    expect(rows).to_be_disabled()
                    expect(rows).to_have_attribute("aria-pressed", "false")
                    expect(trigger).to_have_text(before)
                search.fill("codex")
                expect(rows).to_have_count(61)
                rows.last.scroll_into_view_if_needed()
                expect(rows.last).to_be_in_viewport()
                expect(search).to_be_in_viewport(ratio=0.95)
                expect(panel).to_be_in_viewport(ratio=0.99)
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                search.fill("no such entry")
                expect(rows).to_have_count(0)
                _activate(panel.get_by_role("button", name="清除搜索"), touch)
                expect(search).to_have_value("")
                expect(rows.first).to_be_visible()
                search.press("Escape")
                expect(panel).to_have_count(0)
                expect(trigger).to_be_focused()
                _activate(trigger, touch)
                expect(search).to_have_value("")
                expect(trigger).to_have_text(before)
                if section == "data":
                    panel.locator('[data-effort="low"]').click()
                    expect(page.locator(".effort-trigger")).to_have_text("低")
                    trigger.click()
                    panel.locator('[data-model-key="LOCAL_RECIPE::local-review"]').click()
                    expect(page.locator(".effort-trigger")).to_have_text("默认")
                    expect(trigger).to_contain_text("local-review")
                else:
                    panel.locator('[data-model-key="LOCAL_RECIPE::local-rules"]').tap()
                expect(panel).to_have_count(0)
                expect(prompt).to_have_value("保留这段输入")
                assert not errors and not posts
                page.close()
        finally:
            browser.close()


@pytest.fixture(scope="module")
def picker_studio(wheel, tmp_path_factory):
    """Ordinary isolated project with a non-executing catalog. The demo stays offline."""
    folder = tmp_path_factory.mktemp("picker")
    project = folder / "studio"
    subprocess.run(
        [sys.executable, "-I", ROOT / "skills/factorlab-init/scripts/create.py", project,
         "--wheel", wheel, "--offline"], cwd=folder, check=True, timeout=180,
    )
    sentinel = folder / "unexpected-call"
    for name in ("codex", "cursor-agent"):
        stub = folder / name
        stub.write_text(f'#!/bin/sh\ntouch "{sentinel}"\nexit 1\n')
        stub.chmod(0o700)
    catalog = folder / "models.json"
    catalog.write_text(json.dumps({"version": 1, "agents": {
        "cursor": [{"id": f"item-{i}", "efforts": ["low"]} for i in range(120)],
        "codex": [{"id": "many-levels", "efforts": [f"step-{i}" for i in range(32)]}],
    }}))
    with serve_installed(
        project, FACTORLAB_AGENT_PATH=str(folder), FACTORLAB_ORCA_CATALOG=str(catalog),
        FACTORLAB_ENABLE_MODEL_CALLS="1",
    ) as session:
        yield session
    assert not sentinel.exists()


def test_reopen_shows_both_the_selected_agent_and_its_model(picker_studio):
    browser, url = picker_studio
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(url + "#/research/compose?layer=L4")
    trigger = page.locator(".model-trigger")
    trigger.click()
    panel = page.locator(".pick-model")
    search = panel.locator('input[type="search"]')
    search.fill("item-119")
    selected = panel.locator('[data-model-key="CURSOR::item-119"]')
    selected.click()
    expect(trigger).to_contain_text("item-119")
    trigger.click()
    expect(selected).to_be_in_viewport(ratio=0.95)
    expect(panel.locator('[data-provider="CURSOR"]')).to_be_in_viewport(ratio=0.95)
    search.fill("many-levels")
    expect(panel.locator(".pick-effort")).to_have_count(0)
    page.locator(".effort-trigger").click()
    expect(selected).to_be_in_viewport(ratio=0.95)
    expect(panel.locator('[data-effort="low"]')).to_be_visible()
    page.keyboard.press("Escape")
    trigger.press("Enter")
    search.fill("item-119")
    search.press("ArrowDown")
    expect(selected).to_be_focused()
    selected.press("ArrowLeft")
    expect(panel.locator('[data-provider="CURSOR"]')).to_be_focused()
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    page.close()


def test_many_efforts_leave_models_reachable_on_touch(picker_studio):
    browser, url = picker_studio
    page = browser.new_page(viewport={"width": 320, "height": 640}, has_touch=True, is_mobile=True)
    page.goto(url + "#/books/compose?layer=L5")
    page.locator(".model-trigger").tap()
    panel = page.locator(".pick-model")
    selected = panel.locator('[data-model-key="CODEX::many-levels"]')
    expect(selected).to_be_in_viewport(ratio=0.95)
    slider = panel.get_by_role("slider")
    expect(slider).to_be_in_viewport(ratio=0.95)
    slider.press("End")
    expect(page.locator(".effort-trigger")).to_contain_text("step-31")
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
    page.close()
