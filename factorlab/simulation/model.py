"""L5 simulation configuration, input validation and serialisable kernel state."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from typing import Any, Mapping, Sequence

from factorlab.simulation.errors import SimulationError


def _fail(code: str, detail: str) -> None:
    raise SimulationError(code, detail)


def _mapping(value: Any, code: str, name: str) -> Mapping:
    if not isinstance(value, Mapping):
        _fail(code, f"{name} must be a mapping")
    return value


def _number(
    value: Any,
    code: str,
    name: str,
    *,
    positive: bool = False,
    nonnegative: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(code, f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        _fail(code, f"{name} must be finite")
    if positive and number <= 0:
        _fail(code, f"{name} must be positive")
    if nonnegative and number < 0:
        _fail(code, f"{name} must be non-negative")
    return number


def _text(value: Any, code: str, name: str) -> str:
    if not isinstance(value, str) or not value:
        _fail(code, f"{name} must be a non-empty string")
    return value


def _optional_text(value: Any, code: str, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, code, name)


def _positive_int(value: Any, code: str, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        _fail(code, f"{name} must be a positive integer")
    return value


@dataclass(frozen=True, slots=True)
class SimulationConfig:
    """Immutable replay/account configuration."""

    initial_cash: float
    fee_bps: float = 0.0
    slippage_bps: float = 0.0
    benchmark: str | None = None
    symbols: tuple[str, ...] | None = None
    start: str | None = None
    end_excl: str | None = None
    frequency: str | None = None
    lot_size: int = 1
    lot_sizes: tuple[tuple[str, int], ...] = ()
    periods_per_year: float = 252.0
    risk_free_per_period: float = 0.0
    liquidate_on_stop: bool = False

    def lot_for(self, sid: str) -> int:
        for key, lot in self.lot_sizes:
            if key == sid:
                return lot
        return self.lot_size

    def to_dict(self) -> dict:
        return {
            "initial_cash": self.initial_cash,
            "fee_bps": self.fee_bps,
            "slippage_bps": self.slippage_bps,
            "benchmark": self.benchmark,
            "symbols": list(self.symbols) if self.symbols is not None else None,
            "start": self.start,
            "end_excl": self.end_excl,
            "frequency": self.frequency,
            "lot_size": self.lot_size,
            "lot_sizes": {sid: lot for sid, lot in self.lot_sizes},
            "periods_per_year": self.periods_per_year,
            "risk_free_per_period": self.risk_free_per_period,
            "liquidate_on_stop": self.liquidate_on_stop,
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "SimulationConfig":
        return config_from_payload(data, code="INVALID_STATE")


def config_from_payload(
    payload: Mapping | None,
    *,
    code: str = "INVALID_PAYLOAD",
    require_initial_cash: bool = True,
) -> SimulationConfig:
    """Parse simulation parameters; unknown keys are ignored for L6 payload compatibility."""
    if payload is None:
        payload = {}
    data = _mapping(payload, code, "payload")
    if require_initial_cash and "initial_cash" not in data:
        _fail(code, "initial_cash is required")
    initial_cash = _number(data.get("initial_cash", 0.0), code, "initial_cash", positive=True)
    fee_bps = _number(data.get("fee_bps", 0.0), code, "fee_bps", nonnegative=True)
    slippage_bps = _number(data.get("slippage_bps", 0.0), code, "slippage_bps", nonnegative=True)
    benchmark = _optional_text(data.get("benchmark"), code, "benchmark")
    symbols_raw = data.get("symbols")
    symbols: tuple[str, ...] | None = None
    if symbols_raw is not None:
        if isinstance(symbols_raw, (str, bytes)) or not isinstance(symbols_raw, Sequence):
            _fail(code, "symbols must be a list of strings")
        seen: list[str] = []
        for item in symbols_raw:
            sid = _text(item, code, "symbols[]")
            if sid not in seen:
                seen.append(sid)
        symbols = tuple(seen)
    start = _optional_text(data.get("start"), code, "start")
    end_excl = _optional_text(data.get("end_excl"), code, "end_excl")
    frequency = _optional_text(data.get("frequency"), code, "frequency")
    lot_size = _positive_int(data.get("lot_size", 1), code, "lot_size")
    lot_sizes_raw = data.get("lot_sizes", {})
    lot_sizes_map = _mapping(lot_sizes_raw, code, "lot_sizes")
    lot_sizes: list[tuple[str, int]] = []
    for sid, lot in lot_sizes_map.items():
        lot_sizes.append(
            (_text(sid, code, "lot_sizes key"), _positive_int(lot, code, f"lot_sizes[{sid}]"))
        )
    lot_sizes.sort()
    periods_per_year = _number(data.get("periods_per_year", 252.0), code, "periods_per_year", positive=True)
    risk_free_per_period = _number(
        data.get("risk_free_per_period", 0.0), code, "risk_free_per_period"
    )
    liquidate_on_stop = data.get("liquidate_on_stop", False)
    if not isinstance(liquidate_on_stop, bool):
        _fail(code, "liquidate_on_stop must be a boolean")
    return SimulationConfig(
        initial_cash=initial_cash,
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
        benchmark=benchmark,
        symbols=symbols,
        start=start,
        end_excl=end_excl,
        frequency=frequency,
        lot_size=lot_size,
        lot_sizes=tuple(lot_sizes),
        periods_per_year=periods_per_year,
        risk_free_per_period=risk_free_per_period,
        liquidate_on_stop=liquidate_on_stop,
    )


def validate_target(target: Any, *, code: str = "INVALID_TARGET") -> dict:
    data = _mapping(target, code, "target")
    at = _text(data.get("at"), code, "target.at")
    weights_raw = _mapping(data.get("weights"), code, "target.weights")
    weights: dict[str, float] = {}
    total = 0.0
    for sid, weight in weights_raw.items():
        key = _text(sid, code, "target.weights key")
        value = _number(weight, code, f"target.weights[{key}]", nonnegative=True)
        weights[key] = 0.0 if value == 0 else value
        total += value
    if total > 1.0 + 1e-9:
        _fail(code, "target weights must sum to at most 1")
    normalized: dict = {"at": at, "weights": weights}
    target_id = data.get("target_id")
    if target_id is not None:
        normalized["target_id"] = _text(target_id, code, "target.target_id")
    return normalized


def validate_targets(targets: Any, *, code: str = "INVALID_TARGET") -> list[dict]:
    if isinstance(targets, (str, bytes)) or not isinstance(targets, Sequence):
        _fail(code, "targets must be a list")
    normalized = [validate_target(item, code=code) for item in targets]
    normalized.sort(key=lambda item: item["at"])
    seen: set[str] = set()
    for item in normalized:
        if item["at"] in seen:
            _fail("DUPLICATE_TARGET_AT", f"duplicate target at {item['at']}")
        seen.add(item["at"])
    return normalized


def _sid_map(value: Any, code: str, name: str) -> dict:
    data = _mapping(value, code, name)
    result: dict = {}
    for sid, item in data.items():
        result[_text(sid, code, f"{name} key")] = item
    return result


def validate_event(event: Any, *, code: str = "INVALID_EVENT") -> dict:
    """Validate and normalise one market event without mutating the caller's dict."""
    data = _mapping(event, code, "event")
    at = _text(data.get("at"), code, "event.at")
    event_id = data.get("event_id")
    if event_id is not None:
        event_id = _text(event_id, code, "event.event_id")
    prices_raw = _mapping(data.get("prices"), code, "event.prices")
    prices: dict[str, float] = {}
    for sid, price in prices_raw.items():
        key = _text(sid, code, "event.prices key")
        prices[key] = _number(price, code, f"event.prices[{key}]", positive=True)

    benchmark = data.get("benchmark")
    if benchmark is not None:
        benchmark = _number(benchmark, code, "event.benchmark", positive=True)

    halted: list[str] = []
    halted_raw = data.get("halted", ())
    if isinstance(halted_raw, Mapping):
        for sid, flag in halted_raw.items():
            key = _text(sid, code, "event.halted key")
            if not isinstance(flag, bool):
                _fail(code, f"event.halted[{key}] must be a boolean")
            if flag:
                halted.append(key)
    elif isinstance(halted_raw, (list, tuple, set, frozenset)):
        for sid in halted_raw:
            halted.append(_text(sid, code, "event.halted[]"))
    else:
        _fail(code, "event.halted must be a list or mapping")
    halted = sorted(set(halted))

    def limit_map(name: str) -> dict:
        raw = _sid_map(data.get(name, {}), code, f"event.{name}")
        result: dict = {}
        for sid, item in raw.items():
            if isinstance(item, bool):
                result[sid] = item
            else:
                result[sid] = _number(item, code, f"event.{name}[{sid}]", positive=True)
        return result

    def nonneg_map(name: str) -> dict:
        raw = _sid_map(data.get(name, {}), code, f"event.{name}")
        result: dict[str, float] = {}
        for sid, item in raw.items():
            result[sid] = _number(item, code, f"event.{name}[{sid}]", nonnegative=True)
        return result

    def positive_map(name: str) -> dict:
        raw = _sid_map(data.get(name, {}), code, f"event.{name}")
        result: dict[str, float] = {}
        for sid, item in raw.items():
            result[sid] = _number(item, code, f"event.{name}[{sid}]", positive=True)
        return result

    delistings: dict[str, dict] = {}
    raw_delistings = _sid_map(data.get("delistings", {}), code, "event.delistings")
    for sid, spec in raw_delistings.items():
        if isinstance(spec, bool):
            _fail(code, f"event.delistings[{sid}] must be a number or mapping")
        if isinstance(spec, Mapping):
            allowed = {"pending", "cash_per_share", "pending_per_share"}
            unknown = set(spec) - allowed
            if unknown:
                _fail(code, f"event.delistings[{sid}] has unknown keys")
            pending_flag = spec.get("pending", False)
            if not isinstance(pending_flag, bool):
                _fail(code, f"event.delistings[{sid}].pending must be a boolean")
            has_cash = "cash_per_share" in spec
            has_pending_amt = "pending_per_share" in spec
            if has_cash and (pending_flag or has_pending_amt):
                _fail(code, f"event.delistings[{sid}] mixes settled and pending")
            if has_cash:
                delistings[sid] = {
                    "mode": "settled",
                    "cash_per_share": _number(
                        spec["cash_per_share"],
                        code,
                        f"event.delistings[{sid}].cash_per_share",
                        nonnegative=True,
                    ),
                }
            elif pending_flag or has_pending_amt:
                amount = None
                if has_pending_amt:
                    amount = _number(
                        spec["pending_per_share"],
                        code,
                        f"event.delistings[{sid}].pending_per_share",
                        nonnegative=True,
                    )
                delistings[sid] = {"mode": "pending", "pending_per_share": amount}
            else:
                _fail(code, f"event.delistings[{sid}] requires cash_per_share or pending")
        else:
            delistings[sid] = {
                "mode": "settled",
                "cash_per_share": _number(spec, code, f"event.delistings[{sid}]", nonnegative=True),
            }

    normalized = {
        "at": at,
        "prices": prices,
        "benchmark": benchmark,
        "halted": halted,
        "limit_up": limit_map("limit_up"),
        "limit_down": limit_map("limit_down"),
        "max_quantity": nonneg_map("max_quantity"),
        "sellable": nonneg_map("sellable"),
        "dividends": nonneg_map("dividends"),
        "splits": positive_map("splits"),
        "delistings": delistings,
        "settlements": nonneg_map("settlements"),
    }
    if event_id is not None:
        normalized["event_id"] = event_id
    return normalized


