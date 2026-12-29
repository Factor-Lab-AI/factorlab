"""Boundary assertions recorded before rebuilding the plugin adapter."""

import hashlib
import json

import pytest

from factorlab.six.hypotheses import spec, store
from factorlab.api import FactorPlugin


DESIGN = dict(
    version=1,
    operator="price_return",
    params={"lookback": 3, "direction": -1},
    choices={"lookback": [3, 5], "direction": [1, -1]},
    metric="mean_rank_ic",
)


def test_target_compile_and_strict_binding():
    checked = spec.validate_spec("L2", DESIGN)
    assert checked == DESIGN and checked is not DESIGN
    built = spec.build_plugin("L2", "new_factor", "1.0", checked)
    assert isinstance(built, FactorPlugin)
    assert built.name == "new_factor" and built.default_params == DESIGN["params"]
    assert spec.parse_reply(json.dumps({"spec": checked}), layer="L2") == {"spec": checked}


def test_hidden_actions_are_refused_before_construction():
    for unsafe in (DESIGN | {"python": "ignored"}, DESIGN | {"choices": {"lookback": [3, False]}}):
        with pytest.raises(ValueError, match="HYPOTHESIS_SPEC_INVALID"):
            spec.validate_spec("L2", unsafe)


def test_store_binds_a_real_ledger_row_to_validated_inputs():
    ident = spec.plugin_identity(
        project_id="f" * 32,
        layer="L2",
        hypothesis="独立反转",
        spec=DESIGN,
        input_sha256="a" * 64,
        skill_sha256="c" * 64,
    )
    record = store.plugin_record(
        plugin_id=ident[0],
        layer="L2",
        version=ident[1],
        spec=DESIGN,
        summary=spec.summary("L2", DESIGN),
        metric="mean_rank_ic",
        input_sha256="a" * 64,
        skill_sha256="c" * 64,
        hypothesis_sha256=hashlib.sha256("独立反转".encode()).hexdigest(),
        design_sha256=ident[2],
        command_id="dispatch",
        created_at="2026-12-29T00:00:00Z",
    )
    restored = store.parse_row(record)
    assert restored is not None
    assert restored["plugin"]["id"] == ident[0] and restored["spec"] == DESIGN
    assert store.parse_row(dict(record, command_id="tampered")) is None
