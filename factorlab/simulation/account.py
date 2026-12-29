"""L5 rolling account: state machine, idempotent commands, SQLite ledger and recovery."""
from __future__ import annotations

import json
import os
import sqlite3
import uuid

from factorlab.simulation import ledger
from factorlab.simulation.errors import SimulationError
from factorlab.simulation.kernel import add_target, liquidate, step as kernel_step
from factorlab.simulation.model import (
    KernelState,
    SimulationConfig,
    canonical_json,
    check_event_window,
    config_from_payload,
    event_identity,
    initial_state,
    sha256_text,
    state_from_dict,
    state_to_dict,
    validate_event,
    validate_kernel_state,
    validate_target,
)


def _status_payload(
    account_id: str,
    status: str,
    revision: int,
    config: SimulationConfig | None,
    kernel_state: KernelState | None,
) -> dict:
    if config is None or kernel_state is None:
        return {
            "account_id": account_id,
            "state": status,
            "revision": revision,
            "seq": 0,
            "last_event_at": None,
            "initial_cash": None,
            "cash": None,
            "nav": None,
            "total_return": None,
            "positions": {},
            "pending_settlement": {},
            "pending_targets": [],
            "config": {},
            "checkpoint_seq": None,
        }
    positions = {
        sid: {
            "quantity": pos.quantity,
            "last_price": pos.last_price,
            "last_price_at": pos.last_price_at,
            "stale": pos.stale,
            "market_value": pos.quantity * pos.last_price,
        }
        for sid, pos in sorted(kernel_state.positions.items())
    }
    pending = {
        sid: {
            "sid": item.sid,
            "quantity": item.quantity,
            "amount_per_share": item.amount_per_share,
            "amount": item.amount,
            "last_price": item.last_price,
            "detected_at": item.detected_at,
            "value": item.value(),
            "estimated": item.amount is None,
            "unresolved": item.amount is None,
        }
        for sid, item in sorted(kernel_state.pending.items())
    }
    nav = kernel_state.last_nav
    total_return = (
        (nav / config.initial_cash - 1.0)
        if nav is not None and config.initial_cash > 0
        else None
    )
    return {
        "account_id": account_id,
        "state": status,
        "revision": revision,
        "seq": kernel_state.seq,
        "last_event_at": kernel_state.last_event_at,
        "initial_cash": config.initial_cash,
        "cash": kernel_state.cash,
        "nav": nav,
        "total_return": total_return,
        "positions": positions,
        "pending_settlement": pending,
        "pending_targets": [
            {key: (dict(value) if key == "weights" else value) for key, value in item.items()}
            for item in kernel_state.pending_targets
        ],
        "config": config.to_dict(),
        "checkpoint_seq": kernel_state.seq,
    }


def _parse_account_row(row: sqlite3.Row) -> dict | None:
    status = row["status"]
    if status not in ledger.VALID_CHECKPOINT_STATUSES:
        return None
    revision = row["revision"]
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        return None
    try:
        kernel_json = row["kernel_json"]
        sha = row["kernel_sha256"]
        if sha256_text(kernel_json) != sha:
            return None
        kernel_raw = json.loads(kernel_json)
        if not isinstance(kernel_raw, dict):
            return None
        config_raw = json.loads(row["config_json"])
        if not isinstance(config_raw, dict):
            return None
        config = SimulationConfig.from_dict(config_raw)
        kernel = state_from_dict(kernel_raw)
        validate_kernel_state(kernel)
    except (SimulationError, KeyError, TypeError, ValueError):
        return None
    if kernel.seq != row["seq"]:
        return None
    return {
        "status": status,
        "revision": revision,
        "seq": row["seq"],
        "config": config,
        "kernel": kernel,
    }


def _kernel_pair(config: SimulationConfig, kernel_state: KernelState) -> tuple[str, str]:
    kernel_json = canonical_json(state_to_dict(kernel_state))
    return kernel_json, sha256_text(kernel_json)


