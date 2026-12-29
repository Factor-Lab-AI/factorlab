"""Synthetic, isolated tooling tests. No FactorLab services or data."""

import json
from pathlib import Path

import pytest

from tools import tdd

ROOT = Path(__file__).resolve().parents[3]
TEST = Path("tests/factorlab/unit/test_example.py")
CODE = Path("factorlab/example.py")
DIR = Path("var/qa/tdd/demo")
START = ["--test", str(TEST), "--case", "test_double"]
BODY = "from factorlab.example import double\ndef test_double():\n    assert double(2)==4\n"


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    TEST.parent.mkdir(parents=True)
    CODE.parent.mkdir()
    (CODE.parent / "__init__.py").touch()
    CODE.write_text("def double(x): return x\n")


def step(phase, *args, ok=True, cycle="demo"):
    try:
        result = tdd.main([phase, cycle, *args])
    except SystemExit as error:
        result = error.code
    assert result == (0 if ok else 1)


def red():
    step("begin", *START)
    TEST.write_text(BODY)
    step("red")


def phase(name):
    return json.loads((DIR / name / "stage.json").read_text())


def test_end_to_end():
    red()
    assert phase("red")["exit"] == 1
    assert "assert 2 == 4" in (DIR / "red" / "run.log").read_text()
    assert phase("red")["argv"] and phase("red")["started"] <= phase("red")["ended"]
    step("begin", *START, ok=False)
    step("red", ok=False)
    step("refactor", ok=False)
    step("verify", ok=False)
    step("green", ok=False)
    CODE.write_text("def double(x): return x+x\n")
    step("green")
    step("refactor")
    assert phase("refactor")["refactored"] is False
    step("verify")
    assert set(phase("refactor")["delta"]) == {str(TEST), str(CODE)}
    CODE.unlink()
    step("verify", ok=False)
    step("verify", "--archived")
    (DIR / "red" / "run.log").write_text("changed")
    step("verify", "--archived", ok=False)


def test_changed_test_and_frozen_sources():
    red()
    CODE.write_text("def double(x): return x+x\n")
    TEST.write_text(BODY.replace("==4", "==2"))
    step("green", ok=False)
    TEST.write_text(BODY)
    step("green")
    CODE.write_text("def double(x): return 2*x\n")
    assert tdd.main(["refactor", "demo"]) == 1
    assert not (DIR / "refactor").exists()
    step("refactor", "--refactor-note", "  ", ok=False)
    note = "Equivalent integer multiplication in place of addition"
    step("refactor", "--refactor-note", note)
    assert phase("refactor")["refactored"]
    assert phase("refactor")["refactor_delta"] == [str(CODE)]
    assert phase("refactor")["refactor_note"] == note
    step("verify")
    step("begin", *START, cycle="second")
    step("red", cycle="second", ok=False)
    step("verify")
    (DIR / "begin" / "stage.json").write_text("{}")
    step("verify", ok=False)


@pytest.mark.parametrize(
    "source",
    [
        "",
        "import missing_package_85458013",
        "def test_double(): pass",
        "def test_double(): raise ImportError('dependency')",
        "def test_other(): assert False",
        "import pytest\ndef test_double(): pytest.skip()",
    ],
)
def test_invalid_red(source):
    step("begin", *START)
    TEST.write_text(source)
    step("red", ok=False)
    assert not (DIR / "red").exists()
    assert list(DIR.glob("attempt-*/run.log"))


def test_drift_before_red_and_in_runner():
    step("red", ok=False)
    step("green", ok=False)
    step("begin", *START)
    TEST.write_text(BODY)
    other = Path("tools/other.py")
    other.parent.mkdir()
    other.write_text("x=1")
    step("red", ok=False)
    other.unlink()
    CODE.rename(CODE.with_name("renamed.py"))
    step("red", ok=False)
    CODE.with_name("renamed.py").rename(CODE)
    TEST.write_text(
        "from pathlib import Path\nPath('factorlab/example.py').write_text('')\ndef test_double(): assert False"
    )
    step("red", ok=False)
    assert not (DIR / "red").exists()


@pytest.mark.parametrize("name", ["..", "../test", "/tmp/x", "test;echo", "a/b", ""])
def test_unsafe_id(name):
    step("begin", *START, cycle=name, ok=False)


