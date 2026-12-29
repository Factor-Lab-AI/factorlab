"""L2 factor plugins: causal MOM_20 and report net-profit YoY raw values."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .causal import members_as_of, parse_instant, select_latest, session_grid
from .momentum import momentum_factor
from .report_operator import profit_yoy


def _period_end_date(value: object) -> str:
    """Normalize report period_end to a YYYY-MM-DD date for the pure operator."""
    if isinstance(value, str) and len(value) == 10:
        return value
    moment = parse_instant(value)
    return moment.date().isoformat()


@dataclass(frozen=True, slots=True)
class FactorPlugin:
    name: str
    version: str
    kind: str
    code_version: str
    description: str
    requires: tuple[str, ...]
    default_params: Mapping[str, Any]
    compute: Callable[[Mapping[str, Sequence[Mapping[str, Any]]], Sequence[str], Mapping[str, Any]],
                      list[dict[str, Any]]]


def _compute_mom20(
    data: Mapping[str, Sequence[Mapping[str, Any]]],
    signals: Sequence[str],
    params: Mapping[str, Any],
) -> list[dict[str, Any]]:
    lookback = params.get("lookback", 20)
    if isinstance(lookback, bool) or not isinstance(lookback, int) or lookback != 20:
        raise ValueError("PARAM_MISMATCH")
    bars = data.get("bars", ())
    membership = data.get("membership", ())
    rows: list[dict[str, Any]] = []
    for signal_at in signals:
        latest = select_latest(
            bars,
            key_fields=("sid", "bar_end"),
            known_col="available_at",
            as_of=signal_at,
        )
        sessions = session_grid(data.get("sessions", bars), as_of=signal_at)
        panel: dict[str, dict[str, Mapping[str, Any]]] = {}
        for row in latest:
            panel.setdefault(row["sid"], {})[row["bar_end"]] = row
        for sid in sorted(members_as_of(membership, signal_at)):
            by_session = panel.get(sid, {})
            closes: list[float | None] = []
            for session in sessions:
                bar = by_session.get(session)
                closes.append(None if bar is None else bar.get("close"))
            value, reason = momentum_factor(sessions, closes, signal_at, lookback=lookback)
            rows.append({
                "sid": sid,
                "signal_at": signal_at,
                "available_at": signal_at,
                "name": "MOM_20",
                "value": value,
                "reason": reason,
            })
    return rows


def is_builtin_momentum(plugin: FactorPlugin) -> bool:
    """Identify the native operator even when a business registry selects it."""
    return plugin.compute is _compute_mom20


def _compute_report_yoy(
    data: Mapping[str, Sequence[Mapping[str, Any]]],
    signals: Sequence[str],
    params: Mapping[str, Any],
) -> list[dict[str, Any]]:
    if params:
        raise ValueError("PARAM_MISMATCH")
    reports = data.get("reports", ())
    membership = data.get("membership", ())
    by_sid: dict[str, list[Mapping[str, Any]]] = {}
    for row in reports:
        adapted = {
            "period_end": _period_end_date(row.get("period_end")),
            "available_at": row["available_at"],
            "net_profit": row.get("net_profit"),
        }
        by_sid.setdefault(row["sid"], []).append(adapted)
    rows: list[dict[str, Any]] = []
    for signal_at in signals:
        for sid in sorted(members_as_of(membership, signal_at)):
            value, reason = profit_yoy(by_sid.get(sid, []), signal_at)
            rows.append({
                "sid": sid,
                "signal_at": signal_at,
                "available_at": signal_at,
                "name": "REPORT_NP_YOY",
                "value": value,
                "reason": reason,
            })
    return rows


def _validate_requires(requires: object) -> None:
    if not isinstance(requires, (tuple, list)):
        raise ValueError("INVALID_PLUGIN: requires must be a tuple or list")
    if any(not isinstance(item, str) or not item for item in requires):
        raise ValueError("INVALID_PLUGIN: requires must contain only non-empty strings")
    if len(set(requires)) != len(requires):
        raise ValueError("INVALID_PLUGIN: requires must not contain duplicates")


def _validate_default_params(default_params: object) -> None:
    if not isinstance(default_params, Mapping):
        raise ValueError("INVALID_PLUGIN: default_params must be a mapping")
    try:
        json.dumps(dict(default_params), allow_nan=False, sort_keys=True)
    except (TypeError, ValueError):
        raise ValueError("INVALID_PLUGIN: default_params must be JSON serializable") from None


def _validate_plugin(plugin: FactorPlugin) -> None:
    for field in ("name", "version", "kind", "code_version"):
        value = getattr(plugin, field)
        if not isinstance(value, str) or not value:
            raise ValueError(f"INVALID_PLUGIN: {field} must be a non-empty string")
    if not isinstance(plugin.description, str):
        raise ValueError("INVALID_PLUGIN: description must be a string")
    _validate_requires(plugin.requires)
    _validate_default_params(plugin.default_params)
    if not callable(plugin.compute):
        raise ValueError("INVALID_PLUGIN: compute must be callable")


def _plugins_from_registry(registry: Mapping[str, FactorPlugin]) -> dict[str, FactorPlugin]:
    if not isinstance(registry, Mapping):
        raise ValueError("INVALID_REGISTRY: registry must be a mapping")
    if len(registry) == 0:
        raise ValueError("EMPTY_REGISTRY: registry must not be empty")
    plugins: dict[str, FactorPlugin] = {}
    for key, plugin in registry.items():
        if not isinstance(key, str) or not key:
            raise ValueError("INVALID_PLUGIN: registry keys must be non-empty strings")
        if not isinstance(plugin, FactorPlugin):
            raise ValueError("INVALID_PLUGIN: registry values must be FactorPlugin instances")
        _validate_plugin(plugin)
        if key != plugin.name:
            raise ValueError("PLUGIN_NAME_MISMATCH: registry key must match plugin name")
        if plugin.name in plugins:
            raise ValueError("DUPLICATE_PLUGIN: duplicate plugin name")
        plugins[key] = plugin
    return plugins


def factor_plugins(registry: Mapping[str, FactorPlugin] | None = None) -> dict[str, FactorPlugin]:
    """Registered L2 factor plugins, keyed by stable public factor name.

    ``None`` returns the built-in plugins; a mapping replaces them after validation.
    """
    if registry is not None:
        return _plugins_from_registry(registry)
    return {
        "MOM_20": FactorPlugin(
            name="MOM_20",
            version="1.0",
            kind="momentum",
            code_version="mom20-v1",
            description="20-session close momentum on visible revisions",
            requires=("bars", "membership"),
            default_params={"lookback": 20},
            compute=_compute_mom20,
        ),
        "REPORT_NP_YOY": FactorPlugin(
            name="REPORT_NP_YOY",
            version="1.0",
            kind="financial",
            code_version="report-np-yoy-v1",
            description="latest visible report net profit vs prior-year period",
            requires=("reports", "membership"),
            default_params={},
            compute=_compute_report_yoy,
        ),
    }


def implementation_sha256(plugin: FactorPlugin, params: Mapping[str, Any] | None = None) -> str:
    """Deterministic implementation digest bound to plugin version and parameters."""
    payload = {
        "name": plugin.name,
        "version": plugin.version,
        "kind": plugin.kind,
        "code_version": plugin.code_version,
        "requires": list(plugin.requires),
        "params": dict(plugin.default_params if params is None else params),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