class SimulationAccount:
    """One-writer rolling simulation account backed by its private SQLite ledger."""

    def __init__(self, path, *, fault_hook=None) -> None:
        self._path = str(path)
        self._fault_hook = fault_hook

    def _hook(self, stage: str) -> None:
        if self._fault_hook is not None:
            self._fault_hook(stage)

    @classmethod
    def create(cls, path, *, account_id: str | None = None, fault_hook=None) -> "SimulationAccount":
        path_str = str(path)
        if account_id is None:
            account_id = "acct-" + uuid.uuid4().hex[:12]
        if not isinstance(account_id, str) or not account_id:
            raise SimulationError("INVALID_PAYLOAD", "account_id must be a non-empty string")
        conn = ledger.connect(path_str)
        try:
            ledger.init_schema(conn)
            conn.execute("BEGIN IMMEDIATE")
            existing = ledger.get_account_row(conn)
            if existing is not None:
                conn.execute("ROLLBACK")
                raise SimulationError("ACCOUNT_EXISTS", "account ledger already exists")
            ledger.insert_account_row(
                conn,
                account_id=account_id,
                status="created",
                revision=0,
                seq=0,
                config_json="{}",
                kernel_json="{}",
                kernel_sha256="",
            )
            conn.execute("COMMIT")
            return cls(path_str, fault_hook=fault_hook)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    @classmethod
    def open(cls, path, *, fault_hook=None) -> "SimulationAccount":
        path_str = str(path)
        if not os.path.exists(path_str):
            raise SimulationError("ACCOUNT_NOT_FOUND", "account ledger does not exist")
        conn = ledger.connect(path_str)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = ledger.get_account_row(conn)
            if row is None:
                conn.execute("ROLLBACK")
                raise SimulationError("ACCOUNT_NOT_FOUND", "account ledger does not exist")
            account_id = row["account_id"]
            if row["status"] == "created" or (
                row["status"] == "stopped"
                and row["config_json"] == "{}"
                and row["kernel_json"] == "{}"
            ):
                conn.execute("COMMIT")
                return cls(path_str, fault_hook=fault_hook)
            parsed = _parse_account_row(row)
            if parsed is not None and ledger.ledger_reconciles(
                conn, account_id, parsed["config"].initial_cash, parsed["kernel"]
            ):
                cp_row = conn.execute(
                    "SELECT state_json, state_sha256 FROM checkpoint WHERE account_id = ? AND seq = ?",
                    (account_id, parsed["kernel"].seq),
                ).fetchone()
                cp_ok = False
                if cp_row is not None:
                    cp = ledger.parse_checkpoint_state(
                        cp_row["state_json"], cp_row["state_sha256"]
                    )
                    if (
                        cp is not None
                        and cp["status"] == parsed["status"]
                        and cp["revision"] == parsed["revision"]
                        and canonical_json(state_to_dict(cp["kernel"]))
                        == canonical_json(state_to_dict(parsed["kernel"]))
                        and canonical_json(cp["config"].to_dict())
                        == canonical_json(parsed["config"].to_dict())
                    ):
                        cp_ok = True
                if not cp_ok:
                    ledger.write_checkpoint(
                        conn,
                        account_id,
                        parsed["status"],
                        parsed["revision"],
                        parsed["config"],
                        parsed["kernel"],
                    )
                conn.execute("COMMIT")
                return cls(path_str, fault_hook=fault_hook)

            max_event_seq = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM event WHERE account_id = ?", (account_id,)
            ).fetchone()[0]
            cp_rows = conn.execute(
                "SELECT seq, state_json, state_sha256 FROM checkpoint WHERE account_id = ? ORDER BY seq DESC",
                (account_id,),
            ).fetchall()
            restored = None
            for cp_row in cp_rows:
                if cp_row["seq"] != max_event_seq:
                    continue
                cp = ledger.parse_checkpoint_state(cp_row["state_json"], cp_row["state_sha256"])
                if cp is None:
                    continue
                if not ledger.ledger_reconciles(
                    conn, account_id, cp["config"].initial_cash, cp["kernel"]
                ):
                    continue
                restored = cp
                break
            if restored is None:
                conn.execute("ROLLBACK")
                raise SimulationError("CHECKPOINT_INVALID", "no valid checkpoint to recover account")
            restored_status = "paused" if restored["status"] == "running" else restored["status"]
            restored_revision = restored["revision"] + 1
            config = restored["config"]
            kernel_state = restored["kernel"]
            kernel_json, kernel_sha = _kernel_pair(config, kernel_state)
            ledger.update_account_row(
                conn,
                account_id,
                status=restored_status,
                revision=restored_revision,
                seq=kernel_state.seq,
                config_json=canonical_json(config.to_dict()),
                kernel_json=kernel_json,
                kernel_sha256=kernel_sha,
            )
            ledger.write_positions(conn, account_id, kernel_state)
            ledger.write_checkpoint(
                conn, account_id, restored_status, restored_revision, config, kernel_state
            )
            conn.execute("COMMIT")
            return cls(path_str, fault_hook=fault_hook)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def command(
        self,
        action: str,
        payload: dict | None = None,
        command_id: str | None = None,
        *,
        expected_revision: int | None = None,
    ) -> dict:
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            payload = None
        conn = ledger.connect(self._path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = ledger.get_account_row(conn)
            if row is None:
                conn.execute("ROLLBACK")
                raise SimulationError("ACCOUNT_NOT_FOUND", "account ledger does not exist")
            account_id = row["account_id"]
            current_status = row["status"]
            current_revision = row["revision"]
            action_text = action if isinstance(action, str) else str(action)

            def fail(code: str, detail: str) -> dict:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                return {
                    "ok": False,
                    "error": code,
                    "command_id": command_id,
                    "action": action_text,
                    "state": current_status,
                    "revision": current_revision,
                    "detail": detail,
                }

            if payload is None:
                return fail("INVALID_PAYLOAD", "payload must be a mapping")
            if not isinstance(command_id, str) or not command_id:
                return fail("INVALID_PAYLOAD", "command_id must be a non-empty string")
            try:
                payload_json = canonical_json(payload)
            except (TypeError, ValueError):
                return fail("INVALID_PAYLOAD", "payload must be JSON serialisable")

            existing = conn.execute(
                "SELECT action, payload_json, receipt_json FROM command "
                "WHERE account_id = ? AND command_id = ?",
                (account_id, command_id),
            ).fetchone()
            if existing is not None:
                if existing["action"] == action_text and existing["payload_json"] == payload_json:
                    receipt = json.loads(existing["receipt_json"])
                    conn.execute("ROLLBACK")
                    return receipt
                return fail("IDEMPOTENCY_CONFLICT", "command_id was already used with different content")

            if action_text not in ("start", "pause", "resume", "stop"):
                return fail("INVALID_ACTION", f"unknown action {action_text}")
            if expected_revision is not None:
                if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
                    return fail("INVALID_PAYLOAD", "expected_revision must be an integer")
                if expected_revision != current_revision:
                    return fail("STALE_REVISION", "expected_revision does not match current revision")

            new_revision = current_revision + 1
            config: SimulationConfig | None = None
            kernel_state: KernelState | None = None
            new_status = current_status
            outcome: dict | None = None
            outcome_state: KernelState | None = None
            raw_event_json: str | None = None

            try:
                if action_text == "start":
                    if current_status != "created":
                        return fail("INVALID_TRANSITION", "start requires created state")
                    config = config_from_payload(payload, code="INVALID_PAYLOAD")
                    kernel_state = initial_state(config)
                    new_status = "running"
                elif action_text == "pause":
                    if current_status != "running":
                        return fail("INVALID_TRANSITION", "pause requires running state")
                    parsed = _parse_account_row(row)
                    if parsed is None:
                        return fail("CHECKPOINT_INVALID", "account state failed validation")
                    config = parsed["config"]
                    kernel_state = parsed["kernel"]
                    new_status = "paused"
                elif action_text == "resume":
                    if current_status != "paused":
                        return fail("INVALID_TRANSITION", "resume requires paused state")
                    parsed = _parse_account_row(row)
                    if parsed is None:
                        return fail("CHECKPOINT_INVALID", "account state failed validation")
                    config = parsed["config"]
                    kernel_state = parsed["kernel"]
                    new_status = "running"
                else:  # stop
                    if current_status not in ("created", "running", "paused"):
                        return fail("INVALID_TRANSITION", "stop requires created, running or paused state")
                    new_status = "stopped"
                    if current_status != "created":
                        parsed = _parse_account_row(row)
                        if parsed is None:
                            return fail("CHECKPOINT_INVALID", "account state failed validation")
                        config = parsed["config"]
                        kernel_state = parsed["kernel"]
                        if config.liquidate_on_stop and kernel_state.positions:
                            at = kernel_state.last_event_at or ""
                            outcome_state, outcome = liquidate(kernel_state, config, at)
                            if outcome is not None:
                                kernel_state = outcome_state
                                raw_event_json = canonical_json(
                                    {
                                        "at": at,
                                        "prices": {},
                                        "event_id": outcome["event_id"],
                                        "reason": "stop_liquidation",
                                    }
                                )
            except SimulationError as exc:
                return fail(exc.code, exc.detail)

            receipt: dict
            if config is not None and kernel_state is not None:
                assert action_text != "stop" or kernel_state is not None
                if outcome is not None and raw_event_json is not None:
                    result = {"ok": True, "revision": new_revision, **outcome}
                    result_json = canonical_json(result)
                    self._hook("before_checkpoint")
                    ledger.write_event_ledger(
                        conn,
                        account_id,
                        outcome,
                        kernel_state,
                        raw_event_json,
                        result_json,
                    )
                else:
                    self._hook("before_checkpoint")
                ledger.write_checkpoint(
                    conn, account_id, new_status, new_revision, config, kernel_state
                )
                kernel_json, kernel_sha = _kernel_pair(config, kernel_state)
                ledger.update_account_row(
                    conn,
                    account_id,
                    status=new_status,
                    revision=new_revision,
                    seq=kernel_state.seq,
                    config_json=canonical_json(config.to_dict()),
                    kernel_json=kernel_json,
                    kernel_sha256=kernel_sha,
                )
                status_snapshot = _status_payload(
                    account_id, new_status, new_revision, config, kernel_state
                )
            else:
                ledger.update_account_row(
                    conn,
                    account_id,
                    status=new_status,
                    revision=new_revision,
                    seq=0,
                    config_json="{}",
                    kernel_json="{}",
                    kernel_sha256="",
                )
                status_snapshot = _status_payload(account_id, new_status, new_revision, None, None)

            receipt = {
                "ok": True,
                "command_id": command_id,
                "action": action_text,
                "state": new_status,
                "revision": new_revision,
                "status": status_snapshot,
            }
            receipt_json = canonical_json(receipt)
            conn.execute(
                "INSERT INTO command (account_id, command_id, action, payload_json, receipt_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (account_id, command_id, action_text, payload_json, receipt_json),
            )
            self._hook("before_commit")
            conn.execute("COMMIT")
            self._hook("after_commit")
            return json.loads(receipt_json)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def submit_target(self, target) -> dict:
        try:
            normalized = validate_target(target)
        except SimulationError as exc:
            return {"ok": False, "error": exc.code, "detail": exc.detail}
        weights_json = canonical_json(normalized["weights"])
        conn = ledger.connect(self._path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = ledger.get_account_row(conn)
            if row is None:
                conn.execute("ROLLBACK")
                raise SimulationError("ACCOUNT_NOT_FOUND", "account ledger does not exist")
            account_id = row["account_id"]
            status = row["status"]
            revision = row["revision"]

            def fail(code: str, detail: str) -> dict:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                return {
                    "ok": False,
                    "error": code,
                    "detail": detail,
                    "state": status,
                    "revision": revision,
                }

            target_id = normalized.get("target_id") or normalized["at"]
            existing = conn.execute(
                "SELECT target_id, at, weights_json, receipt_json FROM target "
                "WHERE account_id = ? AND target_key = ?",
                (account_id, target_id),
            ).fetchone()
            if existing is not None:
                if (
                    existing["at"] == normalized["at"]
                    and existing["weights_json"] == weights_json
                ):
                    receipt = json.loads(existing["receipt_json"])
                    conn.execute("ROLLBACK")
                    return receipt
                return fail("TARGET_CONFLICT", "target id already used with different content")
            same_at = conn.execute(
                "SELECT target_id FROM target WHERE account_id = ? AND at = ? LIMIT 1",
                (account_id, normalized["at"]),
            ).fetchone()
            if same_at is not None:
                return fail("TARGET_CONFLICT", "a target is already registered at this time")
            if status not in ("running", "paused"):
                return fail("INVALID_STATE", "target requires running or paused state")
            parsed = _parse_account_row(row)
            if parsed is None:
                return fail("CHECKPOINT_INVALID", "account state failed validation")
            config = parsed["config"]
            kernel_state = parsed["kernel"]
            try:
                new_kernel = add_target(kernel_state, normalized)
            except SimulationError as exc:
                return fail(exc.code, exc.detail)
            new_revision = revision + 1
            self._hook("before_checkpoint")
            ledger.write_checkpoint(conn, account_id, status, new_revision, config, new_kernel)
            kernel_json, kernel_sha = _kernel_pair(config, new_kernel)
            ledger.update_account_row(
                conn,
                account_id,
                status=status,
                revision=new_revision,
                seq=new_kernel.seq,
                config_json=canonical_json(config.to_dict()),
                kernel_json=kernel_json,
                kernel_sha256=kernel_sha,
            )
            receipt = {
                "ok": True,
                "target_id": target_id,
                "at": normalized["at"],
                "weights": normalized["weights"],
                "revision": new_revision,
                "state": status,
                "status": _status_payload(account_id, status, new_revision, config, new_kernel),
            }
            receipt_json = canonical_json(receipt)
            conn.execute(
                "INSERT INTO target (account_id, target_key, target_id, at, weights_json, receipt_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (account_id, target_id, target_id, normalized["at"], weights_json, receipt_json),
            )
            self._hook("before_commit")
            conn.execute("COMMIT")
            self._hook("after_commit")
            return json.loads(receipt_json)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def process_event(self, event) -> dict:
        normalized = validate_event(event)
        event_id, raw_event_json = event_identity(event, normalized)
        conn = ledger.connect(self._path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = ledger.get_account_row(conn)
            if row is None:
                conn.execute("ROLLBACK")
                raise SimulationError("ACCOUNT_NOT_FOUND", "account ledger does not exist")
            account_id = row["account_id"]
            status = row["status"]
            revision = row["revision"]
            at = normalized["at"]
            existing = conn.execute(
                "SELECT event_json, result_json FROM event WHERE account_id = ? AND event_id = ?",
                (account_id, event_id),
            ).fetchone()
            if existing is not None:
                if existing["event_json"] == raw_event_json:
                    result = json.loads(existing["result_json"])
                    conn.execute("ROLLBACK")
                    return result
                conn.execute("ROLLBACK")
                raise SimulationError("EVENT_CONFLICT", "event_id already exists with different content")
            if status != "running":
                conn.execute("ROLLBACK")
                raise SimulationError("INVALID_STATE", f"cannot process event in state {status}")
            parsed = _parse_account_row(row)
            if parsed is None:
                conn.execute("ROLLBACK")
                raise SimulationError("CHECKPOINT_INVALID", "account state failed validation")
            config = parsed["config"]
            kernel_state = parsed["kernel"]
            check_event_window(config, at)
            if kernel_state.last_event_at is not None and at <= kernel_state.last_event_at:
                conn.execute("ROLLBACK")
                raise SimulationError(
                    "EVENTS_NOT_ASCENDING", "event time must be strictly after the last event"
                )
            self._hook("before_match")
            new_state, outcome = kernel_step(kernel_state, config, event)
            self._hook("after_match")
            new_revision = revision + 1
            result = {"ok": True, "revision": new_revision, **outcome}
            result_json = canonical_json(result)
            ledger.write_event_ledger(conn, account_id, outcome, new_state, raw_event_json, result_json)
            self._hook("before_checkpoint")
            ledger.write_checkpoint(conn, account_id, "running", new_revision, config, new_state)
            kernel_json, kernel_sha = _kernel_pair(config, new_state)
            ledger.update_account_row(
                conn,
                account_id,
                status="running",
                revision=new_revision,
                seq=new_state.seq,
                config_json=canonical_json(config.to_dict()),
                kernel_json=kernel_json,
                kernel_sha256=kernel_sha,
            )
            self._hook("before_commit")
            conn.execute("COMMIT")
            self._hook("after_commit")
            return result
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def status(self) -> dict:
        conn = ledger.connect(self._path, readonly=True)
        try:
            row = ledger.get_account_row(conn)
            if row is None:
                raise SimulationError("ACCOUNT_NOT_FOUND", "account ledger does not exist")
            if row["status"] == "created" or (
                row["status"] == "stopped"
                and row["config_json"] == "{}"
                and row["kernel_json"] == "{}"
            ):
                return _status_payload(row["account_id"], row["status"], row["revision"], None, None)
            parsed = _parse_account_row(row)
            if parsed is None:
                raise SimulationError("CHECKPOINT_INVALID", "account state failed validation")
            return _status_payload(
                row["account_id"],
                parsed["status"],
                parsed["revision"],
                parsed["config"],
                parsed["kernel"],
            )
        finally:
            conn.close()

    def _read(self, reader) -> list[dict]:
        conn = ledger.connect(self._path, readonly=True)
        try:
            row = ledger.get_account_row(conn)
            if row is None:
                raise SimulationError("ACCOUNT_NOT_FOUND", "account ledger does not exist")
            return reader(conn, row["account_id"])
        finally:
            conn.close()

    def events(self) -> list[dict]:
        return self._read(ledger.read_events)

    def orders(self) -> list[dict]:
        return self._read(ledger.read_orders)

    def fills(self) -> list[dict]:
        return self._read(ledger.read_fills)

    def cash_flows(self) -> list[dict]:
        return self._read(ledger.read_cash_flows)

    def nav(self) -> list[dict]:
        return self._read(ledger.read_nav)

    def benchmark(self) -> list[dict]:
        return self._read(ledger.read_benchmark)

    def positions(self) -> list[dict]:
        return self._read(ledger.read_positions)