def event_identity(raw_event: Mapping, normalized_event: Mapping) -> tuple[str, str]:
    """Return shared (event_id, canonical raw JSON) identity for replay and accounts."""
    event_id = normalized_event.get("event_id", normalized_event["at"])
    try:
        raw_json = canonical_json(raw_event)
    except (TypeError, ValueError) as exc:
        raise SimulationError("INVALID_EVENT", "event must be JSON serialisable") from exc
    return event_id, raw_json


def check_event_window(config: SimulationConfig, at: str) -> None:
    """Reject an event time outside the half-open [start, end_excl) window."""
    if config.start is not None and at < config.start:
        raise SimulationError("EVENT_OUT_OF_RANGE", "event is before configured start")
    if config.end_excl is not None and at >= config.end_excl:
        raise SimulationError("EVENT_OUT_OF_RANGE", "event is at or after configured end_excl")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class PositionState:
    quantity: float
    last_price: float
    last_price_at: str
    stale: bool = False


@dataclass(slots=True)
class PendingSettlement:
    sid: str
    quantity: float
    amount_per_share: float | None
    amount: float | None
    last_price: float | None
    detected_at: str

    def value(self) -> float:
        if self.amount is not None:
            return self.amount
        if self.last_price is not None:
            return self.quantity * self.last_price
        return 0.0


