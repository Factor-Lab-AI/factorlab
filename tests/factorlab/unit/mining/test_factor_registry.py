"""Contract tests for L2 factor plugin registry validation and digests."""
from __future__ import annotations

import hashlib
import inspect
import json
import re
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import pytest

from factorlab.mining.factors import FactorPlugin, factor_plugins, implementation_sha256

COMPUTE = None


def _synth_row(
    data: Mapping[str, Any],
    signals: list[str],
    params: Mapping[str, Any],
) -> list[dict[str, Any]]:
    signal = signals[0] if signals else "2025-01-02T21:00:00.000000Z"
    return [{
        "sid": "S1",
        "signal_at": signal,
        "available_at": signal,
        "name": "SYNTH",
        "value": float(params.get("value", 1.0)),
        "reason": "OK",
    }]


def _plugin(
    name: str = "CUSTOM",
    *,
    version: str = "1.0",
    kind: str = "synthetic",
    code_version: str = "custom-v1",
    description: str = "synthetic custom factor",
    requires: Any = ("bars", "membership"),
    default_params: Any = None,
    compute: Any = _synth_row,
) -> FactorPlugin:
    return FactorPlugin(
        name=name,
        version=version,
        kind=kind,
        code_version=code_version,
        description=description,
        requires=requires,
        default_params={} if default_params is None else default_params,
        compute=compute,
    )


class _DuplicateKeyMapping(Mapping):
    """Mapping that iterates the same key twice, to exercise duplicate names."""

    def __init__(self, key: str, value: Any, repeats: int = 2) -> None:
        self._key = key
        self._value = value
        self._repeats = repeats

    def __getitem__(self, key: str) -> Any:
        if key != self._key:
            raise KeyError(key)
        return self._value

    def __iter__(self):
        for _ in range(self._repeats):
            yield self._key

    def __len__(self) -> int:
        return self._repeats


def _require_registry_parameter() -> None:
    signature = inspect.signature(factor_plugins)
    assert "registry" in signature.parameters, "factor_plugins must accept registry"
    assert signature.parameters["registry"].default is None, "registry must default to None"


def _call(registry: Any) -> dict[str, FactorPlugin]:
    _require_registry_parameter()
    return factor_plugins(registry=registry)


def _assert_error(call, expected_code: str) -> None:
    with pytest.raises(ValueError) as exc:
        call()
    message = str(exc.value)
    match = re.match(r"[A-Z_]+", message)
    assert match is not None and match.group(0) == expected_code, (
        f"expected error code {expected_code}, got {message!r}"
    )


def test_default_factor_plugins_unchanged():
    plugins = factor_plugins()
    assert isinstance(plugins, dict)
    assert list(plugins) == ["MOM_20", "REPORT_NP_YOY"]
    mom = plugins["MOM_20"]
    assert (mom.name, mom.version, mom.kind, mom.code_version) == (
        "MOM_20", "1.0", "momentum", "mom20-v1"
    )
    assert mom.requires == ("bars", "membership")
    assert dict(mom.default_params) == {"lookback": 20}
    assert callable(mom.compute)
    report = plugins["REPORT_NP_YOY"]
    assert (report.name, report.version, report.kind, report.code_version) == (
        "REPORT_NP_YOY", "1.0", "financial", "report-np-yoy-v1"
    )
    assert report.requires == ("reports", "membership")
    assert dict(report.default_params) == {}
    assert callable(report.compute)


def test_registry_none_returns_unchanged_defaults():
    defaults = factor_plugins()
    result = _call(None)
    assert list(result) == ["MOM_20", "REPORT_NP_YOY"]
    assert result == defaults
    assert list(result) == list(defaults)
    assert all(result[name] == defaults[name] for name in defaults)


def test_custom_registry_replaces_defaults_preserves_order_and_returns_copy():
    zeta = _plugin("ZETA")
    alpha = _plugin("ALPHA", requires=["bars"])
    registry = {"ZETA": zeta, "ALPHA": alpha}
    result = _call(registry)
    assert isinstance(result, dict)
    assert result is not registry
    assert list(result) == ["ZETA", "ALPHA"]
    assert result == {"ZETA": zeta, "ALPHA": alpha}
    assert "MOM_20" not in result and "REPORT_NP_YOY" not in result
    result["INJECTED"] = zeta
    result.pop("ZETA")
    assert list(registry) == ["ZETA", "ALPHA"]
    assert registry == {"ZETA": zeta, "ALPHA": alpha}


def test_custom_plugin_with_requires_is_registered_and_computable():
    plugin = _plugin("SYNTH", default_params={"value": 2.5})
    result = _call({"SYNTH": plugin})
    assert list(result) == ["SYNTH"]
    registered = result["SYNTH"]
    assert registered == plugin
    assert registered.requires == ("bars", "membership")
    signal = "2025-01-02T21:00:00.000000Z"
    rows = registered.compute({"bars": [], "membership": []}, [signal], dict(registered.default_params))
    assert rows == [{
        "sid": "S1",
        "signal_at": signal,
        "available_at": signal,
        "name": "SYNTH",
        "value": 2.5,
        "reason": "OK",
    }]


