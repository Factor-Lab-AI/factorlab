"""Tightened offline-rule rejection coverage from Technical Review R1."""
from __future__ import annotations

import pytest

from factorlab.production.authoring import offline_recipe


def code(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc).split(":", 1)[0]
    return None


@pytest.mark.parametrize("message,source", [
    ("重建旺旺的数据", "current"),
    ("hello", "example"),
    ("Generate 60 trading days for AAPL", "sample"),
    ("请为腾讯生成 60 个交易日的行情", "sample"),
    ("生成五只虚构证券的日线", "sample"),
    ("生成 60 个交易日的沪深 300 行情", "sample"),
])
def test_additional_unknown_targets_and_rebuild_context_are_rejected(message, source):
    assert code(lambda: offline_recipe(message, source)) == "PRODUCTION_UNSUPPORTED"
