"""End-to-end project, frozen replay and recovery via the CLI contract."""

import contextlib
import fcntl
import hashlib
import io
import json
import shutil

import pytest

from factorlab.__main__ import main
from factorlab.io.artifacts import describe, read_rows
from factorlab.project import load_project
from factorlab.scaffold import create


def command(root, name="run", *args, error=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([name, "--project", str(root), *args])
    assert "PRIVATE_SENTINEL" not in err.getvalue() + out.getvalue()
    assert str(root) not in err.getvalue() + out.getvalue()
    if error:
        assert code == 1 and not out.getvalue(), (code, out.getvalue(), err.getvalue())
        assert json.loads(err.getvalue()) == {"error": error}
        return
    assert code == 0 and not err.getvalue(), err.getvalue()
    return json.loads(out.getvalue())


def update(path, old, new):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def snapshot(base):
    return {p.relative_to(base): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in base.rglob("*") if p.is_file()}


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "alpha"
    create(path)
    return path


@pytest.fixture(scope="module")
def frozen(tmp_path_factory):
    root = tmp_path_factory.mktemp("flow") / "one"
    create(root)
    run = command(root)
    return root, run


def test_price_only_replay_and_exact_versions(project):
    run = command(project)
    assert run["project_id"] == load_project(project).config["project_id"]
    assert run["fills"] > 0 and len(run["run_id"]) == 64
    base = project / "artifacts" / "runs" / run["run_id"]
    paths = {}
    assert len(run["releases"]) == 5
    for key, sha in run["releases"].items():
        path = base / "published" / key
        manifest = describe(path, expected_sha=sha)
        paths[manifest["kind"]] = path
        assert all(x["release_sha256"] in run["releases"].values() for x in manifest["inputs"])
    assert set(paths) == {"dataset", "factor", "model", "strategy", "simulation"}
    assert len(describe(paths["simulation"])["roots"]) == 1
    assert [r["name"] for r in read_rows(paths["factor"], "factor_def")] == ["drift"]
    assert {r["plugin"] for r in read_rows(paths["model"], "trial")} == {"trend_score"}
    estimates = read_rows(paths["model"], "prediction")
    assert len(estimates) == (12 + 14) * 4
    assert all(r["fit_through"] < r["signal_at"] and r["is_oos"] for r in estimates)
    assert {r["purpose"] for r in read_rows(paths["strategy"], "replay_ref")} == {"search", "decision"}
    entry, = read_rows(paths["simulation"], "replay")
    request, report = json.loads(entry["request"]), json.loads(entry["report"])
    assert len(report["fills"]) == run["fills"]
    for fill in report["fills"]:
        assert any(t["at"] < fill["at"] and t["target_id"] == fill["target_id"] for t in request["targets"])
    assert list((base / "slices").rglob("*.parquet"))
    before = snapshot(project / "artifacts")
    assert command(project, "verify") == command(project) == run
    assert snapshot(project / "artifacts") == before


def test_immutable_history_and_reuse_after_source_changes(frozen, tmp_path):
    root, original = frozen
    project = tmp_path / "copied"
    shutil.copytree(root, project)
    path = project / "configs/replay.toml"
    update(path, "fee_bps = 3", "fee_bps = 4")
    another = command(project)
    assert original["run_id"] != another["run_id"]
    assert command(project, "verify", "--run", original["run_id"]) == original
    assert command(project, "verify") == another
    update(path, "fee_bps = 4", "fee_bps = 3")
    assert command(project) == original
    (project / "models/regression.py").write_text('raise SystemExit("PRIVATE_SENTINEL")')
    command(project, error="PLUGIN_LOAD_FAILED")
    assert command(project, "verify") == original


@pytest.mark.parametrize("target", ["receipt", "manifest", "database", "foreign", "slice", "link"])
def test_corruption_or_extra_release_blocks_verification_and_reuse(frozen, tmp_path, target):
    original, run = frozen
    root = tmp_path / "copied"
    shutil.copytree(original, root)
    base = root / "artifacts/runs" / run["run_id"]
    files = {"receipt": base / "receipt.json", "manifest": next(base.rglob("manifest.json")),
             "database": next(base.rglob("artifact.sqlite")), "slice": next(base.rglob("*.parquet"))}
    if target == "foreign":
        path = base / "published/dataset/fake/1"
        path.mkdir(parents=True)
        (path / "manifest.json").write_text("{}")
    elif target == "link":
        files["database"].unlink()
        files["database"].symlink_to(original / files["database"].relative_to(root))
    else:
        files[target].write_bytes(b"corrupt")
    before = snapshot(root / "artifacts")
    command(root, "verify", error="RUN_CORRUPT")
    command(root, error="RUN_CORRUPT")
    assert snapshot(root / "artifacts") == before


@pytest.mark.parametrize(("file", "old", "new", "error"), [
    ("production/prices.py", "return DailyData", "raise ValueError('PRIVATE_SENTINEL')\n    return DailyData", "SOURCE_FAILED"),
    ("production/prices.py", "execution_open=price", "execution_open=-1", "INVALID_DAILY_DATA"),
    ("configs/research.toml", "decision_end = 55", "decision_end = 79", "INSUFFICIENT_SESSIONS"),
    ("configs/replay.toml", 'benchmark = "A"', 'benchmark = "GONE"', "INVALID_BENCHMARK"),
    ("factors/drift.py", '("bars", "membership"', '("bars", "membership", "reports"', "MISSING_REQUIRED_INPUT"),
    ("factors/drift.py", "rows = []", "print('PRIVATE_SENTINEL')\n    raise RuntimeError('PRIVATE_SENTINEL')", "MINING_FAILED"),
    ("models/regression.py", "return result", "return []", "TRAINING_FAILED"),
    ("strategies/leaders.py", "count = params", "raise ValueError('PRIVATE_SENTINEL')\n    count = params", "STRATEGY_FAILED"),
])
def test_failed_new_run_preserves_last_snapshot(frozen, tmp_path, file, old, new, error):
    original, run = frozen
    root = tmp_path / "local"
    shutil.copytree(original, root)
    old_files = snapshot(root / "artifacts")
    update(root / file, old, new)
    command(root, error=error)
    assert command(root, "verify") == run
    assert snapshot(root / "artifacts") == old_files
    assert [p.name for p in (root / "artifacts/runs").iterdir()] == [run["run_id"]]


def test_no_project_fallback_or_path_traversal(project, tmp_path):
    command(project, "verify", error="NO_RUN")
    assert not (project / "artifacts").exists()
    command(project, "verify", "--run", "../bad", error="INVALID_RUN_ID")
    (project / "artifacts").symlink_to(tmp_path, target_is_directory=True)
    command(project, error="UNSAFE_PROJECT_PATH")
    command(project, "verify", error="UNSAFE_PROJECT_PATH")


def test_index_binding_and_writer_lock(frozen, tmp_path):
    original, run = frozen
    root = tmp_path / "b"
    create(root)
    shutil.copytree(original / "artifacts", root / "artifacts")
    command(root, "verify", error="RUN_CORRUPT")
    command(root, error="RUN_CORRUPT")
    with (original / "artifacts/run.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        command(original, error="RUN_BUSY")
    command(original, "verify", "--run", "0" * 64, error="RUN_NOT_FOUND")