@pytest.mark.parametrize("registry", [[], (), "MOM_20", 1, 1.5, object()])
def test_non_mapping_registry_rejected(registry):
    _assert_error(lambda: _call(registry), "INVALID_REGISTRY")


def test_empty_registry_rejected():
    _assert_error(lambda: _call({}), "EMPTY_REGISTRY")


def test_invalid_registry_key_rejected():
    valid = _plugin("X")
    for key in ("", 123, None, ("X",)):
        _assert_error(lambda key=key: _call({key: valid}), "INVALID_PLUGIN")


def test_invalid_registry_value_rejected():
    for value in (None, object(), "plugin", {"name": "X"}):
        _assert_error(lambda value=value: _call({"X": value}), "INVALID_PLUGIN")


def test_plugin_name_mismatch_rejected():
    plugin = _plugin("OTHER")
    _assert_error(lambda: _call({"KEY": plugin}), "PLUGIN_NAME_MISMATCH")


def test_duplicate_plugin_name_rejected():
    plugin = _plugin("DUP")
    registry = _DuplicateKeyMapping("DUP", plugin)
    _assert_error(lambda: _call(registry), "DUPLICATE_PLUGIN")


def test_required_string_fields_must_be_non_empty_strings():
    plugin = _plugin("CUSTOM")
    for field in ("version", "kind", "code_version"):
        for bad in ("", 123, None):
            broken = replace(plugin, **{field: bad})
            _assert_error(lambda broken=broken: _call({"CUSTOM": broken}), "INVALID_PLUGIN")
    for bad_name in ("", 123, None):
        broken = replace(plugin, name=bad_name)
        registry = {bad_name: broken}
        _assert_error(lambda registry=registry: _call(registry), "INVALID_PLUGIN")


def test_description_must_be_string():
    plugin = _plugin("CUSTOM")
    for bad in (123, None, ["description"]):
        broken = replace(plugin, description=bad)
        _assert_error(lambda broken=broken: _call({"CUSTOM": broken}), "INVALID_PLUGIN")


def test_requires_must_be_unique_non_empty_string_sequence():
    plugin = _plugin("CUSTOM")
    invalid = (
        "bars",
        123,
        None,
        {"bars"},
        {"bars": True},
        ("bars", ""),
        ("bars", 123),
        ("bars", "bars"),
        ["bars", None],
    )
    for requires in invalid:
        broken = replace(plugin, requires=requires)
        _assert_error(lambda broken=broken: _call({"CUSTOM": broken}), "INVALID_PLUGIN")


def test_default_params_must_be_json_serializable_mapping():
    plugin = _plugin("CUSTOM")
    invalid = (
        [],
        "params",
        123,
        {"x": float("nan")},
        {"x": float("inf")},
        {"x": float("-inf")},
        {"nested": {"y": float("nan")}},
        {"x": object()},
        {"x": {1, 2}},
    )
    for default_params in invalid:
        broken = replace(plugin, default_params=default_params)
        _assert_error(lambda broken=broken: _call({"CUSTOM": broken}), "INVALID_PLUGIN")


def test_compute_must_be_callable():
    plugin = _plugin("CUSTOM")
    for bad in (None, "compute", 123, {"compute": True}):
        broken = replace(plugin, compute=bad)
        _assert_error(lambda broken=broken: _call({"CUSTOM": broken}), "INVALID_PLUGIN")


def test_valid_plugin_field_edges_are_accepted():
    plugin = _plugin(
        "EDGE",
        description="",
        requires=(),
        default_params={"weights": [1, 2.5, None, True], "nested": {"k": "v"}},
    )
    result = _call({"EDGE": plugin})
    assert result == {"EDGE": plugin}
    list_requires = _plugin("LISTED", requires=["bars"])
    assert _call({"LISTED": list_requires})["LISTED"].requires == ["bars"]


def test_implementation_digest_matches_canonical_payload_with_requires():
    plugin = _plugin(
        "DIGEST",
        version="2.3",
        kind="synthetic",
        code_version="digest-v7",
        requires=("bars", "membership"),
        default_params={"lookback": 20, "nested": {"b": 2, "a": 1}},
    )
    payload = {
        "name": "DIGEST",
        "version": "2.3",
        "kind": "synthetic",
        "code_version": "digest-v7",
        "requires": ["bars", "membership"],
        "params": {"lookback": 20, "nested": {"b": 2, "a": 1}},
    }
    expected = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    assert implementation_sha256(plugin) == expected


def test_implementation_digest_is_deterministic_and_field_sensitive():
    plugin = _plugin("DIGEST", requires=("bars", "membership"), default_params={"x": 1})
    first = implementation_sha256(plugin)
    assert re.fullmatch(r"[0-9a-f]{64}", first)
    assert implementation_sha256(plugin) == first
    assert implementation_sha256(plugin, {"x": 1}) == first
    assert implementation_sha256(plugin, {"x": 2}) != first
    assert implementation_sha256(plugin, {"x": 1}) == implementation_sha256(plugin, {"x": 1})
    assert implementation_sha256(replace(plugin, requires=("bars",))) != first
    assert implementation_sha256(replace(plugin, requires=("membership", "bars"))) != first
    assert implementation_sha256(replace(plugin, version="1.1")) != first
    assert implementation_sha256(replace(plugin, requires=["bars", "membership"])) == first
