"""Protect the shared PIT helper surface and independent research imports."""

from __future__ import annotations

import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

PUBLIC = {
    "format_instant",
    "members_as_of",
    "parse_instant",
    "select_latest",
    "session_grid",
    "visible_bars",
}
CUT = "2025-01-02T21:00:00.000000Z"


@pytest.mark.parametrize("layer", ["mining", "training"])
def test_research_modules_reexport_only_the_same_causal_api(layer):
    from factorlab.io import causal

    compat = import_module(f"factorlab.{layer}.causal")
    assert set(causal.__all__) == set(compat.__all__) == PUBLIC
    for name in PUBLIC:
        assert getattr(compat, name) is getattr(causal, name)


@pytest.mark.parametrize("layer", ["io", "mining", "training"])
def test_loading_one_module_needs_no_other_layer_or_optional_package(layer):
    # Each child gets an isolated import cache and no site-packages.
    code = """
import sys
from importlib import import_module
sys.path.insert(0, sys.argv[1])
layer = sys.argv[2]
import_module('factorlab.' + layer + '.causal')
assert 'factorlab.io.causal' in sys.modules
allowed = {'factorlab', 'factorlab.io', 'factorlab.io.causal',
           'factorlab.' + layer, 'factorlab.' + layer + '.causal'}
unexpected = {name for name in sys.modules if name.startswith('factorlab.')} - allowed
assert not unexpected, unexpected
assert 'sqlite3' not in sys.modules
"""
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-S",
            "-c",
            code,
            str(Path(__file__).resolve().parents[3]),
            layer,
        ],
        check=True,
    )


def test_shared_visibility_is_inclusive_without_future_revisions():
    from factorlab.io import causal

    row = {"sid": "B", "bar_end": CUT, "available_at": CUT, "close": 2.0}
    later = dict(row, available_at="2025-01-02T21:00:00.000001Z", close=0.5)
    assert causal.visible_bars(iter([later, row]), CUT) == {"B": {CUT: row}}
    assert causal.session_grid([later, row], CUT) == [CUT]
    assert (
        causal.members_as_of(
            [{"sid": "B", "start": "2025-01-03", "available_at": CUT}], CUT
        )
        == set()
    )
    assert causal.members_as_of(
        [{"sid": "B", "start": CUT, "end_excl": "2025-01-03", "available_at": CUT}], CUT
    ) == {"B"}


def test_preserve_timestamp_and_key_errors():
    from factorlab.io import causal

    with pytest.raises(ValueError, match="NAIVE_INSTANT"):
        causal.format_instant(causal.parse_instant(CUT).replace(tzinfo=None))
    with pytest.raises(ValueError, match="INVALID_INSTANT"):
        causal.parse_instant("bad")
    with pytest.raises(ValueError, match="INVALID_INSTANT"):
        causal.members_as_of(
            [{"sid": "B", "start": "2025-02-30", "available_at": CUT}], CUT
        )
    with pytest.raises(ValueError, match="INVALID_KEY"):
        causal.select_latest([], key_fields=(), as_of=CUT)
    with pytest.raises(ValueError, match="MISSING_FIELD"):
        causal.members_as_of([{"sid": "B"}], CUT)
    with pytest.raises(ValueError, match="MISSING_FIELD"):
        causal.session_grid([{"bar_end": CUT}], CUT)


@pytest.mark.parametrize("start", ["2025-01-03", "2025-01-02T21:00:00.000001Z"])
def test_known_membership_waits_for_its_effective_start(start):
    from factorlab.io import causal

    entry = {"sid": "B", "start": start, "available_at": CUT}
    assert causal.members_as_of([entry], CUT) == set()
