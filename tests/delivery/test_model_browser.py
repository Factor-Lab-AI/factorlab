"""Regression for model configuration in the wheel's bundled Studio."""
import json
from pathlib import Path
import subprocess
import sys

from playwright.sync_api import expect

from .conftest import ROOT
from .test_browser import choose_option, model_field, fit_window, serve_installed


def synthetic_provider(folder: Path, output: Path) -> dict[str, str]:
    """One approved stub, no inherited CLI search path, model cache or secrets."""
    stub = folder / "synthetic"
    stub.write_text(f"""#!{sys.executable}
import json, sys
data = json.load(sys.stdin)
with open({str(output)!r}, "a") as log:
    print(json.dumps([sys.argv[1:], sorted(data["allowed_params"])]), file=log)
if data.get("directions"):
    with open({str(output.with_suffix(".directions"))!r}, "a") as log:
        print(json.dumps(data["directions"]), file=log)
if sys.argv[1] == "small":
    sys.exit("PRIVATE_STDERR")
print(json.dumps({{"ok":True}} if "ok" in data["allowed_params"] else {{"lookback":8}}))
""", encoding="utf-8")
    stub.chmod(0o700)
    config = folder / "registered.json"
    config.write_text(json.dumps({"commands": [{
        "provider": "LAB", "name": "本机示例", "executable": str(stub),
        "args": ["{model}", "{effort}"], "timeout_s": 8,
        "models": [{"id":"wide", "efforts":["high","low"]},
                   {"id":"small", "efforts":["low"]}],
    }]}), encoding="utf-8")
    return dict(FACTORLAB_CHANNELS_FILE=str(config), FACTORLAB_ENABLE_MODEL_CALLS="1")


def exercise_model_center(page, url, output: Path):
    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    page.goto(url + "#/settings")
    expect(page.get_by_text("本地服务在线")).to_be_visible()
    way = page.get_by_label("角色 研究员", exact=True)
    way.select_option("channel:LAB")
    model = model_field(page, "研究员 模型")
    effort = model_field(page, "研究员 强度")
    choose_option(model, "wide")
    choose_option(effort, "high")
    choose_option(model, "small")
    expect(effort).to_have_value("")
    expect(effort.locator("option[value=high]")).to_have_count(0)
    choose_option(model, "wide")
    choose_option(effort, "high")
    page.get_by_label("角色上限 研究员", exact=True).fill("2")
    fit_window(page)
    click("保存默认分工")
    expect(page.locator(".role-settings")).to_contain_text("已保存角色默认")
    page.get_by_label("团队模板名称", exact=True).fill("独立团队")
    click("存为团队模板")
    expect(page.locator(".team-template-entry")).to_contain_text("独立团队")
    click("复制")
    page.get_by_label("副本名称 独立团队").fill("另一个团队")
    click("保存副本")
    expect(page.locator(".team-template-entry")).to_have_count(2)
    page.reload()
    expect(page.locator(".matrix-row").nth(1).locator(".matrix-static")).to_have_text(["模型wide", "强度high"])
    click("静态检查")
    expect(page.locator(".profile-entry")).to_contain_text("静态检查通过")
    click("试调")
    page.get_by_role("group", name="确认试调").get_by_role("button", name="取消").click()
    assert not output.exists()
    click("试调")
    click("确认试调")
    expect(page.locator(".profile-entry")).to_contain_text("实际试调通过")
    assert [json.loads(s) for s in output.read_text().splitlines()] == [[["wide", "high"], ["ok"]]]
    return way.input_value()


