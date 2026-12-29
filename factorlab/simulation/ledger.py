"""SQLite private mutable ledger for L5 rolling accounts."""
from __future__ import annotations

import json
import sqlite3
from urllib.parse import quote

from factorlab.simulation.errors import SimulationError
from factorlab.simulation.model import (
    KernelState,
    SimulationConfig,
    canonical_json,
    sha256_text,
    state_from_dict,
    state_to_dict,
    validate_kernel_state,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS account (
    account_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    revision INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    config_json TEXT NOT NULL,
    kernel_json TEXT NOT NULL,
    kernel_sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event (
    account_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    event_id TEXT NOT NULL,
    at TEXT NOT NULL,
    event_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    result_sha256 TEXT NOT NULL,
    PRIMARY KEY (account_id, seq),
    UNIQUE (account_id, event_id)
);
CREATE TABLE IF NOT EXISTS orders (
    account_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    at TEXT NOT NULL,
    sid TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity REAL NOT NULL,
    requested_quantity REAL NOT NULL,
    filled_quantity REAL NOT NULL,
    cancelled_quantity REAL NOT NULL,
    status TEXT NOT NULL,
    reason TEXT,
    target_at TEXT,
    target_id TEXT,
    PRIMARY KEY (account_id, order_id)
);
CREATE TABLE IF NOT EXISTS fill (
    account_id TEXT NOT NULL,
    fill_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    at TEXT NOT NULL,
    sid TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity REAL NOT NULL,
    price REAL NOT NULL,
    fill_price REAL NOT NULL,
    fee REAL NOT NULL,
    slippage REAL NOT NULL,
    notional REAL NOT NULL,
    target_at TEXT,
    target_id TEXT,
    PRIMARY KEY (account_id, fill_id)
);
CREATE TABLE IF NOT EXISTS cash_flow (
    account_id TEXT NOT NULL,
    flow_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    flow_index INTEGER NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    sid TEXT,
    amount REAL NOT NULL,
    PRIMARY KEY (account_id, flow_id)
);
CREATE TABLE IF NOT EXISTS position (
    account_id TEXT NOT NULL,
    sid TEXT NOT NULL,
    quantity REAL NOT NULL,
    last_price REAL NOT NULL,
    last_price_at TEXT NOT NULL,
    stale INTEGER NOT NULL,
    market_value REAL NOT NULL,
    PRIMARY KEY (account_id, sid)
);
CREATE TABLE IF NOT EXISTS nav (
    account_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    at TEXT NOT NULL,
    nav REAL NOT NULL,
    cash REAL NOT NULL,
    positions_value REAL NOT NULL,
    pending_value REAL NOT NULL,
    stale_json TEXT NOT NULL,
    unresolved_pending INTEGER NOT NULL,
    benchmark REAL,
    gross_exposure REAL,
    positions_json TEXT NOT NULL,
    PRIMARY KEY (account_id, seq)
);
CREATE TABLE IF NOT EXISTS benchmark (
    account_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    at TEXT NOT NULL,
    value REAL,
    PRIMARY KEY (account_id, seq)
);
CREATE TABLE IF NOT EXISTS checkpoint (
    account_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    state_json TEXT NOT NULL,
    state_sha256 TEXT NOT NULL,
    revision INTEGER NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (account_id, seq)
);
CREATE TABLE IF NOT EXISTS command (
    account_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    action TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    receipt_json TEXT NOT NULL,
    PRIMARY KEY (account_id, command_id)
);
CREATE TABLE IF NOT EXISTS target (
    account_id TEXT NOT NULL,
    target_key TEXT NOT NULL,
    target_id TEXT NOT NULL,
    at TEXT NOT NULL,
    weights_json TEXT NOT NULL,
    receipt_json TEXT NOT NULL,
    PRIMARY KEY (account_id, target_key)
);
"""

VALID_CHECKPOINT_STATUSES = ("running", "paused", "stopped", "completed")


def connect(path, *, readonly: bool = False, timeout: float = 5.0) -> sqlite3.Connection:
    if readonly:
        uri = f"file:{quote(str(path), safe='/')}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=timeout, isolation_level=None)
    else:
        conn = sqlite3.connect(str(path), timeout=timeout, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def get_account_row(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM account LIMIT 1").fetchone()


def insert_account_row(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    status: str,
    revision: int,
    seq: int,
    config_json: str,
    kernel_json: str,
    kernel_sha256: str,
) -> None:
    conn.execute(
        "INSERT INTO account (account_id, status, revision, seq, config_json, kernel_json, kernel_sha256) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (account_id, status, revision, seq, config_json, kernel_json, kernel_sha256),
    )


def update_account_row(
    conn: sqlite3.Connection,
    account_id: str,
    *,
    status: str,
    revision: int,
    seq: int,
    config_json: str,
    kernel_json: str,
    kernel_sha256: str,
) -> None:
    conn.execute(
        "UPDATE account SET status = ?, revision = ?, seq = ?, config_json = ?, kernel_json = ?, "
        "kernel_sha256 = ? WHERE account_id = ?",
        (status, revision, seq, config_json, kernel_json, kernel_sha256, account_id),
    )


def build_checkpoint_state(
    status: str, revision: int, config: SimulationConfig, kernel_state: KernelState
) -> tuple[dict, str, str]:
    obj = {
        "status": status,
        "revision": revision,
        "seq": kernel_state.seq,
        "config": config.to_dict(),
        "kernel": state_to_dict(kernel_state),
    }
    state_json = canonical_json(obj)
    return obj, state_json, sha256_text(state_json)


def parse_checkpoint_state(state_json: object, expected_sha: object) -> dict | None:
    if not isinstance(state_json, str) or not isinstance(expected_sha, str):
        return None
    if sha256_text(state_json) != expected_sha:
        return None
    try:
        obj = json.loads(state_json)
    except (TypeError, ValueError):
        return None
    if not isinstance(obj, dict):
        return None
    try:
        if canonical_json(obj) != state_json:
            return None
        status = obj.get("status")
        if status not in VALID_CHECKPOINT_STATUSES:
            return None
        revision = obj.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            return None
        seq = obj.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            return None
        config_raw = obj.get("config")
        if not isinstance(config_raw, dict):
            return None
        config = SimulationConfig.from_dict(config_raw)
        kernel_raw = obj.get("kernel")
        if not isinstance(kernel_raw, dict):
            return None
        kernel = state_from_dict(kernel_raw)
        validate_kernel_state(kernel)
        if kernel.seq != seq:
            return None
    except (SimulationError, KeyError, TypeError, ValueError):
        return None
    return {
        "status": status,
        "revision": revision,
        "seq": seq,
        "config": config,
        "kernel": kernel,
    }


def ledger_reconciles(
    conn: sqlite3.Connection,
    account_id: str,
    initial_cash: float,
    kernel_state: KernelState,
) -> bool:
    seq = kernel_state.seq
    event_row = conn.execute(
        "SELECT COUNT(*), COALESCE(MAX(seq), 0) FROM event WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    if event_row is None or event_row[0] != seq or event_row[1] != seq:
        return False
    nav_count = conn.execute(
        "SELECT COUNT(*) FROM nav WHERE account_id = ?", (account_id,)
    ).fetchone()[0]
    bench_count = conn.execute(
        "SELECT COUNT(*) FROM benchmark WHERE account_id = ?", (account_id,)
    ).fetchone()[0]
    expected = 0 if seq == 0 else seq
    if nav_count != expected or bench_count != expected:
        return False
    if seq > 0:
        nav_row = conn.execute(
            "SELECT nav FROM nav WHERE account_id = ? AND seq = ?", (account_id, seq)
        ).fetchone()
        if nav_row is None or kernel_state.last_nav is None:
            return False
        if abs(nav_row[0] - kernel_state.last_nav) > 1e-6 * max(1.0, abs(kernel_state.last_nav)):
            return False
    flow_sum = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM cash_flow WHERE account_id = ?", (account_id,)
    ).fetchone()[0]
    if abs((initial_cash + flow_sum) - kernel_state.cash) > 1e-6 * max(
        1.0, abs(kernel_state.cash)
    ):
        return False
    rows = conn.execute(
        "SELECT sid, quantity, last_price, stale FROM position WHERE account_id = ?",
        (account_id,),
    ).fetchall()
    positions = {row["sid"]: row for row in rows}
    if set(positions) != set(kernel_state.positions):
        return False
    for sid, pos in kernel_state.positions.items():
        row = positions[sid]
        if abs(row["quantity"] - pos.quantity) > 1e-6 * max(1.0, abs(pos.quantity)):
            return False
        if abs(row["last_price"] - pos.last_price) > 1e-6 * max(1.0, abs(pos.last_price)):
            return False
        if bool(row["stale"]) != bool(pos.stale):
            return False
    return True


def write_checkpoint(
    conn: sqlite3.Connection,
    account_id: str,
    status: str,
    revision: int,
    config: SimulationConfig,
    kernel_state: KernelState,
) -> str:
    _, state_json, sha = build_checkpoint_state(status, revision, config, kernel_state)
    parsed = parse_checkpoint_state(state_json, sha)
    if parsed is None:
        raise SimulationError("CHECKPOINT_INVALID", "checkpoint state failed validation")
    if not ledger_reconciles(conn, account_id, config.initial_cash, parsed["kernel"]):
        raise SimulationError("CHECKPOINT_INVALID", "ledger does not reconcile with checkpoint")
    conn.execute(
        "INSERT OR REPLACE INTO checkpoint (account_id, seq, state_json, state_sha256, revision, status) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (account_id, parsed["seq"], state_json, sha, revision, status),
    )
    return sha


def write_event_ledger(
    conn: sqlite3.Connection,
    account_id: str,
    outcome: dict,
    new_state: KernelState,
    raw_event_json: str,
    result_json: str,
) -> None:
    seq = outcome["seq"]
    at = outcome["at"]
    conn.execute(
        "INSERT INTO event (account_id, seq, event_id, at, event_json, result_json, result_sha256) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            account_id,
            seq,
            outcome["event_id"],
            at,
            raw_event_json,
            result_json,
            sha256_text(result_json),
        ),
    )
    for order in outcome["orders"]:
        conn.execute(
            "INSERT INTO orders (account_id, order_id, seq, at, sid, side, quantity, "
            "requested_quantity, filled_quantity, cancelled_quantity, status, reason, target_at, target_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                account_id,
                order["order_id"],
                seq,
                at,
                order["sid"],
                order["side"],
                order["quantity"],
                order["requested_quantity"],
                order["filled_quantity"],
                order["cancelled_quantity"],
                order["status"],
                order["reason"],
                order["target_at"],
                order["target_id"],
            ),
        )
    for fill in outcome["fills"]:
        conn.execute(
            "INSERT INTO fill (account_id, fill_id, order_id, seq, at, sid, side, quantity, price, "
            "fill_price, fee, slippage, notional, target_at, target_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                account_id,
                fill["fill_id"],
                fill["order_id"],
                seq,
                at,
                fill["sid"],
                fill["side"],
                fill["quantity"],
                fill["price"],
                fill["fill_price"],
                fill["fee"],
                fill["slippage"],
                fill["notional"],
                fill["target_at"],
                fill["target_id"],
            ),
        )
    for index, flow in enumerate(outcome["cash_flows"]):
        conn.execute(
            "INSERT INTO cash_flow (account_id, flow_id, seq, flow_index, at, kind, sid, amount) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                account_id,
                f"cf{seq}:{index}",
                seq,
                index,
                flow["at"],
                flow["kind"],
                flow["sid"],
                flow["amount"],
            ),
        )
    nav = outcome["nav"]
    conn.execute(
        "INSERT INTO nav (account_id, seq, at, nav, cash, positions_value, pending_value, stale_json, "
        "unresolved_pending, benchmark, gross_exposure, positions_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            account_id,
            seq,
            nav["at"],
            nav["nav"],
            nav["cash"],
            nav["positions_value"],
            nav["pending_value"],
            canonical_json(nav["stale"]),
            1 if nav["unresolved_pending"] else 0,
            nav["benchmark"],
            nav["gross_exposure"],
            canonical_json(nav["positions"]),
        ),
    )
    bench = outcome["benchmark"]
    conn.execute(
        "INSERT INTO benchmark (account_id, seq, at, value) VALUES (?, ?, ?, ?)",
        (account_id, seq, bench["at"], bench["value"]),
    )
    write_positions(conn, account_id, new_state)


def write_positions(conn: sqlite3.Connection, account_id: str, state: KernelState) -> None:
    conn.execute("DELETE FROM position WHERE account_id = ?", (account_id,))
    for sid, pos in sorted(state.positions.items()):
        conn.execute(
            "INSERT INTO position (account_id, sid, quantity, last_price, last_price_at, stale, market_value) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                account_id,
                sid,
                pos.quantity,
                pos.last_price,
                pos.last_price_at,
                1 if pos.stale else 0,
                pos.quantity * pos.last_price,
            ),
        )


def read_events(conn: sqlite3.Connection, account_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT seq, event_id, at, event_json, result_json FROM event "
        "WHERE account_id = ? ORDER BY seq",
        (account_id,),
    ).fetchall()
    return [
        {
            "seq": row["seq"],
            "event_id": row["event_id"],
            "at": row["at"],
            "event": json.loads(row["event_json"]),
            "result": json.loads(row["result_json"]),
        }
        for row in rows
    ]


def read_orders(conn: sqlite3.Connection, account_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM orders WHERE account_id = ? ORDER BY seq, order_id",
        (account_id,),
    ).fetchall()
    return [
        {
            "order_id": row["order_id"],
            "seq": row["seq"],
            "at": row["at"],
            "sid": row["sid"],
            "side": row["side"],
            "quantity": row["quantity"],
            "requested_quantity": row["requested_quantity"],
            "filled_quantity": row["filled_quantity"],
            "cancelled_quantity": row["cancelled_quantity"],
            "status": row["status"],
            "reason": row["reason"],
            "target_at": row["target_at"],
            "target_id": row["target_id"],
        }
        for row in rows
    ]


def read_fills(conn: sqlite3.Connection, account_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM fill WHERE account_id = ? ORDER BY seq, fill_id",
        (account_id,),
    ).fetchall()
    return [
        {
            "fill_id": row["fill_id"],
            "order_id": row["order_id"],
            "seq": row["seq"],
            "at": row["at"],
            "sid": row["sid"],
            "side": row["side"],
            "quantity": row["quantity"],
            "price": row["price"],
            "fill_price": row["fill_price"],
            "fee": row["fee"],
            "slippage": row["slippage"],
            "notional": row["notional"],
            "target_at": row["target_at"],
            "target_id": row["target_id"],
        }
        for row in rows
    ]


def read_cash_flows(conn: sqlite3.Connection, account_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT seq, at, kind, sid, amount FROM cash_flow WHERE account_id = ? "
        "ORDER BY seq, flow_index",
        (account_id,),
    ).fetchall()
    return [
        {
            "seq": row["seq"],
            "at": row["at"],
            "kind": row["kind"],
            "sid": row["sid"],
            "amount": row["amount"],
        }
        for row in rows
    ]


def read_nav(conn: sqlite3.Connection, account_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM nav WHERE account_id = ? ORDER BY seq",
        (account_id,),
    ).fetchall()
    return [
        {
            "seq": row["seq"],
            "at": row["at"],
            "nav": row["nav"],
            "cash": row["cash"],
            "positions_value": row["positions_value"],
            "pending_value": row["pending_value"],
            "stale": json.loads(row["stale_json"]),
            "unresolved_pending": bool(row["unresolved_pending"]),
            "benchmark": row["benchmark"],
            "gross_exposure": row["gross_exposure"],
            "positions": json.loads(row["positions_json"]),
        }
        for row in rows
    ]


def read_benchmark(conn: sqlite3.Connection, account_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT seq, at, value FROM benchmark WHERE account_id = ? ORDER BY seq",
        (account_id,),
    ).fetchall()
    return [{"seq": row["seq"], "at": row["at"], "value": row["value"]} for row in rows]


def read_positions(conn: sqlite3.Connection, account_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM position WHERE account_id = ? ORDER BY sid",
        (account_id,),
    ).fetchall()
    return [
        {
            "sid": row["sid"],
            "quantity": row["quantity"],
            "last_price": row["last_price"],
            "last_price_at": row["last_price_at"],
            "stale": bool(row["stale"]),
            "market_value": row["market_value"],
        }
        for row in rows
    ]
