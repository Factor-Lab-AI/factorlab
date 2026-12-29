"""Direct contract checks in addition to installed/subprocess error scenarios."""
from datetime import datetime, timezone
import shutil

import pytest

from factorlab import runs, workflow
from factorlab.io.artifacts import Table, describe, publish
from factorlab.jobs.registry import check_parameters
from factorlab.project import load_project, safe
from factorlab.scaffold import ProjectError, create
from factorlab.six import studio
from factorlab.six.books_daily import daily_day
from factorlab.web.six.artifacts import load_catalog
from factorlab.web.six.errors import SixError


@pytest.fixture
def project(tmp_path):
    target = tmp_path / "business"
    create(target)
    return target


@pytest.mark.parametrize("file,before,after,reason", [
    ("factorlab.toml", "factorlab.project/1", "old", "UNSUPPORTED_PROTOCOL"),
    ("factorlab.toml", "project_id", "foreign", "INVALID_CONFIG"),
    ("factorlab.toml", "[[factors]]", "[factors]", "INVALID_REGISTRATION"),
    ("factorlab.toml", 'module = "drift"', 'module = "absent"', "PLUGIN_NOT_FOUND"),
    ("factorlab.toml", 'module = "drift"', 'module = "../drift"', "INVALID_REGISTRATION"),
    ("factorlab.toml", "[[models]]", '[[factors]]\nid="drift"\nversion="1"\nmodule="drift"\n[[models]]',
     "DUPLICATE_PLUGIN"),
    ("pyproject.toml", "dependencies =", "old =", "FRAMEWORK_MISMATCH"),
    ("configs/research.toml", "warmup = 5", "warmup = 0", "INVALID_RESEARCH"),
    ("configs/replay.toml", "initial_cash = 100000.0", "initial_cash = 0", "INVALID_REPLAY"),
    ("configs/replay.toml", "initial_cash", "[]", "INVALID_CONFIG"),
    ("models/regression.py", "def build()", "def build(needed)", "PLUGIN_LOAD_FAILED"),
    ("models/regression.py", "trend_score", "other", "PLUGIN_MISMATCH"),
    ("strategies/leaders.py", "def decide(visible: list[dict], params: dict)", "def decide()", "INVALID_PLUGIN"),
])
def test_reject_before_execution(project, file, before, after, reason):
    path = project / file
    assert before in path.read_text()
    path.write_text(path.read_text().replace(before, after))
    with pytest.raises(ProjectError, match=reason):
        load_project(project)
    assert not (project / "artifacts").exists()


def test_bad_roots_and_missing_configuration(project, tmp_path):
    link = tmp_path / "alias"
    link.symlink_to(project)
    with pytest.raises(ProjectError, match="UNSAFE_PROJECT_PATH"):
        load_project(link)
    for key in ("", "..", "dir/file", "dir\\file"):
        with pytest.raises(ProjectError, match="UNSAFE_PROJECT_PATH"):
            safe(project, key)
    (project / "configs/replay.toml").unlink()
    with pytest.raises(ProjectError, match="INVALID_CONFIG"):
        load_project(project)


def test_invalid_input_is_not_a_cache_key(project):
    path = project / "production/prices.py"
    path.write_text(path.read_text().replace("1000 + index", 'float("nan") + index'))
    with pytest.raises(ProjectError, match="INVALID_DAILY_DATA"):
        runs.execute(load_project(project))
    assert not (project / "artifacts/current.json").exists()


@pytest.mark.parametrize("data", ["{}", "null", '{"project_id":1}', "invalid", "[]"])
def test_damaged_history_is_preserved(project, data):
    index = project / "artifacts/current.json"
    index.parent.mkdir()
    index.write_text(data)
    with pytest.raises(ProjectError, match="RUN_CORRUPT"):
        runs.execute(load_project(project))
    assert index.read_text() == data


@pytest.mark.parametrize("scenario", ["directory", "file", "key", "pin", "name"])
def test_catalog_requires_a_verified_local_identity(tmp_path, scenario):
    base = tmp_path / "releases"
    path = publish(base, kind="dataset", name="test", version="one",
                   tables={"bars": Table({"sid":"text"},["sid"],[{"sid":"A"}])})
    key, pin = "dataset/test/one", describe(path)["release_sha256"]
    if scenario == "directory":
        base.rename(tmp_path / "outside")
        base.symlink_to(tmp_path / "outside")
    elif scenario == "file":
        doc = path / "manifest.json"
        doc.rename(tmp_path / "out")
        doc.symlink_to(tmp_path / "out")
    elif scenario == "key":
        key = "dataset/../one"
    elif scenario == "name":
        shutil.copytree(path, path.parent / "other")
        key = "dataset/test/other"
    else:
        pin = "a" * 64
    with pytest.raises(SixError) as failure:
        load_catalog(base, {key:pin})
    assert failure.value.code == "ARTIFACT_UNAVAILABLE"


def test_parameter_budget_and_failure_scope(project):
    options = {"catalog": load_project(project).catalog()}
    config = {"dataset":"project","params":{"plugin":"drift"},"layer":"L2",
              "generations":1,"iterations":2,"candidates":2,"budget":4}
    with pytest.raises(ValueError, match="SEARCH_SPACE_EXHAUSTED"):
        check_parameters(config, config["params"], options)
    check_parameters(dict(config, budget=3), config["params"], options)
    with pytest.raises(ProjectError, match="DEPENDENCY_MISSING"):
        with workflow._stage("MINING_FAILED"):
            raise ImportError("PRIVATE_SENTINEL")


def test_other_exchange_calendar_is_resolved(monkeypatch):
    import exchange_calendars

    calls = []
    class Calendar:
        def is_session(self, day):
            calls.append(day)
            return True

    def lookup(name):
        assert name == "LAB"
        return Calendar()

    monkeypatch.setattr(exchange_calendars, "get_calendar", lookup)
    now = datetime(2025, 3, 27, 15, tzinfo=timezone.utc)
    assert daily_day("2025-03-26", now, None, calendar_name="LAB") == "2025-03-27"
    assert calls == ["2025-03-27"]


def test_assets_resolve_in_wheel_then_dev_tree_only(tmp_path, monkeypatch):
    module = tmp_path / "factorlab/six/studio.py"
    monkeypatch.setattr(studio, "__file__", str(module))
    with pytest.raises(ProjectError, match="STUDIO_ASSETS_MISSING"):
        studio._dist()
    dev = tmp_path / "frontend/dist"
    packaged = tmp_path / "factorlab/web/studio_dist"
    (tmp_path / "pyproject.toml").touch()
    for path in (dev, packaged):
        path.mkdir(parents=True)
        (path / "index.html").touch()
        assert studio._dist() == path
