"""Daily research must retain sessions even if every market print is absent."""

from dataclasses import replace

import pytest

from factorlab.io.artifacts import describe, read_rows
from factorlab.six import demo


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    sample = demo.scenario()
    gaps = {sample.days[44], sample.days[69]}
    broken = replace(sample, bars=[r for r in sample.bars if r["bar_end"] not in gaps])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(demo, "scenario", lambda: broken)
        d1, _, f, m = demo.research(tmp_path_factory.mktemp("missing-session"))
    assert not any(r["bar_end"] in gaps for r in read_rows(d1, "bars"))
    return sample, f, m


def test_momentum_keeps_hidden_day_and_full_twenty_session_window(chain):
    sample, f, _ = chain
    rows = {
        r["signal_at"]: r
        for r in read_rows(f, "factor_value")
        if r["sid"] == "B" and r["name"] == "MOM_20"
    }
    for i in (44, 69):
        assert rows[sample.days[i - 1]]["value"] is not None
        for day in sample.days[i : i + 21]:
            assert rows[day]["value"] is None
            assert rows[day]["reason"] == "MISSING_INPUT"
        assert rows[sample.days[i + 21]]["value"] is not None


@pytest.mark.parametrize("stage, index", [("fit", 44), ("score", 69)])
def test_missing_open_never_moves_to_next_print(chain, stage, index):
    sample, f, m = chain
    for product in (f, m):
        rows = {
            r["signal_at"]: r
            for r in read_rows(product, "label_value")
            if r["sid"] == "B"
            and r.get("fold") != "m2"
            and r.get("stage", stage) == stage
        }
        assert sample.days[index] in rows
        assert rows[sample.days[index - 1]]["reason"] == "MISSING_ENTRY"
        assert rows[sample.days[index - 2]]["reason"] == "MISSING_EXIT"
        missing_day_open = sample.sessions[index]["open_at"]
        assert rows[sample.days[index - 1]]["entry_at"] == missing_day_open
        assert rows[sample.days[index - 2]]["exit_at"] == missing_day_open
        assert rows[sample.days[index - 1]]["value"] is None
        assert rows[sample.days[index - 2]]["value"] is None
        valid = rows[sample.days[index - 3]]
        assert valid["entry_at"] == sample.sessions[index - 2]["open_at"]
        assert valid["exit_at"] == sample.sessions[index - 1]["open_at"]
        assert valid["label_known_at"] == sample.days[index - 1]


def test_session_slices_are_pinned_and_gaps_remain_in_denominators(chain):
    _, f, m = chain
    for product, purposes in (
        (f, {"warmup", "signal", "settlement"}),
        (m, {"fit", "score"}),
    ):
        (d1,) = [r for r in describe(product)["inputs"] if r["alias"] == "d1"]
        assert set(d1["projection"]["sessions"]) == {
            "bar_end",
            "open_at",
            "available_at",
        }
        refs = [
            r for r in read_rows(product, "slice_ref") if r["table_name"] == "sessions"
        ]
        assert len(refs) == 2 * len(purposes)
        assert {r["purpose"] for r in refs} == purposes
        assert all(r["rows"] > 0 and len(r["manifest_sha256"]) == 64 for r in refs)
    expected = {
        r["stage"]: r["expected"]
        for r in read_rows(m, "joint_coverage")
        if r["fold"] == "m1"
    }
    assert expected == {"fit": 36 * 3, "score": 20 * 3}