def exercise_research(page, url, output, profile):
    page.goto(url + "#/research?new=1")
    page.locator('[data-plugin-mode="manual"]').click()
    page.get_by_label("任务名称").fill("团队研究")
    expect(page.locator("#role-researcher")).to_have_value(profile)
    page.locator("#team-template").select_option(label="另一个团队")
    page.get_by_role("button", name="复制到本次运行").click()
    expect(page.locator("#role-limit-researcher")).to_have_value("2")
    page.locator("#design-max-calls").fill("1")
    fit_window(page)
    start = page.get_by_role("button", name="启动研究")
    start.click()
    dialog = page.get_by_role("alertdialog", name="确认模型调用")
    expect(dialog).to_contain_text("可能产生费用")
    dialog.get_by_role("button", name="取消").click()
    expect(dialog).to_have_count(0)
    assert len(output.read_text().splitlines()) == 1
    start.click()
    dialog.get_by_role("button", name="确认启动").click()
    expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
    page.reload()
    expect(page.locator(".call-row")).to_contain_text("wide")
    expect(page.locator(".call-row")).to_contain_text("high")
    expect(page.locator(".call-row")).to_contain_text("success")
    fit_window(page)
    assert [json.loads(s) for s in output.read_text().splitlines()] == [
        [["wide", "high"], ["ok"]], [["wide", "high"], ["lookback", "note"]],
    ]


def exercise_failure_recovery(page, url, output, profile):
    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    page.goto(url + "#/settings")
    click("调整")
    choose_option(model_field(page, "渠道模型"), "small")
    choose_option(model_field(page, "渠道模型强度"), "low")
    page.get_by_label("渠道模型名称", exact=True).fill("临时版本")
    click("创建模型版本")
    expect(page.locator(".profile-entry")).to_have_count(2)
    for recovery in ("换模型", "转人工"):
        page.goto(url + "#/research?new=1")
        page.locator('[data-plugin-mode="manual"]').click()
        page.get_by_label("任务名称").fill("故障处理" + recovery)
        role = page.locator("#role-researcher")
        expect(role).to_have_value(profile)
        alternate = role.locator("option").filter(has_text="临时版本").get_attribute("value")
        role.select_option(alternate)
        page.locator("#design-max-calls").fill("2")
        click("启动研究")
        click("确认启动")
        calls = page.locator(".call-row")
        expect(calls).to_contain_text("failed", timeout=12000)
        expect(page.locator("main")).not_to_contain_text("PRIVATE_STDERR")
        click("原配置重试")
        page.get_by_role("alertdialog", name="确认重试").get_by_role("button", name="取消").click()
        click(recovery)
        if recovery == "换模型":
            page.locator("#retry-profile").select_option(profile)
            fit_window(page)
            click("确认重试")
            expect(calls).to_have_count(2, timeout=12000)
            expect(calls.last).to_contain_text("wide")
            expect(calls.last).to_contain_text("success")
        else:
            expect(page.locator("#proposal-note")).to_have_count(1)
            page.locator("textarea#proposal-note").fill("已核对候选")
            page.locator("#proposal-lookback").select_option("3")
            click("提交提案")
            expect(calls).to_have_count(1)
        expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
        expect(calls.first).to_contain_text("small")
    assert [json.loads(s)[0] for s in output.read_text().splitlines()[2:]] == [
        ["small", "low"], ["wide", "high"], ["small", "low"],
    ]


