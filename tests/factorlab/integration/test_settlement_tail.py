"""Inclusive knowledge and an exclusive session edge have different meanings."""
from datetime import timedelta

import pytest

from factorlab.io.artifacts import read_rows
from factorlab.io.causal import format_instant, parse_instant
from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.scaffold import ProjectError, create
from factorlab.workflow import Research


def data(root, n, delay=False):
    create(root)
    source = root / "production/prices.py"
    text = source.read_text().replace("< 60", f"< {n}")
    if delay:
        text = text.replace("    domain =", """
    bars[56]["available_at"] = sessions[56]["bar_end"].replace(".000000Z", ".000001Z")
    domain =""")
    source.write_text(text)
    return load_project(root)


@pytest.mark.parametrize("delay", [False, True])
def test_last_full_exit_session_is_visible_but_late_revisions_are_not(tmp_path, delay):
    project = data(tmp_path / "project", 57, delay)
    tape = project.source()
    release = execute(project).release("factor")
    rows = [r for r in read_rows(release, "label_value") if r["signal_at"] == tape.sessions[54]["bar_end"]]
    assert len(rows) == 4
    for i, sid in enumerate("ABCD"):
        row, = (item for item in rows if item["sid"] == sid)
        if delay and sid == "A":
            assert row["value"] is None and row["reason"] != "OK"
        else:
            exit_ = tape.bars[i * 57 + 56]
            entry = tape.bars[i * 57 + 55]
            assert row["reason"] == "OK" and row["exit_at"] == exit_["open_at"]
            assert row["value"] == pytest.approx(exit_["open"] / entry["open"] - 1, abs=1e-12)
    fold, = read_rows(release, "fold")
    last = tape.sessions[56]["bar_end"]
    assert fold["settlement_end_excl"] == format_instant(parse_instant(last) + timedelta(microseconds=1))
    assert fold["as_of"] == last


def test_no_final_exit_is_rejected_without_switching_current(tmp_path):
    project = data(tmp_path / "project", 56)
    with pytest.raises(ProjectError, match="INSUFFICIENT_SESSIONS"):
        execute(project)
    assert not (project.root / "artifacts/current.json").exists()


def test_search_clock_stops_at_cutoff_not_first_instant_after_cutoff(tmp_path):
    project = data(tmp_path / "project", 57)
    run = execute(project)
    flow = Research(project, tmp_path / "search", "independent", run.release("dataset"), None, True)
    fold, = read_rows(flow.mine(project.factors), "fold")
    assert fold["as_of"] == flow.days[40]
    assert parse_instant(fold["settlement_end_excl"]) - parse_instant(fold["as_of"]) == timedelta(microseconds=1)
