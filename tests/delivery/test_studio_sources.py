"""Exercise the installed Studio without authorizing network or provider access."""
import json
import subprocess
import sys

from playwright.sync_api import expect, sync_playwright

from .test_browser import ROOT, chromium, serve_installed
from .test_demo_browser import installed_demo


def test_new_source_preview_save_reopen_and_download(wheel, tmp_path):
    with installed_demo(wheel.parents[1], tmp_path) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            page.set_default_timeout(9000)
            errors, calls = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("request", lambda r: calls.append(r.post_data_json) if r.method == "POST" else None)
            page.goto(url + "#/data/produce?mode=new")
            editor = page.locator("#prompt")
            expect(page.locator(".source-trigger")).to_contain_text("从零新建")
            editor.fill("我想创建一个新的数据源，用yfinance的接口拉取QQQ近10天的日K线记录")
            page.locator("button.send").tap()
            plan = page.locator("[data-source-plan]")
            expect(plan).to_contain_text("10 个自然日")
            expect(plan).to_contain_text("未采集")
            assert calls[0]["payload"]["release"] == "" and calls[0]["payload"]["source"] == "auto"
            assert calls[0]["payload"]["confirm_calls"] is False
            plan.locator("summary").tap()
            script = plan.locator("pre").text_content()
            assert 'SYMBOL = "QQQ"' in script and "import yfinance" in script
            plan.locator("summary").tap()
            plan.locator("[data-save-source]").tap()
            page.get_by_role("button", name="取消", exact=True).tap()
            assert len(calls) == 1
            plan.locator("[data-save-source]").tap()
            page.locator("[data-confirm-source]").tap()
            expect(page.locator("[data-source-library]")).to_be_visible()
            page.reload()
            expect(plan).to_contain_text("QQQ")
            assert [q["action"] for q in calls] == ["generate", "save_source"]
            assert calls[-1]["payload"]["confirm"] is True
            assert "script" not in calls[-1]["payload"]
            with page.expect_download() as download:
                plan.locator("a[download]").tap()
            on_disk = download.value.path()
            assert on_disk.read_text() == script
            result = subprocess.run([sys.executable, "-I", "-S", on_disk], cwd=tmp_path,
                                    capture_output=True, text=True, check=True, timeout=10)
            assert "Nothing collected" in result.stdout
            assert page.evaluate("document.documentElement.scrollWidth") <= 390
            assert not errors
        finally:
            browser.close()


def test_studio_default_effort_and_explicit_retry_on_invalid_output(wheel, tmp_path):
    project = tmp_path / "isolated"
    subprocess.run([sys.executable, "-I", ROOT / "skills/factorlab-init/scripts/create.py",
                    project, "--wheel", wheel, "--offline"], cwd=tmp_path, check=True, timeout=180)
    calls = tmp_path / "calls.jsonl"
    stub = tmp_path / "codebuddy"
    stub.write_text(f"""#!{sys.executable}
from pathlib import Path
import json,sys
if sys.argv[1] == '--version':
    print('2.191.6')
    raise SystemExit
log = Path({str(calls)!r})
with log.open('a') as out:
    print(json.dumps([sys.argv[1:],json.load(sys.stdin)['message']]), file=out)
n = len(log.read_text().splitlines())
print('PRIVATE_SENTINEL' if n==1 else '{{"recipe":{{"days":false}}}}' if n==2
      else '```json\\n{{"question":"请问需要查看哪些字段？"}}\\n```')
""")
    stub.chmod(0o700)
    with serve_installed(project, FACTORLAB_AGENT_PATH=str(tmp_path)) as (browser, url):
        page = browser.new_page(viewport={"width": 1280, "height": 840})
        page.set_default_timeout(10000)
        page.goto(url + "#/data")
        page.get_by_role("button", name="AI 修改", exact=True).click()
        page.locator(".model-trigger").click()
        page.locator('.pick-model input[type=search]').fill('deepseek-v4.1-flash')
        page.locator('[data-provider="CODEBUDDY"]').click()
        page.locator('[data-model-key="CODEBUDDY::deepseek-v4.1-flash"]').click()
        editor = page.locator("#prompt")
        message = "这里有那些数据"
        editor.fill(message)
        expect(page.locator("[data-scope-toggle]")).to_contain_text("CodeBuddy")
        page.locator("[data-scope-toggle]").click()
        expect(page.locator(".confirm-message")).to_have_text(message)
        assert not calls.exists()
        for count, code in enumerate(("CHANNEL_OUTPUT_PARSE_FAILED", "CHANNEL_OUTPUT_SCHEMA_INVALID"), 1):
            editor.press("Enter")
            expect(page.locator(".answer").last).to_contain_text(code)
            expect(page.locator(".answer").last).to_contain_text("重新发送")
            expect(editor).to_have_value(message)
            assert len(calls.read_text().splitlines()) == count
            expect(page.get_by_role("dialog")).to_have_count(0)
        page.locator("button.send").click()
        expect(page.locator(".answer").last).to_contain_text("请问需要查看哪些字段")
        assert "PRIVATE_SENTINEL" not in page.locator("main").inner_text()
        sent = [json.loads(line) for line in calls.read_text().splitlines()]
        assert len(sent) == 3 and all("--effort" not in args and text == message for args, text in sent)
        assert not page.locator(".summary-card").count()
        page.close()
