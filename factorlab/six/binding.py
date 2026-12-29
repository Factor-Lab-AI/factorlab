"""Check the same strategy, decisions and replay both at publication and at launch."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from factorlab.io.artifacts import read_rows


def evaluation_ref(strategy: Path, pin: str) -> dict:
    (row,) = [
        r for r in read_rows(strategy, "replay_ref", expected_sha=pin) if r["purpose"] == "decision"
    ]
    return row


def verify_replay(strategy: Path, pin: str, evaluation: dict, request: dict, report: dict) -> None:
    rid = evaluation["request_id"]
    if not rid or request.get("request_id") != rid or report.get("request_id") != rid:
        raise ValueError("REPLAY_ID_MISMATCH")
    response = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if hashlib.sha256(response.encode()).hexdigest() != evaluation["report_sha256"]:
        raise ValueError("REPLAY_REPORT_MISMATCH")
    payload = json.dumps(request, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if hashlib.sha256(payload.encode()).hexdigest() != evaluation["request_sha256"]:
        raise ValueError("REPLAY_REQUEST_MISMATCH")
    targets = sorted(
        [
            dict(at=r["at"], weights=json.loads(r["weights"]), target_id=r["decision_id"])
            for r in read_rows(strategy, "decision", expected_sha=pin)
            if r["purpose"] == "decision"
        ],
        key=lambda r: r["at"],
    )
    if not targets or targets != request.get("targets"):
        raise ValueError("DECISION_MISMATCH")
