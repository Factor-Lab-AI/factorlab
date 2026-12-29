#!/usr/bin/env python3
"""Compare fees and final NAV from two specified, verified FactorLab releases."""

from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import file_digest
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile


class Arguments(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(2, '{"error": "INVALID_ARGUMENTS", "stage": "compare_costs"}\n')


class Error(Exception):
    """Public error codes only."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise Error(code)


def local_file(path: Path) -> Path:
    require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1, "UNSAFE_PATH")
    return path


def stage(project: Path, copy: Path, run_ids: tuple[str, str]) -> None:
    """Copy only the two immutable runs and the metadata required by verify."""
    for name in ("factorlab.toml", "artifacts/current.json"):
        target = copy / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local_file(project / name), target)
    index = json.loads((copy / "artifacts/current.json").read_bytes())
    require(index["run_id"] == run_ids[1], "CURRENT_MISMATCH")
    for run_id in run_ids:
        require(run_id in index["runs"], "RUN_NOT_FOUND")
        origin = project / "artifacts/runs" / run_id
        require(origin.resolve() == origin and origin.is_dir(), "UNSAFE_PATH")
        for path in origin.rglob("*"):
            require(not path.is_symlink(), "UNSAFE_PATH")
            if path.is_dir():
                continue
            target = copy / path.relative_to(project)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(local_file(path), target)


def verified(python: Path, copy: Path, run_id: str) -> dict:
    home = str(copy.parent)
    env = {"HOME": home, "CODEX_HOME": home, "TMPDIR": home, "PATH": "/usr/bin:/bin",
           "LANG": "en_US.UTF-8", "FACTORLAB_ENABLE_MODEL_CALLS": "0"}
    proc = subprocess.run([python, "-I", "-B", "-m", "factorlab", "verify", "--run", run_id],
                          env=env, cwd=copy, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    require(proc.returncode == 0, "VERIFY_FAILED")
    receipt = json.loads(proc.stdout)
    key = f"simulation/ledger/{run_id}"
    require(receipt["run_id"] == run_id and key in receipt["releases"], "RUN_MISMATCH")
    return receipt


def number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def close(observed: object, expected: float) -> bool:
    return number(observed) and abs(observed - expected) <= 1e-12


def checked_fee(fill: dict, request: dict) -> float:
    seq, side, quantity = fill["seq"], fill["side"], fill["quantity"]
    events = request["events"]
    require(type(seq) is int and 1 <= seq <= len(events) and side in ("buy", "sell")
            and number(quantity) and quantity > 0, "FILL_MISMATCH")
    event = events[seq - 1]
    quote = event["prices"].get(fill["sid"])
    require(fill["at"] == event["at"] and number(quote) and quote > 0
            and quote == fill["price"], "FILL_MISMATCH")
    slip_rate = request["slippage_bps"] / 10000.0
    price = quote * (1 + slip_rate if side == "buy" else 1 - slip_rate)
    notional = quantity * price
    fee = notional * (request["fee_bps"] / 10000.0)
    require(close(fill["fill_price"], price) and close(fill["notional"], notional)
            and close(fill["slippage"], quantity * quote * slip_rate)
            and close(fill["fee"], fee), "FILL_MISMATCH")
    return fill["fee"]


def final_nav(db: sqlite3.Connection, report: dict) -> float:
    """The marked account value includes cash, positions and pending settlement."""
    seq, at, value, cash = db.execute("SELECT seq, at, nav, cash FROM nav ORDER BY seq DESC LIMIT 1").fetchone()
    end = report["nav"][-1]
    require(seq == end["seq"] == report["event_count"] and at == end["at"]
            and cash == end["cash"] == report["cash"] and value == end["nav"] == report["final_nav"]
            and close(value, cash + end["positions_value"] + end["pending_value"]), "NAV_MISMATCH")
    return value


def replay_details(db: sqlite3.Connection, run: dict, request: dict, report: dict) -> dict:
    """Expose only checked metadata from this release, never data from a running account."""
    initial = request["initial_cash"]
    config = report["config"]
    require(number(report["cash"]) and number(initial) and initial > 0
            and number(report["initial_cash"]) and number(config["initial_cash"])
            and initial == report["initial_cash"] == config["initial_cash"], "REPLAY_MISMATCH")
    benchmark = request["benchmark"]
    require(isinstance(benchmark, str) and bool(benchmark)
            and benchmark == report["benchmark"] == config["benchmark"], "REPLAY_MISMATCH")
    events = report["event_count"]
    nav_rows, = db.execute("SELECT count(*) FROM nav").fetchone()
    require(type(events) is int and events > 0
            and events == len(request["events"]) == len(report["nav"]) == nav_rows, "REPLAY_MISMATCH")
    pin = run["releases"][f"simulation/ledger/{run['run_id']}"]
    require(isinstance(pin, str) and bool(re.fullmatch(r"[0-9a-f]{64}", pin)), "LEDGER_MISMATCH")
    return dict(last_cash=report["cash"], initial_cash=initial, benchmark=benchmark,
                event_count=events, status=report["status"], release_sha256=pin)


def summarize(db: sqlite3.Connection, run: dict, *, details: bool = False) -> dict:
    (request_json, report_json), = db.execute("SELECT request, report FROM replay")
    request, report = json.loads(request_json), json.loads(report_json)
    require(request["request_id"] == report["request_id"] and report["status"] == "completed",
            "REPLAY_MISMATCH")
    for key in ("fee_bps", "slippage_bps"):
        rate = request[key]
        require(number(rate) and 0 <= rate < 10000 and report["config"][key] == rate, "RATE_MISMATCH")
    fills = [json.loads(raw) for raw, in db.execute("SELECT detail FROM fill ORDER BY seq, sid")]
    recorded = {row["fill_id"]: row for row in report["fills"]}
    require(len(fills) == len(recorded) == len(report["fills"]) == run["fills"], "FILL_MISMATCH")
    for fill in fills:
        require(recorded.pop(fill["fill_id"], None) == fill, "FILL_MISMATCH")
    fees = math.fsum(checked_fee(fill, request) for fill in fills)
    booked = math.fsum(-r["amount"] for r in report["cash_flows"] if r["kind"] == "fee")
    require(close(fees, booked), "FEE_MISMATCH")
    result = dict(run_id=run["run_id"], fee_bps=request["fee_bps"], slippage_bps=request["slippage_bps"],
                  fills=len(fills), fees=fees, last_nav=final_nav(db, report))
    if details:
        result.update(replay_details(db, run, request, report))
    return result


def costs(copy: Path, run: dict, *, details: bool = False) -> dict:
    key = f"simulation/ledger/{run['run_id']}"
    folder = copy / "artifacts/runs" / run["run_id"] / "published" / key
    manifest = json.loads(local_file(folder / "manifest.json").read_bytes())
    database = local_file(folder / "artifact.sqlite")
    with database.open("rb") as stream:
        checksum = file_digest(stream, "sha256").hexdigest()
    require((manifest["kind"], manifest["name"], manifest["version"]) == ("simulation", "ledger", run["run_id"])
            and manifest["database"] == database.name
            and manifest["release_sha256"] == run["releases"][key]
            and manifest["file_sha256"] == checksum, "LEDGER_MISMATCH")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        return summarize(db, run, details=details)


def compare(project: Path, old: str, run: str, *, details: bool = False) -> dict:
    require(all(re.fullmatch(r"[0-9a-f]{64}", key) for key in (old, run)) and old != run, "INVALID_RUN_ID")
    require(not project.is_symlink(), "UNSAFE_PATH")
    project = project.resolve(strict=True)
    python = project / ".venv/bin/python"
    require(python.is_file(), "ENVIRONMENT_MISSING")
    parent = Path(tempfile.tempdir or os.environ.get("TMPDIR") or os.environ.get("TEMP")
                  or os.environ.get("TMP") or tempfile.gettempdir()).resolve()
    require(not parent.is_relative_to(project) or parent.is_relative_to(project / "var/acceptance"), "UNSAFE_TEMP")
    with tempfile.TemporaryDirectory(prefix="factorlab-costs-", dir=parent) as temporary:
        copy = Path(temporary).resolve() / "project"
        stage(project, copy, (old, run))
        previous, current = verified(python, copy, old), verified(python, copy, run)
        require(previous["project_id"] == current["project_id"], "PROJECT_MISMATCH")
        result = {"old": costs(copy, previous, details=details),
                  "current": costs(copy, current, details=details)}
        for name in ("factorlab.toml", "artifacts/current.json"):
            require(local_file(project / name).read_bytes() == (copy / name).read_bytes(), "INPUT_CHANGED")
        return result


def main() -> int:
    parser = Arguments(description=__doc__)
    parser.add_argument("project", type=Path, help="Business project root with a verified installation")
    parser.add_argument("--old", required=True, help="Full historical run ID")
    parser.add_argument("--run", required=True, help="Full current run ID")
    parser.add_argument("--details", action="store_true",
                        help="Add last_cash, initial_cash, benchmark, event_count, status and the "
                             "simulation ledger release_sha256 to both old and current. "
                             "last_nav includes positions and pending settlement. "
                             "Omit this flag for the original six fields per release.")
    args = parser.parse_args()
    try:
        report = compare(args.project, args.old, args.run, details=args.details)
        output = json.dumps(report, allow_nan=False)
    except Error as exc:
        code = str(exc)
    except subprocess.TimeoutExpired:
        code = "VERIFY_TIMEOUT"
    except (ValueError, TypeError, LookupError, OSError, RuntimeError, ArithmeticError, AttributeError, sqlite3.Error):
        code = "INVALID_PROJECT_OR_RELEASE"
    else:
        print(output)
        return 0
    print(json.dumps({"error": code, "stage": "compare_costs"}), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
