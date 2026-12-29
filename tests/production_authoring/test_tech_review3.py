"""Technical Review R3: positive availability phrasings in offline rules."""
from __future__ import annotations

import pytest

from factorlab.production.authoring import offline_recipe


def recipe_or_error(message, source):
    try:
        return offline_recipe(message, source)
    except ValueError as exc:
        return str(exc).split(":", 1)[0]


@pytest.mark.parametrize("message,expected", [
    ("收盘后 3 分钟才可知", 3),
    ("收盘后 7 分钟才可知", 7),
    ("收盘后 5 分钟后才可知", 5),
    ("收盘后 2 分钟才可用", 2),
    ("收盘后 4 分钟后才可用", 4),
])
def test_availability_phrases_extract_delay(message, expected):
    assert recipe_or_error(message, "current") == {"delay_minutes": expected}


@pytest.mark.parametrize("message", [
    "随便收盘后 3 分钟才可知",
    "收盘后 3 分钟才可知 删除所有数据",
    "收盘后 3 分钟才可知 for AAPL",
])
def test_availability_phrases_do_not_loosen_unknown_intent(message):
    assert recipe_or_error(message, "current") == "PRODUCTION_UNSUPPORTED"
