"""Public plugin contracts for trusted research projects (factorlab.project/1)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from .io.causal import members_as_of, session_grid, visible_bars
from .mining.factors import FactorPlugin
from .training.plugins import FrozenModel, ModelPlugin, model_from_json

__all__ = [
    "DailyData", "FactorPlugin", "ModelPlugin", "FrozenModel", "Rule",
    "members_as_of", "session_grid", "visible_bars", "model_from_json",
]


@dataclass(frozen=True, slots=True)
class DailyData:
    """Calibrated daily rows. Financial reports are optional and separately published."""

    name: str
    version: str
    domain: Mapping[str, str]
    currency: str
    sessions: Sequence[dict]
    membership: Sequence[dict]
    bars: Sequence[dict]
    reports: Sequence[dict] | None = None


@dataclass(frozen=True, slots=True)
class Rule:
    """A decision maps visible security scores to long-only target weights."""

    name: str
    version: str
    decide: Callable[[Sequence[dict], Mapping], Mapping[str, float]]
    params: Mapping[str, object]
