"""Exercise the installed designer, search and trace UI with a controlled local channel."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import expect

from .test_browser import ROOT, fit_window, serve_installed


def design_channel(folder: Path):
    output = folder / "reply.json"
    calls = folder / "attempts"
    script = folder / "design"
    script.write_text(f"""#!{sys.executable}
import json, sys
request = json.load(sys.stdin)
with open({str(calls)!r}, "a") as log:
    print(request["skill"]["name"], file=log)
print(open({str(output)!r}).read())
""")
    script.chmod(0o700)
    config = folder / "channels.json"
    config.write_text(
        json.dumps(
            {
                "commands": [
                    {
                        "provider": "LAB",
                        "name": "Design",
                        "executable": str(script),
                        "args": ["{model}", "{effort}"],
                        "timeout_s": 8,
                        "models": [{"id": "unit", "efforts": ["high", "low"]}],
                    }
                ]
            }
        )
    )
    return output, calls, {"FACTORLAB_CHANNELS_FILE": str(config)}


def posted(response):
    return response.request.method == "POST" and response.url.endswith("/studio/hypotheses")


def test_designer_trace_failure_and_two_candidate_search(wheel, tmp_path):
    root = tmp_path / "lab"
    subprocess.run(
        [
            sys.executable,
            "-I",
            ROOT / "skills/factorlab-init/scripts/create.py",
            root,
            "--wheel",
            wheel,
            "--offline",
        ],
        cwd=tmp_path,
        check=True,
        timeout=210,
    )
    output, calls, settings = design_channel(tmp_path)
    output.write_text('{"spec":{"operator":"PRIVATE_SENTINEL"}}')
    with serve_installed(root, **settings) as (browser, url):
        page = browser.new_page(viewport={"width": 1440, "height": 920})
        faults = []
        page.on("pageerror", lambda err: faults.append(str(err)))
        page.set_default_timeout(10000)
        new = url + "#/research?new=1"
        page.goto(new)
        expect(page.locator('[data-plugin-mode="generate"]')).to_have_attribute(
            "aria-pressed", "true"
        )
        expect(page.get_by_label("研究插件", exact=True)).to_have_count(0)
        page.get_by_label("研究层级", exact=True).select_option("L2")
        page.locator(".model-trigger").click()
        page.locator('[data-provider="LAB"]').click()
        page.locator('[data-model-key="LAB::unit"]').click()
        field = page.locator("#design-hypothesis")
        field.fill("测试滚动窗口收益，候选为三日和五日")
        assert not calls.exists()
        with page.expect_response(posted) as rejected:
            field.press("Enter")
        response = rejected.value
        assert response.status == 422
        assert response.headers["x-error-code"] == "HYPOTHESIS_SPEC_INVALID"
        tid = response.headers["x-trace-id"]
        expect(page.locator("[data-design-error]")).to_be_visible()
        expect(page.locator("[data-incident]")).to_have_attribute(
            "href", f"#/records?trace_id={tid}"
        )
        # Open the incident immediately, without waiting for the browser's batch timer.
        page.locator("[data-incident]").click()
        expect(page.locator("[data-diag-trace]")).to_have_value(tid)
        expect(page.locator("[data-diag-timeline]")).to_contain_text("HYPOTHESIS_SPEC_INVALID")
        expect(page.locator("[data-diag-trace-component]")).to_have_count(3)
        expect(page.locator("body")).not_to_contain_text("PRIVATE_SENTINEL")
        page.locator("[data-diag-component]").select_option("model")
        page.locator("[data-diag-submit]").click()
        expect(page.locator("[data-diag-row]")).to_have_count(2)
        page.locator("[data-diag-reset]").click()
        page.set_viewport_size({"width": 390, "height": 844})
        expect(page.locator("[data-diag-trace]")).to_have_value("")
        fit_window(page)
        page.goto(new)
        page.get_by_label("研究层级", exact=True).select_option("L2")
        expect(page.locator(".model-trigger")).to_contain_text("unit")
        field.fill("测试滚动窗口收益，候选为三日和五日")
        output.write_text(
            json.dumps(
                {
                    "spec": {
                        "operator": "price_return",
                        "version": 1,
                        "metric": "mean_rank_ic",
                        "params": {"lookback": 3, "direction": 1},
                        "choices": {"lookback": [3, 5]},
                    }
                }
            )
        )
        with page.expect_response(posted) as preview:
            page.locator("[data-design-generate]").click()
        assert preview.value.ok
        view = preview.value.json()["preview"]
        expect(page.locator("[data-design-preview]")).to_contain_text(view["plugin"]["id"])
        fit_window(page)
        start = page.get_by_role("button", name="启动研究", exact=True)
        start.click()
        confirm = page.locator(".start-confirm")
        confirm.get_by_role("button", name="取消", exact=True).click()
        assert page.request.get(url.split("/studio/")[0] + "/api/studio/jobs").json() == []
        start.click()
        with page.expect_response(posted) as launched:
            confirm.get_by_role("button", name="确认启动", exact=True).click()
        assert launched.value.ok
        rid = launched.value.json()["run_id"]
        expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
        job = page.request.get(url.split("/studio/")[0] + "/api/studio/jobs/" + rid).json()
        assert job["config"]["params"]["plugin"] == view["plugin"]["id"]
        assert job["completed"] == 2
        assert not faults
    assert calls.read_text().splitlines() == ["factorlab-factors"] * 2
    logs = b"".join(f.read_bytes() for f in (root / "artifacts/logs").glob("*.jsonl"))
    assert not any(s in logs for s in (b"PRIVATE_SENTINEL", "测试滚动窗口收益".encode()))
