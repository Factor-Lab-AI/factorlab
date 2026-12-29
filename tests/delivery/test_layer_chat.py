"""The same four skills and chat entry points must ship in the installed Studio."""

from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest
from playwright.sync_api import expect, sync_playwright

from .test_browser import chromium, fit_window
from .test_demo_browser import installed_demo

LAYERS = {
    "L2": ("factors", "lookback=3"),
    "L3": ("models", "ridge=0.1"),
    "L4": ("strategies", "count=1"),
    "L5": ("replay", "initial_cash=1000, fee_bps=10, slippage_bps=0"),
}


@pytest.mark.parametrize("layer", LAYERS)
def test_wheel_contains_the_skill_used_by_each_layer(wheel, layer):
    slug = "factorlab-" + LAYERS[layer][0]
    original = Path(__file__).resolve().parents[2] / "skills" / slug / "SKILL.md"
    with ZipFile(wheel) as archive:
        member = f"factorlab/layer_skills/{slug}/SKILL.md"
        assert member in archive.namelist()
        content = archive.read(member)
        assert content == original.read_bytes()


def test_demo_offline_chat_is_available_alongside_manual_forms(wheel, tmp_path):
    with installed_demo(wheel.parents[1], tmp_path) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            for section, label, manual in (
                ("research", "AI 新建研究", "新建 RSI 研究"),
                ("books", "AI 新建模拟盘", "新建模拟盘"),
            ):
                page.goto(url + "#/" + section)
                expect(page.get_by_role("button", name=manual, exact=True).first).to_be_visible()
                entry = page.get_by_text(label, exact=True).first
                expect(entry).to_be_visible()
                entry.click()
                expect(page.locator("main textarea").first).to_be_visible()
                fit_window(page)
            for layer, (slug, _) in LAYERS.items():
                res = page.request.get(f"{url.split('/studio/')[0]}/api/studio/assistant?layer={layer}")
                assert res.ok and res.json()["calls_enabled"] is False
                skill = "factorlab-" + slug
                with ZipFile(wheel) as archive:
                    expected = sha256(
                        archive.read(f"factorlab/layer_skills/{skill}/SKILL.md")
                    ).hexdigest()
                assert res.json()["skill"] == {"name": skill, "sha256": expected}
            assert not errors
        finally:
            browser.close()


def test_chat_menus_and_latest_preview_are_operable_in_the_installed_demo(wheel, tmp_path):
    """An absolute menu may have a bounding box and still be clipped by a scroll container."""
    with installed_demo(wheel.parents[1], tmp_path) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            page = browser.new_page()
            page.set_default_timeout(6500)
            for width, height, layer in (
                (320, 640, "L4"),
                (390, 844, "L5"),
                (768, 1024, "L3"),
                (1440, 900, "L2"),
            ):
                section = "books" if layer == "L5" else "research"
                page.set_viewport_size({"width": width, "height": height})
                page.goto(f"{url}#/{section}/compose?layer={layer}")
                expect(page.locator(".compose-page h1")).to_be_visible()
                for trigger, option in (
                    (".model-trigger", "[data-model-key='LOCAL_RECIPE::local-rules']"),
                    ("[data-role='target']", "[data-target-option]"),
                ):
                    page.locator(trigger).click()
                    item = page.locator(option).first
                    expect(item).to_be_visible()
                    assert item.evaluate("""e => {
                      const b = e.getBoundingClientRect()
                      return [0.15, 0.5, 0.85].every(t => e.contains(
                        document.elementFromPoint(b.x + b.width / 2, b.y + t * b.height)))
                    }"""), (width, layer, trigger)
                    item.click()
                field = page.locator("#prompt")
                field.fill(LAYERS[layer][1])
                field.press("Enter")
                expect(page.locator("[data-preview-card]")).to_be_visible()
                expect(page.locator("[data-diff]")).to_be_in_viewport(ratio=0.6)
                page.locator('[data-action="start-draft"]').click()
                expect(page.locator('[data-action="confirm-start"]')).to_be_in_viewport(ratio=0.95)
                page.locator('[data-action="cancel-modal"]').click()
                assert page.evaluate("document.documentElement.scrollWidth") <= width
        finally:
            browser.close()


