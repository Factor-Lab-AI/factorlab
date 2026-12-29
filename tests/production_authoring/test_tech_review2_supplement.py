"""Coverage supplement for R2: understood grammar with insufficient operation."""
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
    ("请生成", "sample"),
    ("请生成", "example"),
    ("请生成 行情", "csv"),
    ("请生成 行情", "current"),
])
def test_known_words_without_supported_operation_are_rejected(message, source):
    assert code(lambda: offline_recipe(message, source)) == "PRODUCTION_UNSUPPORTED"
