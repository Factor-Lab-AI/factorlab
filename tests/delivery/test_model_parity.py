"""Cross-check the selected target, actual respondent and audit links in a wheel."""
import json
from pathlib import Path
import subprocess
import sys

from playwright.sync_api import expect

from .conftest import ROOT
from .test_browser import choose_option, model_field, fit_window, serve_installed


def channel(tmp_path: Path, log: Path) -> dict:
    program = tmp_path / "stub"
    program.write_text(f"""#!{sys.executable}
import json, sys
request = json.load(sys.stdin)
trial = "ok" in request["allowed_params"]
with open({str(log)!r}, "a") as out:
    print(json.dumps([request["model"], request["effort"], trial]), file=out)
if trial:
    print('{{"ok":true}}')
elif request["effort"] == "low":
    print("PRIVATE_STDERR", file=sys.stderr)
else:
    print('{{"lookback":8}}')
""")
    program.chmod(0o700)
    config = tmp_path / "catalog.json"
    config.write_text(json.dumps({"commands": [{
        "provider": "LAB", "name": "合成通道", "executable": str(program),
        "args": ["--local"], "timeout_s": 5,
        "models": [{"id": "unit", "efforts": ["low", "high"]},
                   {"id": "mini", "efforts": ["low", "medium"]}],
    }]}))
    return dict(FACTORLAB_CHANNELS_FILE=str(config), FACTORLAB_ENABLE_MODEL_CALLS="1")