def exercise_confirmation_scope(page, url, output, profile):
    """One live browser, real template replacement, mode switches and posted bodies."""
    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    page.goto(url + "#/settings")
    way = page.get_by_label("角色 研究员", exact=True)
    expect(way).to_have_value(profile)
    other = way.locator("option").filter(has_text="临时版本").get_attribute("value")
    assert other and other != profile
    way.select_option(other)
    page.get_by_label("团队模板名称", exact=True).fill("切换目标")
    click("存为团队模板")
    expect(page.locator(".team-template-entry")).to_have_count(3)
    page.get_by_label("配置名称", exact=True).fill("人工审核")
    with page.expect_response(lambda r: r.url.endswith("/api/studio/profiles") and r.request.method == "POST") as save:
        click("保存配置")
    assert save.value.request.post_data_json["payload"] == {
        "name": "人工审核", "mode": "manual", "provider": "LOCAL", "model": "custom",
    }
    version = save.value.json()["id"][:10]
    expect(page.get_by_text(f"已保存新版本（{version}），可在研究配置中选择。", exact=True)).to_be_visible()
    before = output.read_text().splitlines()
    commands = []

    def record(request):
        if request.method == "POST" and "/api/studio/" in request.url:
            commands.append(request.post_data_json)

    page.on("request", record)
    page.goto(url + "#/research?new=1")
    page.locator('[data-plugin-mode="manual"]').click()
    role = page.locator("#role-researcher")
    expect(role).to_have_value(profile)
    page.locator("#team-template").select_option(label="切换目标")
    trial = page.get_by_role("alertdialog", name="确认真实试调")
    start = page.get_by_role("alertdialog", name="确认模型调用")
    click("真实试调")
    for part in ("研究员", "LAB", "wide", "high", profile[:10]):
        expect(trial).to_contain_text(part)
    fit_window(page)
    click("复制到本次运行")
    expect(role).to_have_value(other)
    expect(trial).to_have_count(0)
    click("真实试调")
    expect(trial).to_contain_text("small")
    click("恢复团队默认")
    expect(role).to_have_value(profile)
    expect(trial).to_have_count(0)
    expect(page.locator("#team-template")).to_have_value("")
    assert not commands
    assert output.read_text().splitlines() == before
    click("真实试调")
    with page.expect_response(lambda r: r.url.endswith("/api/studio/team") and r.request.method == "POST"):
        trial.get_by_role("button", name="确认试调").click()
    assert [(c["action"], c["payload"]) for c in commands] == [("test", {"profile_id": profile})]
    assert [json.loads(s) for s in output.read_text().splitlines()[len(before):]] == [
        [["wide", "high"], ["ok"]]
    ]
    page.get_by_label("任务名称").fill("确认后切换")
    click("启动研究")
    expect(start).to_contain_text("请勿填写敏感信息")
    legacy = page.get_by_role("link", name="使用脚本或单一人工交接")
    design = page.get_by_role("link", name="改用五角色协作")
    delivery = page.get_by_label("交接配置", exact=True)
    legacy.click()
    expect(delivery).to_be_visible()
    expect(role).to_have_count(0)
    expect(start).to_have_count(0)
    design.click()
    page.locator('[data-plugin-mode="manual"]').click()
    expect(role).to_have_value(profile)
    expect(start).to_have_count(0)
    expect(delivery).to_have_count(0)
    click("真实试调")
    expect(trial).to_be_visible()
    legacy.click()
    expect(trial).to_have_count(0)
    expect(delivery).to_be_visible()
    page.get_by_label("任务名称").fill("单一人工")
    manual, = delivery.select_option(label="手动 · 人工审核")
    with page.expect_response(lambda r: r.url.endswith("/api/studio/jobs") and r.request.method == "POST") as legacy_start:
        click("启动研究")
    assert legacy_start.value.ok
    assert [c["action"] for c in commands] == ["test", "start"]
    payload = commands[-1]["payload"]
    assert payload["profile_id"] == manual
    assert "design" not in payload and "confirm_calls" not in payload
    expect(page.get_by_role("button", name="提交提案", exact=True)).to_be_visible(timeout=12000)
    page.goto(url + "#/research?new=1&legacy=1")
    design.click()
    page.locator('[data-plugin-mode="manual"]').click()
    expect(role).to_have_value(profile)
    role.select_option("")
    page.get_by_label("任务名称").fill("五角色脚本")
    with page.expect_response(lambda r: r.url.endswith("/api/studio/jobs") and r.request.method == "POST") as script_start:
        click("启动研究")
    assert script_start.value.ok
    payload = commands[-1]["payload"]
    assert payload["design"]["version"] == 2 and not any(payload["design"]["roles"].values())
    assert "confirm_calls" not in payload and payload["profile_id"] == ""
    expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
    assert len(output.read_text().splitlines()) == len(before) + 1
    page.remove_listener("request", record)