@pytest.mark.parametrize(
    "path",
    [
        "../test.py",
        "tests/factorlab/../../rsi/test_engine.py",
        "/tmp/test.py",
        "factorlab/example.py",
        "tests/factorlab/unit/example.py",
    ],
)
def test_unsafe_test(path):
    step("begin", "--test", path, "--case", "test_double", ok=False)


def test_symlinks():
    Path("var").symlink_to(CODE.parent)
    step("begin", *START, ok=False)
    assert not Path("factorlab/qa").exists()
    Path("var").unlink()
    TEST.symlink_to(CODE.absolute())
    step("begin", *START, ok=False)


def test_missing_evidence():
    red()
    (DIR / "red" / "junit.xml").unlink()
    CODE.write_text("def double(x): return x+x\n")
    step("green", ok=False)
    assert not (DIR / "green").exists()


def test_history(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    assert tdd.main(["history"]) == 0
    entry = json.loads(capsys.readouterr().out)["records"]
    assert len(entry) == len({item["id"] for item in entry})
    original = next(r for r in entry if r["id"] == "FL-STANDALONE-TDD-001")
    assert original["baseline_sha256"].startswith("511a40f9")
    assert set(original["scopes"]) == {"skill", "trials"}
    assert all(scope["original"] for scope in original["scopes"].values())
    assert original["delivery"] == "FAIL"
    if original["status"] == "pending_owner":
        assert original["decision"] is None


def test_file_selection_and_freeze():
    CODE.with_name("other.py").write_text("a=1")
    Path("frontend/src").mkdir(parents=True)
    Path("frontend/src/App.vue").write_text("<div/>")
    Path("frontend/pnpm-lock.yaml").write_text("lockfileVersion: 9")
    red()
    assert {
        "frontend/src/App.vue",
        "frontend/pnpm-lock.yaml",
        "factorlab/other.py",
    } <= phase("begin")["files"].keys()
    old = phase("begin")["files"][str(CODE)]
    (DIR / "objects" / old).write_text("tamper")
    step("green", ok=False)


def test_reject_nonassertions_and_skips(tmp_path):
    for fragment in ('<failure type="ReferenceError"/>', "<skipped/>", "<error/>", ""):
        path = tmp_path / "junit.xml"
        path.write_text(
            f'<testsuites><testsuite><testcase name="bad">{fragment}</testcase></testsuite></testsuites>'
        )
        with pytest.raises(ValueError):
            tdd.cases(path, 1, "bad")
    path.write_text(
        '<testsuites><testsuite><testcase name="doubles"><failure type="AssertionError"/></testcase></testsuite></testsuites>'
    )
    assert tdd.cases(path, 1, "doubles")


def test_final_record_and_input_tampering():
    red()
    CODE.write_text("def double(x): return x+x\n")
    step("green")
    step("refactor")
    record = phase("refactor")
    record["refactored"] = True
    record["delta"] = []
    (DIR / "refactor" / "stage.json").write_text(json.dumps(record))
    step("verify", ok=False)


def test_ignored_sql_and_changed_configuration():
    import subprocess

    subprocess.run(["git", "init", "--template=", "-q"], check=True)
    Path(".gitignore").write_text("*.sql\n")
    schema = CODE.with_name("schema.sql")
    schema.write_text("SELECT 1")
    subprocess.run(["git", "check-ignore", "-q", str(schema)], check=True)
    assert not subprocess.check_output(["git", "ls-files"])
    CODE.write_text("def double(x): return -x\n")
    red()
    assert str(schema) in phase("begin")["files"]
    CODE.write_text("def double(x): return x+x\n")
    Path("pyproject.toml").write_text("[tool.pytest.ini_options]\n")
    step("green", ok=False)
    Path("pyproject.toml").unlink()
    step("green")
    Path("tests/factorlab/conftest.py").write_text("# different test environment")
    step("refactor", ok=False)


def test_early_timestamp_change_and_recovered_attempt():
    red()
    CODE.write_text("def double(x): return x+x\n")
    partial = DIR / "attempt-interrupted"
    partial.mkdir()
    (partial / "run.log").write_text("interrupted")
    step("green")
    assert (partial / "run.log").read_text() == "interrupted"
    record = phase("green")
    record["started"] = "2000-01-01T00:00:00+00:00"
    (DIR / "green" / "stage.json").write_text(json.dumps(record))
    step("refactor", ok=False)


def test_actual_lock_and_staged_symlink():
    import fcntl

    step("begin", *START)
    TEST.write_text(BODY)
    with (DIR / ".lock").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        step("red", ok=False)
    assert not (DIR / "red").exists()
    (DIR / "red").symlink_to(CODE.parent.absolute())
    step("red", ok=False)
    assert not (CODE.parent / "run.log").exists()


def test_archived_without_runtime_lock(monkeypatch):
    import shutil

    red()
    CODE.write_text("def double(x): return x+x\n")
    step("green")
    step("refactor")
    assert phase("refactor").get("refactor_delta") == []
    archive = Path("archive")
    shutil.copytree(
        DIR, archive / DIR, ignore=shutil.ignore_patterns(".lock", "attempt-*")
    )
    monkeypatch.chdir(archive)
    step("verify", "--archived")
    step("verify", ok=False)
    assert not (DIR / ".lock").exists()


def test_retry_incomplete_begin():
    unsafe = CODE.with_name("partial.py")
    unsafe.symlink_to(CODE.absolute())
    step("begin", *START, ok=False)
    assert not (DIR / "begin").exists()
    unsafe.unlink()
    step("begin", *START)
    first = (DIR / "begin" / "stage.json").read_bytes()
    step("begin", *START, ok=False)
    assert (DIR / "begin" / "stage.json").read_bytes() == first


def test_recover_before_lock_or_during_snapshot():
    DIR.mkdir(parents=True)
    step("begin", *START)
    second = DIR.with_name("stage2")
    (second / "objects").mkdir(parents=True)
    (second / ".lock").touch()
    (second / "objects" / "incomplete").write_text("old")
    step("begin", *START, cycle="stage2")
    assert (second / "objects" / "incomplete").read_text() == "old"


def test_declared_inputs_bound_through_verify():
    inputs = ["configs/sample.toml", "examples/factorlab/test/values.csv"]
    for name in inputs:
        path = Path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("v=2")
    step("begin", *START, "--input", inputs[0], "--input", inputs[1])
    TEST.write_text(BODY)
    step("red")
    assert set(phase("red")["files"]) > set(inputs)
    CODE.write_text("def double(x): return x+x\n")
    Path(inputs[0]).write_text("v=3")
    step("green", ok=False)
    Path(inputs[0]).write_text("v=2")
    step("green")
    Path(inputs[1]).unlink()
    step("refactor", ok=False)
    Path(inputs[1]).write_text("v=2")
    step("refactor")
    step("verify")
    Path(inputs[1]).write_text("v=4")
    step("verify", ok=False)
    step("verify", "--archived")


@pytest.mark.parametrize(
    "name",
    [
        "configs/../secret.json",
        "configs/missing.json",
        "var/qa/tdd/begin.json",
        "secrets.txt",
        "configs/.env",
    ],
)
def test_forbidden_input(name):
    step("begin", *START, "--input", name, ok=False)


def test_runtime_message_cannot_open_red():
    CODE.write_text(
        "def double(x): raise RuntimeError('runner failed\\nassert fake detail')\n"
    )
    step("begin", *START)
    TEST.write_text(
        "from factorlab.example import double\ndef test_double():\n    double(2)\n"
    )
    step("red", ok=False)
    assert not (DIR / "red").exists()
    assert "RuntimeError" in next(DIR.glob("attempt-*/junit.xml")).read_text()
    CODE.write_text("def double(x): return x+x\n")
    step("green", ok=False)
    step("refactor", ok=False)
    step("verify", ok=False)
    step("verify", "--archived", ok=False)


@pytest.mark.parametrize(
    "failure",
    [
        '<failure type="TypeError" message="assert missing">demo.py:3: AssertionError</failure>',
        '<failure message="AssertionError">demo.py:3: ValueError</failure>',
        '<failure message="assert failure">demo.py:3: AssertionErrorSubclass</failure>',
        '<failure message="assert fake"/>',
    ],
)
def test_failure_message_is_not_exception_identity(tmp_path, failure):
    xml = tmp_path / "test.xml"
    xml.write_text(
        f'<testsuite><testcase name="double">{failure}</testcase></testsuite>'
    )
    try:
        tdd.cases(xml, 1, "double")
    except ValueError:
        return
    assert False, "wrong or missing exception type must block a red stage"
