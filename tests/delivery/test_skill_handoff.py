"""A file-backed multi-feature project must be usable in an independently running Studio."""

import json
import shutil

from playwright.sync_api import expect

from .test_browser import ROOT, serve_installed
from .test_layer_skills_browser import apply_examples, cli
from .test_skill_daily_csv import ASSETS, install_source, write_prices, write_table
from .test_studio_skill import business, run_check, state


def test_csv_features_and_selected_parameters_in_a_running_studio(business):
    original = cli(business, "verify")
    apply_examples(business)
    install_source(business)
    bars = write_prices(business / "data")
    # A separate reports release is valid even when the selected factors use prices only.
    write_table(business / "data", "reports", [
        dict(sid="A", period_end="2024-12-31T00:00:00Z",
             available_at="2025-01-27T16:00:00Z", net_profit=9500.0),
    ])
    factors = ROOT / "skills/factorlab-factors/assets"
    shutil.copyfile(factors / "momentum.py", business / "factors/momentum.py")
    manifest = business / "factorlab.toml"
    registration = (ASSETS / "csv_registration.toml").read_text()
    manifest.write_text(manifest.read_text().replace((ASSETS / "registration.toml").read_text(),
                                                       registration)
                        + "\n" + (factors / "momentum.toml").read_text())
    research = ROOT / "skills/factorlab-models/assets/research_multi.toml"
    (business / "configs/research.toml").write_text(research.read_text().replace("seed = 7", "seed = 31"))
    run = cli(business, "run")
    assert run["plugins"]["source"] == ["csv_daily"] and len(run["releases"]) == 6
    assert cli(business, "verify", "--run", original["run_id"]) == original
    inputs = [part for name in ("sessions", "membership", "bars", "reports")
              for part in ("--input", f"data/{name}.csv")]
    with serve_installed(business) as (browser, url):
        page = browser.new_page()
        page.goto(url + "#/research?new=1&legacy=1")
        page.get_by_label("研究插件").select_option("momentum")
        page.get_by_label("lookback", exact=True).select_option("5")
        page.get_by_label("任务名称").fill("CSV 双特征")
        page.get_by_role("button", name="启动研究").click()
        expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
        before = state(business)
        result = run_check(business, "--strategy", "top_scores", "--run", run["run_id"], *inputs,
                           "--trial", "L2", "momentum", '{"lookback":5}',
                           "--trial", "L3", "return_score", '{"ridge":0.1}',
                           "--trial", "L4", "top_scores", '{"count":1}')
        assert result.returncode == 0, result
        assert state(business) == before
        page.reload()
        expect(page.locator("main")).to_contain_text("CSV 双特征")
        job, = page.evaluate("async () => (await fetch('/api/studio/jobs')).json()")
        assert job["state"] == "completed" and job["config"]["params"]["plugin"] == "momentum"
        assert page.evaluate("async () => (await fetch('/api/studio/books')).json()") == []
        page.close()
    receipt = json.loads(result.stdout)
    assert receipt.get("data_rows") == {"sessions": 60, "membership": 4, "bars": len(bars),
                                         "execution": 239, "reports": 1}
    assert receipt["source_sha256"] == run["source_sha256"]
    assert receipt["features"] == ["factor:intraday_return", "factor:momentum"]
    assert receipt["signal"] == "model:return_score" and receipt["strategy"] == "top_scores"
    assert receipt["traced_fills"] == run["fills"] > 0 and len(receipt["trials"]) == 7
    assert all(t["seed"] == 31 for t in receipt["trials"])
    assert {t["plugin"] for t in receipt["trials"]} == {
        "intraday_return", "momentum", "return_score", "top_scores",
    }
