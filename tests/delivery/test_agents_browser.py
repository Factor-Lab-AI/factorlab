"""Use the actual installed demo and two tabs to verify discovery and agent settings."""
from playwright.sync_api import expect, sync_playwright

from .test_browser import model_field, chromium
from .test_demo_browser import installed_demo


def exercise_agents(page, research, url, home):
    errors = []
    posts = []
    for tab in (page, research):
        tab.set_default_timeout(10000)
        tab.on("pageerror", lambda error: errors.append(str(error)))
        tab.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
        tab.on("request", lambda r: posts.append(r.post_data_json) if r.method=="POST" else None)
    page.goto(url+"#/settings")
    expect(page.locator(".agent-detected .agent-item")).to_have_count(4)
    expect(page.locator(".agent-undetected .agent-item")).not_to_be_visible()
    expect(page.get_by_text("本地服务在线")).to_be_visible()

    def options(label, scope=page):
        return scope.get_by_label(label, exact=True)

    def click(label, scope=page):
        scope.get_by_role("button", name=label, exact=True).click()

    def saving():
        return page.expect_response(lambda r:r.url.endswith("/api/studio/agents") and r.request.method=="POST")

    def ready():
        expect(options("重新检测智能体")).to_be_enabled()

    box = page.locator(".agent-detected [data-provider=CODEX]")
    expect(box).to_contain_text("当前默认")
    expect(box).to_contain_text("Codex")
    cursor = page.locator(".agent-detected [data-provider=CURSOR]")
    expect(cursor).not_to_contain_text("仅识别")
    click("展开 Cursor Agent")
    expect(cursor.locator(".agent-meta")).to_contain_text("原生 CLI")
    expect(options("Cursor Agent 默认模型").locator("option")).to_have_count(4)
    click("收起 Cursor Agent")
    expect(options("默认智能体").locator("option[value=CURSOR]")).to_have_count(1)
    search = options("搜索智能体")
    search.fill("cursor")
    expect(page.locator(".agent-detected .agent-item")).to_have_count(1)
    search.fill("")
    assert posts == []
    with saving() as result:
        page.get_by_role("combobox",name="默认智能体",exact=True).select_option("CODEBUDDY")
    assert result.value.ok and result.value.request.post_data_json["action"] == "default"
    ready()
    page.reload()
    expect(page.locator(".agent-detected [data-provider=CODEBUDDY]")).to_contain_text("当前默认")
    with saving():
        page.get_by_role("combobox",name="默认智能体",exact=True).select_option("")
    ready()
    expect(box).to_contain_text("当前默认")
    box.locator('button[aria-expanded]').first.press("Enter")
    model = options("Codex 默认模型")
    strength = options("Codex 默认强度")
    model.select_option("gpt-6-astra")
    strength.select_option("high")
    with saving() as saved:
        click("保存 Codex 默认模型")
    assert saved.value.ok and saved.value.request.post_data_json["payload"]["effort"] == "high"
    ready()
    page.reload()
    expect(box).to_be_visible()
    box.locator('button[aria-expanded]').first.click()
    expect(strength).to_have_value("high")
    lead = options("角色 负责人")
    expect(lead).to_have_value("")
    lead.select_option("channel:CODEX")
    expect(model_field(page, "负责人 模型")).to_have_value("gpt-6-astra")
    expect(model_field(page, "负责人 强度")).to_have_value("high")
    click("带入快速创建 Codex")
    expect(model_field(page, "渠道模型强度")).to_have_value("high")
    options("渠道模型名称").fill("已识别模型")
    with page.expect_response(lambda r:r.url.endswith("/api/studio/profiles") and r.request.method=="POST") as created:
        click("创建模型版本")
    pid = created.value.json()["id"]

    research.goto(url+"#/research?new=1")
    expect(research.get_by_text("本地服务在线")).to_be_visible()
    selection = research.locator("#role-researcher")
    selection.select_option(pid)
    options("任务名称", research).fill("仅检查确认失效")
    click("启动研究", research)
    expect(research.locator(".start-confirm")).to_contain_text("gpt-6-astra")
    with saving():
        options("启用 Codex").uncheck()
    ready()
    expect(research.locator(".start-confirm")).to_have_count(0)
    expect(selection).to_have_value(pid)
    expect(selection.locator("option:checked")).to_be_disabled()
    expect(research.locator(".role-field").nth(1)).to_contain_text("停用")
    assert not any(p["action"] in ("start", "test", "probe", "retry") for p in posts)

    with saving():
        options("启用 Codex").check()
    ready()
    expect(selection.locator("option:checked")).to_be_enabled()
    expect(research.locator(".start-confirm")).to_have_count(0)
    if not model.is_visible():
        box.locator('button[aria-expanded]').first.click()
    with saving():
        click("恢复 Codex 默认")
    ready()
    expect(model).to_have_value("")
    expect(strength).to_have_value("")
    before = len(posts)
    binary = home/"codex"
    hidden = home/"hidden"
    binary.rename(hidden)
    try:
        click("重新检测智能体")
        expect(page.locator(".agent-detected .agent-item")).to_have_count(3)
        expect(box).to_have_count(0)
    finally:
        hidden.rename(binary)
    click("重新检测智能体")
    expect(page.locator(".agent-detected .agent-item")).to_have_count(4)
    assert len(posts)==before
    assert not errors
    return posts


def test_installed_demo_detects_and_configures_agents_without_executing_them(wheel, tmp_path):
    for command in ("codebuddy", "cursor-agent", "copilot"):
        executable=tmp_path/command
        executable.write_text(f'#!/bin/sh\ntouch "{tmp_path}/unexpected-model-call"\nexit 3\n')
        executable.chmod(0o700)
    with installed_demo(wheel.parents[1], tmp_path) as url, sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            page, research = browser.new_page(), browser.new_page()
            exercise_agents(page,research,url,tmp_path)
        finally:
            browser.close()