def exercise_targets(page, url, folder, history):
    def click(label, scope=page):
        scope.get_by_role("button", name=label, exact=True).click()

    def posted(resource):
        return page.expect_response(
            lambda r: r.url.endswith("/api/studio/" + resource) and r.request.method == "POST"
        )

    def calls():
        return [json.loads(line) for line in history.read_text().splitlines()] if history.exists() else []

    page.goto(url + "#/settings")
    expect(page.get_by_text("本地服务在线")).to_be_visible()
    way = page.get_by_label("角色 研究员", exact=True)
    choose_option(model_field(page, "渠道模型通道"), "LAB")
    choose_model = model_field(page, "渠道模型")
    choose_effort = model_field(page, "渠道模型强度")
    choose_option(choose_model, "unit")
    choose_option(choose_effort, "high")
    choose_option(choose_model, "mini")
    expect(choose_effort).to_have_value("")
    choose_option(choose_model, "unit")
    ids = {}
    for effort in ("low", "high"):
        choose_option(choose_effort, effort)
        page.get_by_label("渠道模型名称", exact=True).fill("同名模型")
        with posted("profiles") as result:
            click("创建模型版本")
        ids[effort] = result.value.json()["id"]
        expect(way.locator(f'option[value="{ids[effort]}"]')).to_have_count(1)
    low, high = ids["low"], ids["high"]
    assert low != high
    for effort, pid in ids.items():
        option = way.locator(f'option[value="{pid}"]')
        for field in (effort, pid[:10], "unit", "LAB"):
            expect(option).to_contain_text(field)
    way.select_option(high)
    limit = page.get_by_label("角色上限 研究员", exact=True)
    limit.fill("100000")
    expect(limit).to_have_value("100000")
    expect(page.locator(".limit-error").first).to_be_visible()
    limit.fill("2")
    click("保存默认分工")
    expect(page.locator(".role-settings")).to_contain_text("已保存角色默认")
    way.select_option(low)
    page.get_by_label("团队模板名称", exact=True).fill("临时团队")
    click("存为团队模板")
    expect(page.locator(".team-template-entry")).to_contain_text(low[:10])
    row = page.locator(".profile-entry").filter(has_text=high[:10])
    click("静态检查", row)
    expect(row).to_contain_text("静态检查通过")
    click("测试连接", row)
    expect(row).to_contain_text("未验证")
    assert not calls()
    click("试调", row)
    expect(row.locator(".trial-confirm")).to_contain_text(high[:10])
    click("确认试调", row)
    expect(row).to_contain_text("实际试调通过")
    expect(row.locator(".probe-result")).to_have_count(3)
    assert calls() == [["unit", "high", True]]
    fit_window(page)

    page.goto(url + "#/research?new=1")
    page.locator('[data-plugin-mode="manual"]').click()
    researcher = page.locator("#role-researcher")
    expect(researcher).to_have_value(high)
    page.locator("#team-template").select_option(label="临时团队")
    expect(page.locator(".team-template-preview")).to_contain_text(low[:10])
    click("复制到本次运行")
    expect(researcher).to_have_value(low)
    page.get_by_label("任务名称").fill("改用高强度模型")
    page.locator("#role-limit-researcher").fill("1e2")
    click("启动研究")
    expect(page.locator(".start-confirm")).to_have_count(0)
    expect(page.locator(".errors")).to_contain_text("调用上限")
    page.locator("#role-limit-researcher").fill("2")
    click("启动研究")
    expect(page.locator(".start-confirm")).to_contain_text(low[:10])
    expect(page.locator(".start-confirm")).to_contain_text("按计划最多调用 1 次")
    assert len(calls()) == 1
    with posted("jobs") as start:
        click("确认启动")
    run = start.value.json()["run_id"]
    assert start.value.request.post_data_json["payload"]["design"]["roles"]["researcher"] == low
    expect(page.locator(".call-error")).to_contain_text("CHANNEL_EMPTY_RESPONSE", timeout=15000)
    expect(page.locator(".call-error")).to_contain_text("模型通道未返回内容")
    click("换模型")
    page.locator("#retry-profile").select_option(high)
    expect(page.locator(".retry-profile-summary")).to_contain_text(high[:10])
    with posted("models") as retry:
        click("确认重试")
    assert retry.value.request.post_data_json["payload"]["profile_id"] == high
    expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
    expect(page.locator(".stages-table")).to_contain_text(high[:10])
    expect(page.locator(".call-row")).to_have_count(2)
    assert "PRIVATE_STDERR" not in page.locator("main").inner_text()
    detail = page.evaluate("async id => (await fetch('/api/studio/jobs/'+id)).json()", run)
    stage, = detail["stages"]
    assert (stage["profile_id"], stage["reply_profile_id"]) == (low, high)
    assert [r["profile_id"] for r in detail["model_calls"]] == [low, high]
    assert calls() == [["unit", "high", True], ["unit", "low", False], ["unit", "high", False]]
    fit_window(page)
    page.goto(url + "#/records")
    retry = page.locator("tr").filter(has_text="模型交接 · 重试")
    expect(retry.locator("a")).to_have_attribute("href", "#/research?id=" + run)
    retry.locator("a").click()
    expect(page.locator(".stages-table")).to_contain_text(high[:10])

    page.goto(url + "#/settings")
    expect(way).to_have_value(high)
    click("静态检查", row)
    expect(row).to_contain_text("静态检查通过")
    click("试调", row)
    expect(row.locator(".trial-confirm")).to_be_visible()
    with (folder / "stub").open("a") as stream:
        stream.write("\n# version 2\n")
    with page.expect_response(lambda r: r.url.endswith("/api/studio/channels")):
        click("刷新登记")
    expect(row).to_contain_text("通道版本已变化")
    expect(row.locator(".trial-confirm")).to_have_count(0)
    expect(row.locator(".probe-result")).to_have_count(0)
    expect(row.get_by_role("button", name="试调")).to_be_disabled()
    click("静态检查", row)
    expect(row).to_contain_text("CHANNEL_REVISION_STALE")
    assert len(calls()) == 3
    fit_window(page)


def test_installed_studio_model_targets(wheel, tmp_path):
    target = tmp_path / "parity-project"
    subprocess.run([sys.executable, "-I", ROOT / "skills/factorlab-init/scripts/create.py",
                    target, "--wheel", wheel, "--offline"], cwd=tmp_path, check=True, timeout=180)
    history = tmp_path / "history"
    with serve_installed(target, **channel(tmp_path, history)) as (browser, url):
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
        exercise_targets(page, url, tmp_path, history)
        assert not errors
