"""Daily business adapter contract against the real L1 publisher."""

from dataclasses import replace

import pytest

from factorlab import production
from factorlab.io.artifacts import describe, read_rows
from factorlab.project import load_project
from factorlab.scaffold import ProjectError, create


@pytest.fixture
def daily(tmp_path):
    root = tmp_path / "project"
    create(root)
    return load_project(root).source()


def publish(root, data):
    assert callable(getattr(production, "publish_daily", None)), "L1 must accept DailyData"
    return production.publish_daily(root, data)


def test_no_financial_source_uses_one_release(daily, tmp_path):
    d1, d2 = publish(tmp_path / "data", daily)
    assert d2 is None and d1 == tmp_path / "data/dataset/prices/1.0"
    manifest = describe(d1)
    assert manifest["quality"]["tables"]["bars"]["valid"] == 240
    assert "reports" not in {table["name"] for table in manifest["tables"]}
    assert len(read_rows(d1, "sessions", columns=["bar_end"])) == 60
    assert read_rows(d1, "bars", columns=["execution_open"])[0]["execution_open"] == 30


def test_separate_reports_and_late_price_revisions(daily, tmp_path):
    report = dict(sid="A", period_end="2024-12-31T00:00:00Z",
                  available_at="2025-01-10T10:00:00Z", net_profit=-45.0)
    changed = dict(daily.bars[0], available_at=daily.bars[10]["bar_end"], close=34)
    d1, d2 = publish(tmp_path / "data", replace(daily, reports=[report], bars=[*daily.bars, changed]))
    assert len(read_rows(d1, "bars", columns=["close"])) == 241
    assert d2 == tmp_path / "data/dataset/prices_reports/1.0"
    assert read_rows(d2, "reports", columns=["net_profit"]) == [{"net_profit": -45.0}]


@pytest.mark.parametrize("change", [
    lambda d: replace(d, sessions=[]),
    lambda d: replace(d, domain={"market": "UTC"}),
    lambda d: replace(d, currency="xyz"),
    lambda d: replace(d, reports=[]),
    lambda d: replace(d, reports=[dict(sid="A", net_profit=None)]),
    lambda d: replace(d, bars=[*d.bars, d.bars[0]]),
    lambda d: replace(d, membership=[dict(d.membership[0], end_excl=d.membership[0]["start"])]),
    lambda d: replace(d, sessions=[dict(d.sessions[0], available_at=d.sessions[1]["open_at"])]),
    lambda d: replace(d, bars=[dict(d.bars[0], sid="")]),
    lambda d: replace(d, bars=[dict(d.bars[0], volume=-1)]),
    lambda d: replace(d, bars=[dict(d.bars[0], private_token="never-publish")]),
    lambda d: replace(d, bars=[dict(d.bars[0], execution_open=0)]),
    lambda d: replace(d, bars=[dict(d.bars[0], close=float("nan"))]),
    lambda d: replace(d, bars=[dict(d.bars[0], split_ratio=-1)]),
    lambda d: replace(d, bars=[dict(d.bars[0], available_at=d.bars[0]["open_at"])]),
    lambda d: replace(d, bars=[dict(d.bars[0], open_at=d.bars[1]["open_at"])]),
    lambda d: replace(d, bars=[dict(d.bars[0], bar_end="2025-01-01")]),
    lambda d: replace(d, bars=[dict(d.bars[0], open_available_at=d.bars[0]["bar_end"])]),
    lambda d: replace(d, bars=[*d.bars, dict(d.bars[0], available_at=d.bars[1]["bar_end"],
                                            execution_open=44.0)]),
])
def test_invalid_daily_is_never_published(change, daily, tmp_path):
    root = tmp_path / "data"
    with pytest.raises(ProjectError, match="^INVALID_DAILY_DATA$"):
        publish(root, change(daily))
    assert not root.exists()
