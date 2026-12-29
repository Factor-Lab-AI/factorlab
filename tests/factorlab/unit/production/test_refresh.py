"""Unit tests for L1 refresh plan parsing."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from factorlab.production.errors import ProductionError
from factorlab.production.refresh import RefreshPlan, parse_refresh


def test_parse_session_close_offset_hours():
    plan = parse_refresh("session_close+4h")
    assert isinstance(plan, RefreshPlan)
    assert plan.expression == "session_close+4h"
    assert plan.base == "session_close"
    assert plan.offset_minutes == 240


def test_parse_minutes_and_days_and_strips_surrounding_space():
    assert parse_refresh("  session_close+30m ").offset_minutes == 30
    assert parse_refresh("session_close+1d").offset_minutes == 1440


def test_scheduled_at_adds_offset_to_close():
    plan = parse_refresh("session_close+4h")
    close = datetime(2026, 1, 5, 21, 0, tzinfo=timezone.utc)
    assert plan.scheduled_at(close) == datetime(2026, 1, 6, 1, 0, tzinfo=timezone.utc)


def test_scheduled_at_requires_aware_datetime():
    plan = parse_refresh("session_close+4h")
    with pytest.raises(ValueError):
        plan.scheduled_at(datetime(2026, 1, 5, 21, 0))


@pytest.mark.parametrize(
    "value",
    [
        "",
        "session_close",
        "session_close+0h",
        "session_close+-1h",
        "session_close+4x",
        "session_open+4h",
        "cron:0 4 * * *",
        "session_close + 4h",
        42,
        None,
    ],
)
def test_invalid_refresh_is_rejected(value):
    with pytest.raises(ProductionError) as info:
        parse_refresh(value if isinstance(value, str) else str(value))
    assert info.value.code == "INVALID_REFRESH"
    assert info.value.context["field"] == "product.refresh"


def test_non_string_refresh_raises_with_context():
    with pytest.raises(ProductionError) as info:
        parse_refresh(42)
    assert info.value.code == "INVALID_REFRESH"
    assert info.value.context["field"] == "product.refresh"


def test_large_offset_does_not_overflow():
    plan = parse_refresh("session_close+100000d")
    assert plan.offset_minutes == 100000 * 1440
