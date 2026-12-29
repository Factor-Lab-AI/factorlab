"""Use actual pytest failure locations, including errors before the behavior under test."""

import json
from pathlib import Path

import pytest

from tools import tdd

TEST = Path("tests/factorlab/unit/test_rollback.py")
DELIVERY = Path("tests/delivery/test_rollback.py")
SKILL = Path("skills/factorlab-init/scripts/create.py")
CYCLE = Path("var/qa/tdd/rollback")
SOURCE = (
    "from pathlib import Path\n"
    "def create():\n"
    "    assert Path('skills/factorlab-init/scripts/create.py').is_file()\n"
    "    return 'residual'\n"
    "def test_rollback():\n"
    "    assert create() == 'empty'\n"
)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    for target in (TEST, DELIVERY, SKILL):
        target.parent.mkdir(parents=True)


def step(phase, *args):
    try:
        return tdd.main([phase, "rollback", *args])
    except SystemExit as error:
        return error.code


def begin(*args, test=TEST, case="test_rollback"):
    return step("begin", "--test", str(test), "--case", case, *args)


def test_helper_assertion_is_not_the_named_behavior(capsys):
    assert begin() == 0
    TEST.write_text(SOURCE)
    assert step("red") == 1
    assert "target assertion" in capsys.readouterr().err
    assert not (CYCLE / "red").exists()
    assert "is_file" in next(CYCLE.glob("attempt-*/run.log")).read_text()
    assert step("green") == 1


@pytest.mark.parametrize("source", [
    "def test_rollback():\n    assert False\n    assert 1 == 2\n",
    "def test_rollback():\n    assert False; assert 1 == 2\n",
    "def test_rollback():\n    def helper(): assert False\n    helper()\n",
    "class TestA:\n    def test_rollback(self): assert False\n"
    "class TestB:\n    def test_rollback(self): assert True\n",
])
def test_ambiguous_or_nested_assertion_requires_a_precise_site(source):
    assert begin() == 0
    TEST.write_text(source)
    assert step("red") == 1
    assert not (CYCLE / "red").exists()


@pytest.mark.parametrize("line", [1, 3, 4])
def test_selected_assertion_must_be_reached(line):
    assert begin("--assert-line", str(line)) == 0
    TEST.write_text("def test_rollback():\n    assert False\n    assert 1 == 2\n")
    assert step("red") == 1
    assert not (CYCLE / "red").exists()


@pytest.mark.parametrize("line", [0, -1])
def test_invalid_line_at_begin(line):
    assert begin("--assert-line", str(line)) == 1
    assert not CYCLE.exists()


def test_delivery_and_skill_cycle(capsys):
    SKILL.write_text("residual")
    assert begin("--assert-line", "5", test=DELIVERY, case="test_rollback[empty]") == 0
    DELIVERY.write_text(
        "import pytest, pathlib\n"
        "@pytest.mark.parametrize('value', ['empty'])\n"
        "def test_rollback(value):\n"
        "    assert value\n"
        f"    assert pathlib.Path('{SKILL}').read_text() == value\n"
    )
    assert step("red") == 0
    SKILL.write_text("empty")
    assert step("green") == 0
    assert step("refactor") == 0
    capsys.readouterr()
    assert step("verify") == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["assert_line"] == 5
    assert set(verified["delta"]) == {str(SKILL), str(DELIVERY)}
    SKILL.write_text("changed")
    DELIVERY.unlink()
    assert step("verify") == 1
    assert step("verify", "--archived") == 0


def test_standalone_delivery_inputs_are_covered():
    required = {str(SKILL), str(DELIVERY), "scripts/build.py", "tests/delivery/conftest.py",
                "skills/factorlab-init/SKILL.md", "skills/factorlab-init/agents/openai.yaml",
                "factorlab/starter/models/fit.py.in", "factorlab/starter/requirements.lock.in"}
    for file in required:
        path = Path(file)
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("sample")
    Path("skills/.env").write_text("must not be recorded")
    snapshot = tdd.snapshot([])
    assert set(snapshot) == required
    assert begin() == 0
    TEST.write_text(SOURCE)
    SKILL.write_text("changed before Red")
    assert step("red") == 1
    assert not list(CYCLE.glob("attempt-*/run.log"))
