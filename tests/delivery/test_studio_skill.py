"""Run the portable Studio check outside both the skill and framework directories."""

import hashlib
import json
import math
import shutil
import subprocess
import sys

import pytest

from .test_browser import ROOT


@pytest.fixture
def business(wheel, tmp_path):
    target = tmp_path / "业务 project"
    subprocess.run([sys.executable, "-I", ROOT / "skills/factorlab-init/scripts/create.py",
                    target, "--name", "fresh", "--wheel", wheel, "--offline"],
                   cwd=tmp_path, check=True, timeout=180, capture_output=True)
    shutil.copytree(ROOT / "skills/factorlab-studio", tmp_path / "detached")
    return target


def command(project, *args):
    return json.loads(subprocess.check_output(
        [project / ".venv/bin/python", "-I", "-m", "factorlab", *args],
        cwd=project, text=True, timeout=120,
    ))


def run_check(project, *args):
    verifier = project.parent / "detached/scripts/verify_project.py"
    return subprocess.run([sys.executable, "-I", verifier, project, *args],
                          cwd=project.parent, capture_output=True, text=True, timeout=180)


def state(project):
    return {p.relative_to(project): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (project / "artifacts").rglob("*") if p.is_file()}


def error(result, code):
    assert result.returncode == 1 and not result.stdout, result
    failure = json.loads(result.stderr)
    assert failure["error"] == code, failure
    return failure


def test_verify_rechecks_the_source_and_preserves_the_current_run(business):
    # A CLI check and a historical verify still succeed after a bad input edit.
    data = business / "data" / "local.txt"
    data.parent.mkdir()
    data.write_text("1234")
    producer = business / "production/prices.py"
    producer.write_text(producer.read_text().replace(
        "    return DailyData(",
        '    from pathlib import Path\n'
        '    path = Path(__file__).resolve().parents[1] / "data/local.txt"\n'
        '    bars[0]["volume"] = int(path.read_text())\n'
        '    return DailyData(',
    ))
    current = command(business, "run")
    args = ("--strategy", "leaders", "--run", current["run_id"], "--input", "data/local.txt")
    original = state(business)
    data.write_text("-1")
    assert command(business, "check")["plugins"] == current["plugins"]
    assert command(business, "verify") == current
    failed = run_check(business, *args)
    assert failed.returncode == 1 and "INVALID_DAILY_DATA" in failed.stderr, failed
    error(failed, "INVALID_DAILY_DATA")
    data.write_text("9876")
    error(run_check(business, *args), "INPUT_CHANGED")
    data.write_text("PRIVATE_SENTINEL")
    failed = run_check(business, *args)
    error(failed, "SOURCE_FAILED")
    assert "PRIVATE_SENTINEL" not in failed.stderr and str(business) not in failed.stderr
    assert original == state(business)


def test_installed_project_jobs_replay_and_selected_release(business):
    active = command(business, "verify")
    original = state(business)
    result = run_check(business, "--run", active["run_id"], "--strategy", "leaders",
                       "--trial", "L2", "drift", '{"lookback":3}',
                       "--trial", "L3", "trend_score", '{"ridge":0.1}',
                       "--trial", "L4", "leaders", '{"count":1}')
    assert result.returncode == 0 and not result.stderr, result
    receipt = json.loads(result.stdout)
    assert receipt.get("scope") == "published" and receipt["run_id"] == active["run_id"]
    assert receipt["releases"] == active["releases"] and receipt["source"] == "prices"
    assert receipt["features"] == ["factor:drift"] and receipt["signal"] == "model:trend_score"
    assert receipt["strategy"] == "leaders" and receipt["events"] > 0
    assert receipt["fills"] == receipt["traced_fills"] == active["fills"] > 0
    assert receipt["nav_rows"] == receipt["events"]
    assert len(receipt["trials"]) == 6
    assert {(t["layer"], t["plugin"], tuple(t["params"].items())) for t in receipt["trials"]} == {
        ("L2", "drift", (("lookback", n),)) for n in (3, 5)
    } | {
        ("L3", "trend_score", (("ridge", n),)) for n in (0.0, 0.1)
    } | {
        ("L4", "leaders", (("count", n),)) for n in (1, 2)
    }
    assert all(math.isfinite(t["score"]) and len(t["release_sha256"]) == 64 for t in receipt["trials"])
    assert original == state(business)


def test_studio_rejects_a_broken_nondefault_candidate_and_wrong_winner(business):
    manifest = business / "factorlab.toml"
    manifest.write_text(manifest.read_text().replace(
        "lookback = [5, 3, 8]", "lookback = [5, 3, 80]",
    ))
    # 80 days is impossible on a 60-session source. The default still publishes.
    run = command(business, "run")
    original = state(business)
    args = ("--run", run["run_id"], "--strategy", "leaders")
    result = run_check(business, *args, "--trial", "L2", "drift", '{"lookback":80}')
    detail = error(result, "EVALUATION_FAILED")
    assert detail["stage"] == "L2" and detail["plugin"] == "drift"
    error(run_check(business, "--run", run["run_id"], "--strategy", "another"), "WRONG_STRATEGY")
    error(run_check(business, *args, "--trial", "L3", "missing", "{}"), "INVALID_PLUGIN")
    assert original == state(business)


def test_preflight_no_fills_and_bad_paths_never_publish(business, tmp_path):
    original = state(business)
    strategy = business / "strategies/leaders.py"
    strategy.write_text('from factorlab.api import Rule\n\n'
                        'def build():\n    return Rule("leaders", "1.0", lambda visible, params: {}, {})\n')
    manifest = business / "factorlab.toml"
    manifest.write_text(manifest.read_text().replace("search = { count = [2, 1, 3] }", ""))
    args = ("--strategy", "leaders")
    result = run_check(business, *args, "--expect-no-fills")
    assert result.returncode == 0, result
    receipt = json.loads(result.stdout)
    assert receipt.get("scope") == "preflight" and receipt["fills"] == 0
    assert receipt["events"] == receipt["nav_rows"] > 0
    assert any(t["plugin"] == "leaders" and t["params"] == {} for t in receipt["trials"])
    error(run_check(business, *args), "UNEXPECTED_FILLS")
    previous = command(business, "verify")["run_id"]
    error(run_check(business, *args, "--run", previous), "PROJECT_CHANGED")
    (business / "data").mkdir()
    outside = tmp_path / "private.csv"
    outside.write_text("PRIVATE_SENTINEL")
    (business / "data/link.csv").symlink_to(outside)
    for invalid in ("data/link.csv", "data/../../private.csv", str(outside), "factorlab.toml"):
        error(run_check(business, *args, "--input", invalid), "UNSAFE_INPUT")
    assert state(business) == original