@dataclass(slots=True)
class KernelState:
    cash: float
    positions: dict[str, PositionState]
    pending: dict[str, PendingSettlement]
    pending_targets: list[dict]
    delisted: set[str]
    seq: int = 0
    last_event_at: str | None = None
    last_nav: float | None = None


def initial_state(config: SimulationConfig) -> KernelState:
    return KernelState(
        cash=config.initial_cash,
        positions={},
        pending={},
        pending_targets=[],
        delisted=set(),
        seq=0,
        last_event_at=None,
        last_nav=config.initial_cash,
    )


def state_to_dict(state: KernelState) -> dict:
    return {
        "cash": state.cash,
        "positions": {
            sid: {
                "quantity": pos.quantity,
                "last_price": pos.last_price,
                "last_price_at": pos.last_price_at,
                "stale": pos.stale,
            }
            for sid, pos in sorted(state.positions.items())
        },
        "pending": {
            sid: {
                "sid": item.sid,
                "quantity": item.quantity,
                "amount_per_share": item.amount_per_share,
                "amount": item.amount,
                "last_price": item.last_price,
                "detected_at": item.detected_at,
            }
            for sid, item in sorted(state.pending.items())
        },
        "pending_targets": sorted(state.pending_targets, key=lambda item: item["at"]),
        "delisted": sorted(state.delisted),
        "seq": state.seq,
        "last_event_at": state.last_event_at,
        "last_nav": state.last_nav,
    }