def test_full_chat_flows_use_new_objects_and_preserve_their_sources(wheel, tmp_path):
    """Exercise each real view, both entry modes and a refresh with native calls off."""
    with installed_demo(wheel.parents[1], tmp_path) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 850})
            page.set_default_timeout(10000)
            errors, sent = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            api = url.split("/studio/")[0] + "/api/studio/"
            page.on("request", lambda r: sent.append(r.post_data_json) if r.method == "POST" else None)
            page.goto(url + "#/research")

            def submit(action, selector):
                with page.expect_response(
                    lambda r: r.url == api + "assistant" and r.request.method == "POST"
                ) as io:
                    page.locator(selector).click()
                response = io.value
                assert response.ok, response.text()
                payload = response.request.post_data_json
                assert payload["action"] == action
                return payload["payload"], response.json()

            def turn(message):
                page.locator("#prompt").fill(message)
                data, reply = submit("generate", "button.send")
                assert data["model"]["mode"] == "local" and data["confirm_calls"] is False
                assert reply["status"] == "ready"
                expect(page.locator("[data-preview-card]")).to_be_visible()
                return data, reply["preview"]

            for layer, (_, setting) in LAYERS.items():
                paper = layer == "L5"
                section = "books" if paper else "research"
                resource = "books" if paper else "jobs"
                menu = "AI 新建模拟盘" if paper else "AI 新建研究"
                page.goto(url + "#/" + section)
                page.get_by_role("button", name=menu, exact=True).first.click()
                if layer in ("L3", "L4"):
                    page.locator(f'[data-layer="{layer}"]').click()
                source = ""
                source_config = None
                for version in (1, 2):
                    if source:
                        page.get_by_role("button", name="AI 修改", exact=True).first.click()
                        expect(page.locator("[data-role=target]")).to_be_disabled()
                    field = page.locator("#prompt")
                    expect(field).to_be_visible()
                    assert f"layer={layer}" in page.url
                    initial = page.request.get(api + resource).json()
                    data, first = turn(setting if not source else ("fee_bps=4" if paper else "seed=41"))
                    assert data["source"] == source and data["prior"] == ""
                    name = f"Chat {layer} {version}"
                    data, last = turn("name=" + name)
                    assert data["prior"] == first["draft_id"]
                    assert last["config"] == first["config"] | {"name": name}
                    expect(page.locator("[data-diff]")).to_contain_text(name)
                    page.locator("[data-action=start-draft]").click()
                    expect(page.locator(".start-name")).to_have_value(name)
                    page.locator("[data-action=cancel-modal]").click()
                    assert len(page.request.get(api + resource).json()) == len(initial)
                    page.locator("[data-action=start-draft]").click()
                    submitted, receipt = submit("start", "[data-action=confirm-start]")
                    assert submitted == {
                        "name": name,
                        "confirm": True,
                        "digest": last["digest"],
                        "run_id": data["run_id"],
                        "draft_id": last["draft_id"],
                    }
                    identity = receipt["account_id" if paper else "run_id"]
                    assert identity != source
                    expect(page.locator("main")).to_contain_text(name)
                    page.reload()
                    expect(page.locator("main")).to_contain_text(name)
                    assert f"#/{section}?id={identity}" in page.url
                    after = page.request.get(api + resource).json()
                    assert len(after) == len(initial) + 1
                    item = page.request.get(api + resource + "/" + identity).json()
                    if paper:
                        assert item["initial_cash"] == 1000 and item["config"]["fee_bps"] == (
                            4 if source else 10
                        )
                    else:
                        assert item["layer"] == layer and item["config"] == last["config"]
                    if source:
                        original = page.request.get(api + resource + "/" + source).json()
                        assert original["config"] == source_config
                    source, source_config = identity, item["config"]
            assert [r["action"] for r in sent] == ["generate", "generate", "start"] * 8
            assert not errors
        finally:
            browser.close()


def test_late_plan_defaults_preserve_manual_simulation_fields(wheel, tmp_path):
    """Hold the real plan request until the operator has edited the still-loading form."""
    with installed_demo(wheel.parents[1], tmp_path) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chromium())
        held = []
        try:
            page = browser.new_page()
            page.route("**/api/studio/plans", lambda route: held.append(route))
            page.goto(url + "#/books?new=1")
            fee = page.locator("input[name=fee_bps]")
            page.locator("input[name=name]").fill("手工回归")
            fee.fill("4.5")
            page.locator("input[name=slippage_bps]").fill("0")
            page.locator("input[name=initial_cash]").fill("1500")
            page.locator("[data-locale]").click()
            page.locator("[data-help-center]").click()
            page.keyboard.press("Escape")
            expect(page.locator("select[name=plan]")).to_be_disabled()
            assert len(held) == 1
            held.pop().continue_()
            expect(page.locator("select[name=plan]")).to_be_enabled()
            expect(fee).to_have_value("4.5")
            expect(page.locator("input[name=slippage_bps]")).to_have_value("0")
            expect(page.locator("input[name=initial_cash]")).to_have_value("1500")
            expect(page.locator("input[name=name]")).to_have_value("手工回归")
            expect(page.locator("input[name=symbols]")).not_to_have_value("")
        finally:
            browser.close()
