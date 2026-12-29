"""Installed Studio with all Orca v1.4.322 commands and an explicit demo menu."""
import json

from playwright.sync_api import expect, sync_playwright

from .test_browser import model_field, chromium
from .test_demo_browser import installed_demo


# Stubs created only in the local synthetic project. Never use a real CLI.
COMMANDS = """
    claude orca codebuddy openclaude codex autohand ante traecli opencode
    opencode2 mimo mcode pi omp prime-agent qodercli qoderclicn gemini
    agy aider goose amp kilo kiro-cli crush auggie cline
    freebuff codebuff command-code cn cursor-agent droid kimi vibe qwen
    acli hermes openclaw copilot grok muse dsh-tui dsh zcode
    devin jcode reasonix
""".split()


def exercise(page, url, menu):
    requests, errors = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
    page.on("request", lambda r: requests.append(r.post_data_json) if r.method == "POST" else None)
    page.set_default_timeout(8000)
    page.goto(url + "#/settings")
    expect(page.locator(".agent-detected .agent-item")).to_have_count(47)

    def field(name):
        return page.get_by_label(name, exact=True)

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def ready():
        expect(field("重新检测智能体")).to_be_enabled()

    choices = field("默认智能体")
    expect(choices.locator("option")).to_have_count(48)
    expect(field("角色 负责人").locator('option[value^="channel:"]')).to_have_count(48)
    assert "CLAUDE_AGENT_TEAMS" in choices.locator("option").evaluate_all("nodes => nodes.map(o=>o.value)")
    click("展开 Codex")
    detail = page.locator("#agent-detail-CODEX")
    expect(detail).to_contain_text("Orca 同步目录")
    models = field("Codex 默认模型")
    expect(models.locator("option")).to_have_count(122)
    expect(detail).to_contain_text("共 121 个")
    models.select_option("lab-15")
    field("Codex 默认强度").select_option("high")
    search = field("查找 Codex 模型")
    search.fill("lab-120")
    expect(models).to_have_value("lab-15")
    models.select_option("lab-120")
    expect(field("Codex 默认强度")).to_have_value("")
    search.fill("")
    field("Codex 默认强度").select_option("low")
    click("保存 Codex 默认模型")
    ready()
    expect(model_field(page, "渠道模型")).to_have_value("lab-120")
    page.reload()
    expect(model_field(page, "渠道模型强度")).to_have_value("low")
    choices.select_option("CURSOR")
    ready()
    expect(model_field(page, "渠道模型通道")).to_have_value("CURSOR")
    click("展开 Cursor Agent")
    field("Cursor Agent 默认模型").select_option("frontier")
    field("Cursor Agent 默认强度").select_option("high")
    click("保存 Cursor Agent 默认模型")
    ready()
    expect(model_field(page, "渠道模型")).to_have_value("frontier")
    field("角色 负责人").select_option("channel:CURSOR")
    expect(model_field(page, "负责人 模型")).to_have_value("frontier")
    expect(model_field(page, "负责人 强度")).to_have_value("high")
    choices.select_option("AIDER")
    ready()
    expect(model_field(page, "渠道模型")).to_have_value("@agent-default")
    expect(model_field(page, "负责人 模型")).to_have_value("frontier")
    expect(model_field(page, "渠道模型强度")).to_be_disabled()
    field("渠道模型名称").fill("Agent default")
    click("创建模型版本")
    stored = page.locator(".profile-entry").filter(has_text="Agent default")
    expect(stored).to_contain_text("智能体默认")
    assert "@agent-default" not in page.locator("main").inner_text()
    before = len(requests)
    file_data = json.loads(menu.read_text())
    file_data["agents"]["cursor"] = [{"id":"replacement","efforts":[]}]
    menu.write_text(json.dumps(file_data))
    click("重新检测智能体")
    expect(page.locator("[data-provider=CURSOR]")).to_contain_text("过期")
    expect(field("Cursor Agent 默认模型")).to_have_value("")
    assert len(requests) == before
    assert [item["action"] for item in requests] == ["defaults","default","defaults","default","save"]
    assert requests[-1]["payload"]["model"] == "@agent-default"
    assert not errors
    return requests


def test_full_installed_catalog(wheel, tmp_path):
    for command in COMMANDS:
        exe=tmp_path/command
        exe.write_text('#!/bin/sh\n/usr/bin/touch "' + str(tmp_path/"unexpected-model-call") + '"\nexit 7\n')
        exe.chmod(0o700)
    menu=tmp_path/"menu.json"
    menu.write_text(json.dumps({"version":1,"agents":{
        "codex":[{"id":f"lab-{i}","efforts":["low"] if i==120 else ["high"]} for i in range(121)],
        "cursor":[{"id":"frontier","efforts":["high"]}],
    }}))
    with installed_demo(wheel.parents[1],tmp_path,catalog=menu) as url, sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,executable_path=chromium())
        try:
            exercise(browser.new_page(),url,menu)
        finally:
            browser.close()