def exercise_hypothesis(page, url, output, profile):
    """Compare the template, the clone, both authorized starts and actual model input."""
    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    notes = output.with_suffix(".directions")
    starts = []
    commands = []

    def record(request):
        if request.method == "POST" and "/api/studio/" in request.url:
            command = request.post_data_json
            commands.append(command)
            if command["action"] == "start":
                starts.append(command["payload"])

    page.on("request", record)
    page.goto(url + "#/research?new=1")
    page.locator('[data-plugin-mode="manual"]').click()
    title = "隔离研究假设"
    hypothesis = "  比较短窗口与长窗口的稳定性 🌱  "
    page.get_by_label("任务名称").fill(title)
    expect(page.locator("#role-researcher")).to_have_value(profile)
    field = page.get_by_label("研究假设", exact=True)
    field.fill(hypothesis)
    click("保存模板")
    expect(page.locator("main")).to_contain_text(f"模板「{title}」已保存")
    saved = commands[-1]["payload"]
    assert saved["config"]["design"]["hypothesis"] == hypothesis
    assert "confirm_calls" not in json.dumps(saved)
    click("返回列表")
    page.locator(".template-row").filter(has_text=title).get_by_role("button", name="套用模板").click()
    dialog = page.get_by_role("alertdialog", name="确认模型调用")
    for index in range(2):
        if index:
            click("克隆")
        expect(field).to_have_value(hypothesis)
        expect(dialog).to_have_count(0)
        click("启动研究")
        expect(dialog).to_be_visible()
        assert dialog.locator(".confirm-hypothesis-text").text_content() == hypothesis
        if index == 0:
            field.fill("第一行\n第二行")
            expect(dialog).to_have_count(0)
            click("启动研究")
            expect(dialog).to_contain_text("含换行的假设只保存在本地")
            field.fill(hypothesis)
            expect(dialog).to_have_count(0)
            click("启动研究")
            fit_window(page)
            assert not notes.exists()
        assert len(starts) == index
        click("确认启动")
        expect(page.locator(".call-row")).to_contain_text("success", timeout=15000)
        expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
        assert len(starts) == index + 1 and starts[index]["confirm_calls"] is True
        assert starts[index]["design"] == saved["config"]["design"]
        assert [json.loads(line) for line in notes.read_text().splitlines()] == [
            {"hypothesis": hypothesis}
        ] * (index + 1)
    click("克隆")
    expect(field).to_have_value(hypothesis)
    local_only = "本地第一行\u2028本地第二行\u2029末行"
    field.fill(local_only)
    click("启动研究")
    expect(dialog).to_contain_text("含换行的假设只保存在本地")
    assert len(starts) == 2
    before = notes.read_bytes()
    attempts = len(output.read_text().splitlines())
    click("确认启动")
    expect(page.locator(".call-row")).to_contain_text("success", timeout=15000)
    expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
    assert len(starts) == 3 and starts[-1]["design"]["hypothesis"] == local_only
    assert len(output.read_text().splitlines()) == attempts + 1
    assert notes.read_bytes() == before
    click("克隆")
    expect(field).to_have_value(local_only)
    expect(dialog).to_have_count(0)
    page.remove_listener("request", record)


def test_installed_model_center_to_job(wheel, tmp_path):
    target = tmp_path / "model-project"
    subprocess.run([sys.executable, "-I", ROOT / "skills/factorlab-init/scripts/create.py",
                    target, "--wheel", wheel, "--offline"], cwd=tmp_path, check=True, timeout=180)
    output = tmp_path / "requests.jsonl"
    with serve_installed(target, **synthetic_provider(tmp_path, output)) as (browser, url):
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
        page.goto(url)
        settings = page.get_by_role("link", name="模型与角色", exact=True)
        expect(settings).to_be_attached()
        for width in (320, 390, 768):
            page.set_viewport_size({"width": width, "height": 960})
            right = settings.evaluate("link => link.getBoundingClientRect().right")
            assert right <= width
        settings.click()
        expect(page.locator(".role-settings")).to_be_visible()
        page.set_viewport_size({"width": 1440, "height": 960})
        profile = exercise_model_center(page, url, output)
        exercise_research(page, url, output, profile)
        for width in (320, 390):
            page.set_viewport_size({"width": width, "height": 960})
            row = page.locator(".model-calls .call-row").first
            assert row.evaluate("r => r.getBoundingClientRect().right") <= width
            expect(row.locator(".call-cost")).to_be_visible()
        page.set_viewport_size({"width": 1440, "height": 960})
        exercise_failure_recovery(page, url, output, profile)
        exercise_confirmation_scope(page, url, output, profile)
        exercise_hypothesis(page, url, output, profile)
        assert not errors
