"""The shipped skill examples must run in a fresh installed project and Studio."""

import json
import math
import shutil
import subprocess
import sys
import tomllib

from playwright.sync_api import expect

from .test_browser import ROOT, serve_installed


def apply_examples(target):
    manifest = target / "factorlab.toml"
    header = manifest.read_text().split("[source]", maxsplit=1)[0].rstrip()
    declarations = [header]
    for layer, folder, name in (
        ("data", "production", "sample_prices"),
        ("factors", "factors", "intraday_return"),
        ("models", "models", "return_score"),
        ("strategies", "strategies", "top_scores"),
    ):
        asset = ROOT / "skills" / f"factorlab-{layer}" / "assets"
        module = asset / f"{name}.py"
        assert module.is_file(), f"Missing Studio-compatible example for {layer}: {module.name}"
        shutil.copyfile(module, target / folder / module.name)
        declarations.append((asset / "registration.toml").read_text().strip())
    manifest.write_text("\n\n".join(declarations) + "\n")
    for layer, name in (("models", "research"), ("replay", "replay")):
        example = ROOT / "skills" / f"factorlab-{layer}" / "assets" / f"{name}.toml"
        shutil.copyfile(example, target / "configs" / example.name)


def cli(target, *args):
    return json.loads(subprocess.check_output(
        [target / ".venv/bin/factorlab", *args], cwd=target, text=True, timeout=60,
    ))


def test_skill_examples_execute_in_project_studio(wheel, tmp_path):
    target = tmp_path / "layer-skills"
    subprocess.run([sys.executable, "-I", ROOT / "skills/factorlab-init/scripts/create.py",
                    target, "--wheel", wheel, "--offline"], cwd=tmp_path, check=True, timeout=180)
    starter = cli(target, "verify")
    apply_examples(target)
    checked = cli(target, "check")
    assert checked["plugins"] == dict(source=["sample_prices"], factors=["intraday_return"],
                                      models=["return_score"], strategies=["top_scores"])
    run = cli(target, "run")
    assert run["run_id"] != starter["run_id"] and run["fills"] > 0
    assert cli(target, "verify", "--run", run["run_id"]) == run
    releases = run["releases"]
    source, = [sha for key, sha in releases.items() if key.startswith("dataset/sample_prices/")]
    simulation, = [sha for key, sha in releases.items() if key.startswith("simulation/")]
    strategy, = [sha for key, sha in releases.items() if key.startswith("strategy/")]

    with serve_installed(target) as (browser, url):
        page = browser.new_page(viewport={"width": 1440, "height": 970})
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(url)
        expect(page.get_by_text("本地服务在线")).to_be_visible()
        options = page.evaluate("async () => (await fetch('/api/studio/options')).json()")
        assert (options["project_id"], options["run_id"], options["releases"]) == (
            run["project_id"], run["run_id"], releases,
        )
        trace = page.evaluate(
            "async (sha) => (await fetch('/api/trace?release_sha256=' + sha)).json()", simulation,
        )
        assert trace["root"] == simulation and not trace["missing"]
        assert {node["release_sha256"] for node in trace["nodes"] if node["available"]} == set(releases.values())
        assert any(node["release_sha256"] == source and node["name"] == "sample_prices"
                   for node in trace["nodes"])

        for layer, plugin, field, value in (
            ("L2", "intraday_return", "scale", 2),
            ("L3", "return_score", "ridge", 0.1),
            ("L4", "top_scores", "count", 1),
        ):
            page.goto(url + "#/research?new=1&legacy=1")
            page.get_by_label("任务名称").fill(f"Skill {layer}")
            page.get_by_label("研究层级").select_option(layer)
            page.get_by_label("研究插件").select_option(plugin)
            page.get_by_label(field, exact=True).select_option(str(value))
            with page.expect_response(lambda response: response.request.method == "POST"
                                      and response.url.endswith("/api/studio/jobs")) as start:
                page.get_by_role("button", name="启动研究").click()
            assert start.value.ok
            job_id = start.value.json()["run_id"]
            expect(page.locator("main")).to_contain_text("已完成", timeout=30000)
            job = page.evaluate("async (id) => (await fetch('/api/studio/jobs/' + id)).json()", job_id)
            assert job["state"] == "completed"
            assert job["config"]["params"]["plugin"] == plugin
            trial, = job["trials"]
            assert math.isfinite(trial["score"]), job
            assert trial["metrics"]["plugin"] == plugin
            assert trial["metrics"]["params"][field] == value
            assert trial["metrics"]["inputs"] == releases
            assert trial["metrics"]["release_sha256"]

        page.goto(url + "#/books?new=1")
        plan, = page.evaluate("async () => (await fetch('/api/studio/plans')).json()")
        replay = tomllib.loads((target / "configs/replay.toml").read_text())
        assert plan["strategy_sha"] == strategy
        assert all(plan[key] == value for key, value in replay.items())
        with page.expect_response(lambda response: response.request.method == "POST"
                                  and response.url.endswith("/api/studio/books")) as start:
            page.get_by_role("button", name="创建并启动").click()
        assert start.value.ok
        account_id = start.value.json()["account_id"]
        fills_tab = page.get_by_role("tab", name="成交与追溯", exact=False)
        expect(fills_tab).to_be_visible()
        fills_tab.click()
        expect(page.get_by_role("cell", name="买入").first).to_be_visible(timeout=20000)
        book = page.evaluate("async (id) => (await fetch('/api/studio/books/' + id)).json()", account_id)
        assert book["strategy_sha"] == strategy and book["initial_cash"] == replay["initial_cash"]
        assert book["nav_history"]
        fill = book["fills"][0]
        assert fill["row_trace"]["complete"] and fill["fee"] > 0
        assert math.isclose(fill["fee"], fill["quantity"] * fill["fill_price"] * replay["fee_bps"] / 10000)
        assert not errors
