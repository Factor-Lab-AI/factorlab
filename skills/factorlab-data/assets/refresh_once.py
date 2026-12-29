"""Apply one explicitly timed close-relative batch, then exit."""

import csv
import json
import os
from pathlib import Path
import runpy
import sys

from factorlab.production import parse_refresh


SCRIPT = Path(__file__).resolve()
FIELDS = {"enabled", "refresh", "session_close", "input", "output"}


def refresh(project: Path, config: str, now: str) -> dict:
    snapshot = runpy.run_path(str(SCRIPT.with_name("snapshot.py")))
    settings = snapshot["read_config"](project, config, FIELDS)
    if type(settings["enabled"]) is not bool:
        raise ValueError("INVALID_ENABLED")
    instant = snapshot["instant"]
    clock = instant(now)
    close = instant(settings["session_close"])
    due = parse_refresh(settings["refresh"]).scheduled_at(close)
    if not settings["enabled"]:
        return {"status": "disabled"}
    if clock < due:
        return {"status": "pending"}

    with snapshot["locked_output"](project, settings["output"]) as (target, receipt):
        if receipt.exists() and close <= instant(json.loads(receipt.read_bytes())["session_close"]):
            return {"status": "duplicate"}
        calendar = snapshot["calendar"](project)
        if close not in calendar:
            raise ValueError("UNKNOWN_SESSION")
        source = snapshot["project_file"](project, settings["input"], ("data",), ".csv")
        if source == target or (target.exists() and source.samefile(target)):
            raise ValueError("INPUT_IS_OUTPUT")
        payload = source.read_bytes()
        counts = snapshot["validate_bars"](payload, calendar, target, close=close, now=clock)
        record = {"session_close": close.isoformat(), "due": due.isoformat(), **counts}
        receipt.parent.mkdir(parents=True, exist_ok=True)
        pending = receipt.with_suffix(".pending")
        write = snapshot["atomic_write"]
        # The pending receipt lets the next writer recover on either side of
        # the file replacement. It never consumes a failed batch's retry.
        write(pending, json.dumps(record).encode())
        try:
            write(target, payload)
        except OSError:
            pending.unlink(missing_ok=True)
            raise
        try:
            os.replace(pending, receipt)
        except OSError:
            # The durable pending receipt and target digest already prove success.
            pass
        return {"status": "updated", **record}


def main(arguments: list[str]) -> int:
    if len(arguments) != 4 or set(arguments[::2]) != {"--config", "--now"}:
        print(json.dumps({"error": "INVALID_ARGUMENTS"}), file=sys.stderr)
        return 2
    options = dict(zip(arguments[::2], arguments[1::2]))
    root = SCRIPT.parents[1] if SCRIPT.parent.name == "production" else Path.cwd()
    try:
        result = refresh(root, options["--config"], options["--now"])
    except (OSError, ValueError, KeyError, TypeError, OverflowError, csv.Error) as error:
        print(json.dumps({"error": getattr(error, "public_code", "REFRESH_FAILED")}), file=sys.stderr)
        return 1
    print(json.dumps(result, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