def _require_finite(value: Any, name: str, *, positive: bool = False, nonnegative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail("INVALID_STATE", f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        _fail("INVALID_STATE", f"{name} must be finite")
    if positive and number <= 0:
        _fail("INVALID_STATE", f"{name} must be positive")
    if nonnegative and number < 0:
        _fail("INVALID_STATE", f"{name} must be non-negative")
    return number


def state_from_dict(data: Mapping) -> KernelState:
    raw = _mapping(data, "INVALID_STATE", "state")
    positions: dict[str, PositionState] = {}
    raw_positions = _mapping(raw.get("positions"), "INVALID_STATE", "state.positions")
    for sid, item in raw_positions.items():
        key = _text(sid, "INVALID_STATE", "state.positions key")
        pos = _mapping(item, "INVALID_STATE", f"state.positions[{key}]")
        quantity = _require_finite(pos.get("quantity"), f"positions[{key}].quantity", positive=True)
        last_price = _require_finite(pos.get("last_price"), f"positions[{key}].last_price", positive=True)
        last_price_at = _text(pos.get("last_price_at"), "INVALID_STATE", f"positions[{key}].last_price_at")
        stale = pos.get("stale", False)
        if not isinstance(stale, bool):
            _fail("INVALID_STATE", f"positions[{key}].stale must be a boolean")
        positions[key] = PositionState(quantity, last_price, last_price_at, stale)
    pending: dict[str, PendingSettlement] = {}
    raw_pending = _mapping(raw.get("pending"), "INVALID_STATE", "state.pending")
    for sid, item in raw_pending.items():
        key = _text(sid, "INVALID_STATE", "state.pending key")
        spec = _mapping(item, "INVALID_STATE", f"state.pending[{key}]")
        if spec.get("sid") != key:
            _fail("INVALID_STATE", f"state.pending[{key}].sid mismatch")
        quantity = _require_finite(spec.get("quantity"), f"pending[{key}].quantity", positive=True)
        amount_per_share = spec.get("amount_per_share")
        if amount_per_share is not None:
            amount_per_share = _require_finite(
                amount_per_share, f"pending[{key}].amount_per_share", nonnegative=True
            )
        amount = spec.get("amount")
        if amount is not None:
            amount = _require_finite(amount, f"pending[{key}].amount", nonnegative=True)
        last_price = spec.get("last_price")
        if last_price is not None:
            last_price = _require_finite(last_price, f"pending[{key}].last_price", positive=True)
        detected_at = _text(spec.get("detected_at"), "INVALID_STATE", f"pending[{key}].detected_at")
        pending[key] = PendingSettlement(
            key, quantity, amount_per_share, amount, last_price, detected_at
        )
    pending_targets_raw = raw.get("pending_targets")
    if isinstance(pending_targets_raw, (str, bytes)) or not isinstance(pending_targets_raw, Sequence):
        _fail("INVALID_STATE", "state.pending_targets must be a list")
    pending_targets = [validate_target(item, code="INVALID_STATE") for item in pending_targets_raw]
    delisted_raw = raw.get("delisted")
    if isinstance(delisted_raw, (str, bytes)) or not isinstance(delisted_raw, Sequence):
        _fail("INVALID_STATE", "state.delisted must be a list")
    delisted = {_text(item, "INVALID_STATE", "state.delisted[]") for item in delisted_raw}
    seq = raw.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        _fail("INVALID_STATE", "state.seq must be a non-negative integer")
    last_event_at = raw.get("last_event_at")
    if last_event_at is not None:
        last_event_at = _text(last_event_at, "INVALID_STATE", "state.last_event_at")
    last_nav = raw.get("last_nav")
    if last_nav is not None:
        last_nav = _require_finite(last_nav, "state.last_nav", positive=True)
    return KernelState(
        cash=_require_finite(raw.get("cash"), "state.cash", nonnegative=True),
        positions=positions,
        pending=pending,
        pending_targets=pending_targets,
        delisted=delisted,
        seq=seq,
        last_event_at=last_event_at,
        last_nav=last_nav,
    )


def compute_nav(state: KernelState) -> tuple[float, float, float]:
    """Return (nav, positions_value, pending_value) from state marks."""
    positions_value = sum(pos.quantity * pos.last_price for pos in state.positions.values())
    pending_value = sum(item.value() for item in state.pending.values())
    nav = state.cash + positions_value + pending_value
    return nav, positions_value, pending_value


def validate_kernel_state(state: KernelState) -> None:
    """Check structural and accounting invariants of a kernel state."""
    if not math.isfinite(state.cash) or state.cash < -1e-9:
        _fail("INVALID_STATE", "cash must be finite and non-negative")
    if state.seq < 0:
        _fail("INVALID_STATE", "seq must be non-negative")
    for sid, pos in state.positions.items():
        if not math.isfinite(pos.quantity) or pos.quantity <= 0:
            _fail("INVALID_STATE", f"position {sid} quantity must be positive")
        if not math.isfinite(pos.last_price) or pos.last_price <= 0:
            _fail("INVALID_STATE", f"position {sid} last_price must be positive")
    for sid, item in state.pending.items():
        if sid in state.positions:
            _fail("INVALID_STATE", f"{sid} cannot be both held and pending")
        if not math.isfinite(item.quantity) or item.quantity <= 0:
            _fail("INVALID_STATE", f"pending {sid} quantity must be positive")
        if item.amount is not None and (not math.isfinite(item.amount) or item.amount < 0):
            _fail("INVALID_STATE", f"pending {sid} amount is invalid")
        if item.value() < 0 or not math.isfinite(item.value()):
            _fail("INVALID_STATE", f"pending {sid} value is invalid")
    nav, _, _ = compute_nav(state)
    if not math.isfinite(nav):
        _fail("INVALID_STATE", "nav must be finite")
    if state.last_nav is None:
        _fail("INVALID_STATE", "last_nav is required")
    if not math.isfinite(state.last_nav) or state.last_nav <= 0:
        _fail("INVALID_STATE", "last_nav must be positive")
    tolerance = 1e-6 * max(1.0, abs(nav))
    if abs(nav - state.last_nav) > tolerance:
        _fail("INVALID_STATE", f"nav accounting mismatch: recomputed {nav} vs {state.last_nav}")
