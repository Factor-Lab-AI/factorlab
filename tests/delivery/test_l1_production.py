"""Check the actual packaged Studio and the matching bundled data instructions."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import tomllib
from playwright.sync_api import expect, sync_playwright

from .test_browser import ROOT, chromium, fit_window, serve_installed
from .test_demo_browser import installed_demo


def test_l1_instructions_are_exact_wheel_inputs(wheel):
    root = Path(__file__).resolve().parents[2]
    with ZipFile(wheel) as z:
        for rel in ("SKILL.md", "references/daily-csv.md", "references/collector.md"):
            key = "factorlab/data_skill/" + rel
            assert key in z.namelist()
            assert z.read(key) == (root / "skills/factorlab-data" / rel).read_bytes()


def check_narrow_editor(page):
    """No second flex column or horizontal scroll, even with a translated title."""
    page.set_viewport_size({"width": 320, "height": 640})
    page.locator("[data-locale]").click()
    try:
        expect(page.locator("html")).to_have_attribute("lang", "en")
        expect(page.locator(".produce-head .guide-button span")).not_to_be_visible()
        expect(page.locator(".production-page .send")).to_be_in_viewport(ratio=0.95)
        assert page.locator(".work-body").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    finally:
        page.locator("[data-locale]").click()
        page.set_viewport_size({"width": 1440, "height": 900})


def test_l1_data_center_new_edit_and_reload(wheel, tmp_path):
    checkout = wheel.parents[1]
    receipt = json.loads((checkout / "var/demo/current.json").read_bytes())
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == receipt["wheel_sha256"]
    with installed_demo(checkout, tmp_path) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN")
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
            page.goto(url + "#/data")
            expect(page.get_by_role("heading", name="数据预览")).to_be_visible()

            def button(label):
                return page.get_by_role("button", name=label, exact=True)

            assert button("新建行情数据").count() == 1
            button("新建行情数据").click()
            expect(page.get_by_text("factorlab-data", exact=False).first).to_be_visible()
            for name in ("选择数据源", "添加文件", "选择模型", "推理强度", "发送"):
                expect(button(name)).to_be_visible()
            button("生成合成行情").click()
            button("发送").click()
            expect(button("预览草稿")).to_be_visible(timeout=30000)
            button("保存为新版本").click()
            button("确认保存").click()
            expect(page.get_by_text("共 240 条")).to_be_visible(timeout=30000)
            expect(page.locator("main")).to_contain_text("sample_daily")
            page.reload()
            expect(page.locator("main")).to_contain_text("sample_daily")
            button("AI 修改").click()
            expect(page.locator("main")).to_contain_text("sample_daily")
            expect(button("追加 5 个交易日")).to_be_visible()
            check_narrow_editor(page)
            button("追加 5 个交易日").click()
            button("发送").click()
            expect(button("预览草稿")).to_be_visible(timeout=30000)
            expect(page.locator("main")).to_contain_text("260")
            button("预览草稿").click()
            dialog = page.get_by_role("dialog")
            dialog.get_by_text("生产脚本", exact=True).click()
            expect(dialog).to_contain_text(".py")
            dialog.get_by_text("产物", exact=True).click()
            expect(dialog).to_contain_text("artifact.sqlite")
            expect(dialog).to_contain_text("manifest.json")
            page.keyboard.press("Escape")
            button("保存为新版本").click()
            button("确认保存").click()
            expect(page.get_by_text("共 260 条")).to_be_visible(timeout=30000)
            page.set_viewport_size({"width": 390, "height": 844})
            page.reload()
            expect(page.get_by_text("共 260 条")).to_be_visible()
            expect(button("AI 修改")).to_be_visible()
            fit_window(page)
            assert not errors
        finally:
            browser.close()


def test_uploaded_csv_confirmed_model_and_reusable_source(wheel, tmp_path):
    """An installed, non-demo user flow. No host settings or provider credentials."""
    from factorlab.production.authoring import SAMPLE_FILES

    target = tmp_path / "csv-site"
    subprocess.run(
        [
            sys.executable,
            "-I",
            ROOT / "skills/factorlab-init/scripts/create.py",
            target,
            "--wheel",
            wheel,
            "--offline",
        ],
        cwd=tmp_path,
        check=True,
        timeout=180,
    )
    marker = target / "artifacts/current.json"
    baseline = marker.read_bytes()
    calls = tmp_path / "lab.jsonl"
    agent = tmp_path / "lab"
    agent.write_text(f"""#!{sys.executable}
import json, sys
with open({str(calls)!r}, 'a') as out:
    payload=json.load(sys.stdin)
    print(json.dumps([sys.argv[1:],payload]), file=out)
print(json.dumps({{"recipe":{{"delay_minutes":0 if payload["message"] == "取消延迟" else 7}}}}))
""")
    agent.chmod(0o700)
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps(
            {
                "commands": [
                    dict(
                        provider="LAB",
                        name="Synthetic",
                        executable=str(agent),
                        timeout_s=10,
                        args=["{model}", "{effort}"],
                        models=[{"id": "day-unit", "efforts": ["low", "high"]}],
                    )
                ]
            }
        )
    )
    fixtures = []
    for name, text in SAMPLE_FILES.items():
        if name == "bars.csv":
            text = text.replace(",1000,", ",9543789,", 1)
            assert "9543789" in text
        fixtures.append(dict(name=name, mimeType="text/csv", buffer=text.encode()))
    with serve_installed(
        target, FACTORLAB_CHANNELS_FILE=str(catalog), FACTORLAB_ENABLE_MODEL_CALLS="1"
    ) as (browser, url):
        page = browser.new_page(viewport={"width": 1360, "height": 930})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
        page.set_default_timeout(11000)
        page.goto(url + "#/data")

        def click(label):
            page.get_by_role("button", name=label, exact=True).click()

        click("新建行情数据")
        with page.expect_file_chooser() as chooser:
            click("添加文件")
        chooser.value.set_files(fixtures)
        expect(page.locator(".file-chip").get_by_text("bars.csv", exact=True)).to_be_visible()
        click("选择模型")
        page.locator(".pick-model button").filter(has_text="day-unit").click()
        click("推理强度")
        page.locator(".pick-effort button").filter(has_text="高").click()
        editor = page.get_by_role("textbox", name="描述需求")
        editor.fill("导入日线文件，调整收盘可知时间")
        editor.press("Shift+Enter")
        expect(page.get_by_role("dialog")).to_have_count(0)
        scope = page.locator("[data-send-scope]")
        scope.locator("summary").click()
        expect(scope).to_contain_text("day-unit")
        expect(scope).to_contain_text("volume")
        assert "9543789" not in scope.inner_text()
        scope.locator("summary").click()
        assert not calls.exists()
        editor.press("Enter")
        dialog = page.get_by_role("dialog")
        expect(dialog).to_have_count(0)
        expect(page.get_by_role("button", name="预览草稿")).to_be_visible(timeout=30000)
        rows = calls.read_text().splitlines()
        assert len(rows) == 1
        args, prompt = json.loads(rows[0])
        assert args == ["day-unit", "high"] and prompt["skill"]["name"] == "factorlab-data"
        assert "9543789" not in rows[0] and "volume" in prompt["fields"]["bars"]
        click("预览草稿")
        expect(dialog).to_contain_text("16:07")
        expect(dialog).to_contain_text("收盘")
        page.keyboard.press("Escape")
        click("保存为新版本")
        expect(dialog).to_contain_text("收盘")
        click("确认保存")
        expect(page.get_by_text("共 240 条")).to_be_visible(timeout=30000)
        expect(page.locator("main")).to_contain_text("csv_daily")
        expect(page.locator("tbody")).to_contain_text("9543789")
        click("AI 修改")
        click("选择模型")
        page.locator(".pick-model button").filter(has_text="day-unit").click()
        editor.fill("取消延迟")
        scope.locator("summary").click()
        expect(scope).to_contain_text("取消延迟")
        assert len(calls.read_text().splitlines()) == 1
        click("发送")
        expect(dialog).to_have_count(0)
        expect(page.get_by_role("button", name="预览草稿")).to_be_visible(timeout=30000)
        click("保存为新版本")
        click("确认保存")
        expect(page.get_by_text("共 240 条")).to_be_visible(timeout=30000)
        expect(page.locator("tbody")).to_contain_text("9543789")
        assert len(calls.read_text().splitlines()) == 2
        assert not errors
        page.close()

    copies = {
        tomllib.loads((p / "factorlab.toml").read_text())["source"]["version"]: p
        for p in target.glob("artifacts/state/*/production/versions/*/project")
    }
    assert set(copies) == {"1.0", "1.1"}
    command = [target / ".venv/bin/python", "-I", "-B", "-m", "factorlab"]
    # The unchanged drift plugin needs today's close at 16:00. It cannot train with 16:07 data.
    late = subprocess.run(
        [*command, "run", "--project", copies["1.0"]],
        env={"HOME": str(tmp_path), "PATH": os.defpath, "LANG": "en_US.UTF-8"},
        cwd=tmp_path,
        capture_output=True,
        timeout=120,
    )
    assert late.returncode == 1 and json.loads(late.stderr)["error"] == "TRAINING_FAILED"
    assert not (copies["1.0"] / "artifacts/current.json").exists()
    project = copies["1.1"]
    for action in ("check", "run", "verify"):
        receipt = subprocess.run(
            [*command, action, "--project", project],
            env={"HOME": str(tmp_path), "PATH": os.defpath, "LANG": "en_US.UTF-8"},
            cwd=tmp_path,
            check=True,
            capture_output=True,
            timeout=120,
        )
        record = json.loads(receipt.stdout)
        if action == "check":
            assert record["plugins"]["source"] == ["csv_daily"]
        else:
            assert "dataset/csv_daily/1.1" in record["releases"]
    assert marker.read_bytes() == baseline
